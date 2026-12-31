# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""Offline preflight for MCP server configuration.

Grounded in jiuwenswarm#14076 (`mcp.servers:` parsed as None crashes
get_mcp_servers()), #16405 (config-only failure state and negative cache),
and agent-core#3602 (allowed_tools field).

Pure stdlib; no file reads/writes, no network access, no subprocess, no secrets.
All config data comes from caller-supplied inputs.
"""

from __future__ import annotations

import json
import re
from typing import Any

from openjiuwen.core.foundation.tool import Tool, ToolCard

MAX_TEXT_CHARS = 100_000
MAX_SERVERS = 200
MAX_FINDINGS = 500
VALID_TRANSPORTS = {"stdio", "streamable-http", "sse", "http", "websocket"}
# 有界前缀/值长度：避免无界 [A-Za-z0-9_-]* 在每个起始位置回溯成 O(n^2)，
# 导致上限 10 万字符的大配置阻塞事件循环。
# 取值允许 @ ! $ % # & * ? ~ , ; : ( ) [ ] 等口令常见符号，避免含特殊字符的明文口令漏报；
# 长度设上界（8..2048，覆盖 JWT/base64 长令牌）并要求完整的凭据键名，
# 避免 author / auth_mode / token_ttl 等合法配置误报；关键字线性预筛保证 O(n) 跳过。
SECRET_VALUE_CHARS = r"A-Za-z0-9_\-./+=@!$%#&*?~,;:()\[\]\\\""
SECRET_INLINE_VALUE_CHARS = r"A-Za-z0-9_\-./+=@!$%#&*?~,;:()\[\]\\\""
SECRET_BARE_VALUE_CHARS = r"A-Za-z0-9_\-./+=@!$%#&*?~,;:()"
# JSON 字符串可能带 \" 与 \\ 转义；先做有界反转义再按统一键值检测。
SECRET_KV_RE = re.compile(r'"(?P<key>[A-Za-z0-9_.\-]{1,128})"\s*:\s*"(?P<val>(?:\\.|[^"\\]){0,2048})"')
SECRET_VALUE_RE = re.compile(r"(?!\$\{)[" + SECRET_VALUE_CHARS + r"]{8,2048}\Z")
BEARER_RE = re.compile(r"\bBearer\s+(?!\$\{)[A-Za-z0-9._~+/=-]{8,2048}", re.IGNORECASE)
INLINE_SECRET_RE = re.compile(
    r"(?i)(?:^|[?&\s\"'`,{])"
    r"(?P<key>(?:[A-Za-z0-9]{0,32}[_-])?(?:api[_-]?key|access[_-]?token|refresh[_-]?token|secret|password|passwd|authorization|auth[_-]?token|token|private[_-]?key|cookie|session))"
    r"['\"]?\s*[:=]\s*"
    r"(?:(?P<q>['\"])(?!\$\{)(?!(?:Bearer|Basic|Token|ApiKey)\s+\$\{)(?>(?:\\.|(?!(?P=q))[^\r\n])){8,2048}(?P=q)"
    r"|(?!\$\{)(?!(?:Bearer|Basic|Token|ApiKey)\s+\$\{)[" + SECRET_BARE_VALUE_CHARS + r"]{8,2048}(?=[\s,;\]}\"'\r\n]|\Z))"
)
URL_USERINFO_RE = re.compile(r"\b[a-z][a-z0-9+.-]*://[^\s/'\"@]{1,128}:([^\s/'\"@]{1,2048})@", re.IGNORECASE)
PRIVATE_KEY_RE = re.compile(r"-----BEGIN (?:RSA |EC |DSA |OPENSSH )?PRIVATE KEY-----")
AWS_KEY_RE = re.compile(r"\bAKIA[0-9A-Z]{16}\b")
GITHUB_TOKEN_RE = re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,64}\b")
# 正则关键字锚点：先线性扫描这些字面量是否存在，再运行结构化凭据检查，
# 保证几乎不含凭据候选的长配置可在 O(n) 内跳过正则回溯。
SECRET_KEYWORDS = ("api", "secret", "token", "password", "passwd", "authorization", "auth", "credential", "private_key", "key", "cookie", "session", "akia", "ghp", "gho", "ghu", "ghs", "ghr", "bearer", "://")
ENV_REF_RE = re.compile(r"^\$\{[A-Za-z_][A-Za-z0-9_]*\}$")
_SECRET_KEY_EXACT = frozenset({
    "api_key", "apikey", "api_secret", "api_token", "access_key", "access_token",
    "refresh_token", "id_token", "auth_token", "authorization", "proxy_authorization",
    "x_api_key", "x_auth_token", "secret", "secret_key", "secretkey", "client_secret",
    "password", "passwd", "private_key", "privatekey", "cookie", "set_cookie",
    "session", "token", "credential",
})
_SECRET_KEY_SUFFIXES = (
    "_api_key", "_apikey", "_api_secret", "_api_token", "_access_key", "_access_token",
    "_refresh_token", "_id_token", "_auth_token", "_authorization", "_secret",
    "_secret_key", "_secretkey", "_password", "_passwd", "_private_key", "_privatekey",
    "_cookie", "_token", "_credential",
)


def _normalize_secret_key(key: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", key.lower()).strip("_")


def _is_secret_key(key: str) -> bool:
    """Only complete credential-shaped key names count as secret fields."""
    k = _normalize_secret_key(key)
    return k in _SECRET_KEY_EXACT or k.endswith(_SECRET_KEY_SUFFIXES)


def _looks_like_secret_value(value: str) -> bool:
    if value.startswith("${") or value.lower() in ("", "null", "none", "undefined", "true", "false"):
        return False
    return SECRET_VALUE_RE.match(value) is not None


def _contains_plaintext_secret(serialized: str) -> bool:
    """Bounded credential scan with a linear pre-filter on keyword presence."""
    lowered = serialized.lower()
    if not any(kw in lowered for kw in SECRET_KEYWORDS):
        return False
    for match in SECRET_KV_RE.finditer(serialized):
        key = match.group("key")
        if not _is_secret_key(key):
            continue
        raw_val = match.group("val")
        if _looks_like_secret_value(raw_val):
            return True
        # 含 \" / \\ 转义的 JSON 值同样按解码后的文本检测，避免转义凭据漏报。
        if "\\" in raw_val:
            try:
                decoded = json.loads('"' + raw_val + '"')
            except (ValueError, TypeError):
                decoded = None
            if isinstance(decoded, str) and _looks_like_secret_value(decoded):
                return True
    return bool(
        BEARER_RE.search(serialized)
        or PRIVATE_KEY_RE.search(serialized)
        or AWS_KEY_RE.search(serialized)
        or GITHUB_TOKEN_RE.search(serialized)
        or INLINE_SECRET_RE.search(serialized)
        or any(_looks_like_secret_value(m.group(1)) for m in URL_USERINFO_RE.finditer(serialized))
    )


def _yaml_key(raw: str) -> str:
    """Unquote a YAML mapping key while preserving plain keys."""
    key = raw.strip()
    if len(key) >= 2 and key[0] == key[-1] and key[0] in ("'", '"'):
        return key[1:-1].replace("''", "'") if key[0] == "'" else key[1:-1]
    return key


def _split_yaml_key(content: str) -> tuple[str, str] | None:
    """Split a ``key: value`` line, supporting quoted keys containing colons."""
    if content[:1] in ("'", '"'):
        quote = content[0]
        idx = 1
        while idx < len(content):
            if content[idx] == quote:
                if idx + 1 < len(content) and content[idx + 1] == quote:
                    idx += 2
                    continue
                rest = content[idx + 1:]
                if rest.startswith(":"):
                    return _yaml_key(content[:idx + 1]), rest[1:]
                return None
            idx += 1
        return None
    key, sep, tail = content.partition(":")
    return (key.strip(), tail) if sep else None


def _strip_inline_comment(text: str) -> str:
    """Strip a YAML trailing comment while preserving '#' inside quoted values.

    YAML doubles the quote character to escape it inside a quoted scalar, so the
    doubled quote must be consumed as a pair rather than closing and reopening
    the quote (which previously left the quote open and hid trailing comments).
    """
    quote = ""
    escaped = False
    idx = 0
    while idx < len(text):
        ch = text[idx]
        if escaped:
            escaped = False
            idx += 1
            continue
        if quote and ch == "\\" and quote == '"':
            escaped = True
            idx += 1
            continue
        if quote:
            if ch == quote:
                if idx + 1 < len(text) and text[idx + 1] == quote:
                    # Consume the escaped doubled quote character as a pair.
                    idx += 2
                    continue
                quote = ""
            idx += 1
            continue
        if ch in ("'", '"'):
            quote = ch
        elif ch == "#" and (idx == 0 or text[idx - 1].isspace()):
            return text[:idx].rstrip()
        idx += 1
    return text.rstrip()


def _parse_simple_yaml(text: str, findings: list[dict[str, Any]]) -> Any:
    """Parse a restricted YAML subset (mappings/lists/scalars) without PyYAML.

    Stack frames are ``(indent, node, kind)``:
    - ``"map"``: ``indent`` is the column of the parent key; keys of this
      mapping sit strictly deeper than ``indent``.
    - ``"list"``: ``indent`` is the column of ``- `` markers.
    - ``"map_item"``: ``indent`` is the column of the ``- `` marker that
      started the ``- key: ...`` item; only keys strictly deeper than that
      column belong to the item, so same-column sibling keys and same-column
      ``- `` items close the item frame.
    """
    lines = [(i + 1, raw.rstrip("\r")) for i, raw in enumerate(text.splitlines())]
    entries = []
    for lineno, raw in lines:
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        content = _strip_inline_comment(raw.strip())
        if content in ("---", "..."):
            # YAML document markers are valid and do not carry config keys.
            continue
        if content:
            entries.append((lineno, len(raw) - len(raw.lstrip(" ")), content))

    def _consume_block_scalar(pos: int, parent_indent: int) -> str:
        """Consume deeper lines of a ``|`` / ``>`` block scalar as one string."""
        parts: list[str] = []
        while pos < len(entries) and entries[pos][1] > parent_indent:
            parts.append(entries[pos][2])
            pos += 1
        return "\n".join(parts)

    root: dict[str, Any] = {}
    stack: list[tuple[int, Any, str]] = [(-1, root, "map")]
    key_depths: dict[int, dict[str, int]] = {id(root): {}}

    def _attach(indent: int, is_seq_item: bool) -> None:
        while len(stack) > 1:
            top_indent, top_node, kind = stack[-1]
            if kind == "list":
                # Sequence items at the list's column (or deeper) stay in it.
                if is_seq_item and indent >= top_indent:
                    return
            elif kind == "map_item":
                # Keys of a "- key: ..." item sit strictly deeper than the
                # "- " marker column. A same-column "- " item closes the item
                # so the parent list frame receives the next item; a same-column
                # "key:" line also closes it instead of being absorbed.
                if indent > top_indent:
                    return
            elif kind == "map":
                # A nested mapping's keys are strictly deeper than its parent
                # key's column; a same-indent line closes the child mapping.
                if indent > top_indent:
                    return
            stack.pop()

    skip_until = 0
    for pos, (lineno, indent, content) in enumerate(entries):
        if pos < skip_until:
            continue
        is_seq_item = content.startswith("- ")
        _attach(indent, is_seq_item)
        parent = stack[-1][1]
        if is_seq_item:
            if not isinstance(parent, list):
                findings.append({"severity": "error", "check": "yaml.syntax", "line": lineno, "message": "列表项出现在非列表节点下"})
                continue
            item_body = content[2:].strip()
            split = _split_yaml_key(item_body)
            is_map = (
                split is not None
                and not item_body.startswith(("{", "["))
                and (split[1] == "" or split[1][:1].isspace())
            )
            if is_map and split is not None:
                key = split[0]
                key_col = indent + 2
                tail = split[1].strip()
                item: Any = {key: _scalar(tail)}
                key_depths.setdefault(id(item), {})[key] = key_col
                parent.append(item)
                stack.append((indent, item, "map_item"))
                if tail in ("|", ">", "|-", ">-", "|+", ">+"):
                    consumed = 0
                    while pos + 1 + consumed < len(entries) and entries[pos + 1 + consumed][1] > key_col:
                        consumed += 1
                    item[key] = _consume_block_scalar(pos + 1, key_col)
                    skip_until = pos + 1 + consumed
                elif tail == "" and pos + 1 < len(entries):
                    nxt_indent, nxt_content = entries[pos + 1][1], entries[pos + 1][2]
                    if nxt_content.startswith("- ") and nxt_indent >= key_col:
                        item[key] = []
                        stack.append((key_col, item[key], "list"))
                    elif nxt_indent > key_col and not nxt_content.startswith("- "):
                        item[key] = {}
                        stack.append((key_col, item[key], "map"))
            else:
                parent.append(_scalar(item_body))
            continue
        if not isinstance(parent, dict):
            findings.append({"severity": "error", "check": "yaml.syntax", "line": lineno, "message": "映射键出现在非映射节点下"})
            continue
        depths = key_depths.setdefault(id(parent), {})
        if content.endswith(":"):
            key = _yaml_key(content[:-1])
            if depths.get(key) == indent:
                findings.append({"severity": "error", "check": "yaml.duplicate_key", "line": lineno, "message": f"重复 YAML 键 {key!r}"})
            depths[key] = indent
            child: Any = None
            kind = "map"
            if pos + 1 < len(entries):
                nxt_indent, nxt_content = entries[pos + 1][1], entries[pos + 1][2]
                if nxt_content.startswith("- ") and nxt_indent >= indent:
                    child, kind = [], "list"
                elif nxt_indent > indent and not nxt_content.startswith("- "):
                    child, kind = {}, "map"
            parent[key] = child
            if child is not None:
                # For both maps and lists, the frame records the parent key's
                # column: map keys must be strictly deeper, while "- " items
                # may sit at the same column as their key (PyYAML-valid).
                stack.append((indent, child, kind))
        elif (split := _split_yaml_key(content)) is not None:
            key, raw_val = split
            if depths.get(key) == indent:
                findings.append({"severity": "error", "check": "yaml.duplicate_key", "line": lineno, "message": f"重复 YAML 键 {key!r}"})
            depths[key] = indent
            val = raw_val.strip()
            if val in ("|", ">", "|-", ">-", "|+", ">+"):
                consumed = 0
                while pos + 1 + consumed < len(entries) and entries[pos + 1 + consumed][1] > indent:
                    consumed += 1
                parent[key] = _consume_block_scalar(pos + 1, indent)
                skip_until = pos + 1 + consumed
            else:
                parent[key] = _scalar(val)
        else:
            findings.append({
                "severity": "error",
                "check": "yaml.syntax",
                "line": lineno,
                "message": f"无法解析第 {lineno} 行 YAML（长度 {len(content)}，片段已省略以避免回显凭据）",
            })
    return root


def _scalar(raw: str) -> Any:
    if raw in ("", "null", "Null", "NULL", "~", "None"):
        return None
    if raw.lower() in ("true", "false"):
        return raw.lower() == "true"
    if raw.startswith("[") and raw.endswith("]"):
        inner = raw[1:-1].strip()
        return [_scalar(p.strip()) for p in inner.split(",") if p.strip()] if inner else []
    if raw.startswith("{") and raw.endswith("}"):
        inner = raw[1:-1].strip()
        out: dict[str, Any] = {}
        for part in inner.split(","):
            if ":" in part:
                k, v = part.split(":", 1)
                out[k.strip().strip("'\"")] = _scalar(v.strip())
        return out
    if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in ("'", '"'):
        return raw[1:-1]
    try:
        return int(raw)
    except ValueError:
        return raw


_NO_SERVERS = object()


def _unwrap(config: Any) -> Any:
    if isinstance(config, dict) and "mcp" in config and isinstance(config["mcp"], dict) and "servers" in config["mcp"]:
        return config["mcp"]["servers"]
    if isinstance(config, dict) and "servers" in config:
        return config["servers"]
    # A config without any servers key is the same config-only failure state
    # as `servers:` parsed as None; do not treat the root mapping as servers.
    return _NO_SERVERS


def _audit_servers(servers: Any, findings: list[dict[str, Any]]) -> int:
    if servers is None or servers is _NO_SERVERS:
        findings.append({
            "severity": "error",
            "check": "mcp.servers_null",
            "message": "mcp.servers 为 null（留空 servers: 会被 PyYAML 读成 None），会导致 get_mcp_servers() 抛 TypeError；请使用 servers: []（jiuwenswarm#14076）",
        })
        return 0
    if isinstance(servers, dict):
        items = [(name, data) for name, data in servers.items()]
    elif isinstance(servers, list):
        items = []
        for idx, item in enumerate(servers):
            if not isinstance(item, dict):
                findings.append({"severity": "error", "check": "mcp.server_type", "message": f"servers[{idx}] 必须是对象"})
                continue
            name = item.get("name") or item.get("server_id") or item.get("id") or f"server[{idx}]"
            items.append((str(name), item))
    else:
        findings.append({"severity": "error", "check": "mcp.servers_type", "message": "mcp.servers 必须是列表、映射或 null，不能是其他类型"})
        return 0
    if len(items) > MAX_SERVERS:
        findings.append({"severity": "error", "check": "mcp.servers_limit", "message": f"MCP 服务数超过 {MAX_SERVERS} 上限"})
        return len(items)

    seen: set[str] = set()
    for name, data in items:
        clean = str(name).strip()
        if not clean:
            findings.append({"severity": "error", "check": "mcp.server_name", "message": "MCP 服务名不能为空"})
        elif clean in seen:
            findings.append({"severity": "error", "check": "mcp.duplicate_name", "message": f"重复 MCP 服务名 {clean!r}"})
        seen.add(clean)
        if not isinstance(data, dict):
            findings.append({"severity": "error", "check": "mcp.server_type", "message": f"服务 {clean!r} 配置必须是对象"})
            continue
        transport = str(data.get("transport") or data.get("client_type") or data.get("type") or "stdio").strip().lower()
        if transport not in VALID_TRANSPORTS:
            findings.append({
                "severity": "error",
                "check": "mcp.invalid_transport",
                "message": f"服务 {clean!r} 传输类型 {transport!r} 不在 {sorted(VALID_TRANSPORTS)} 中",
            })
        if transport == "stdio":
            cmd = data.get("command")
            if not isinstance(cmd, str) or not cmd.strip():
                findings.append({"severity": "error", "check": "mcp.missing_command", "message": f"stdio 服务 {clean!r} 缺少 command"})
            if "args" in data and not isinstance(data["args"], list):
                findings.append({"severity": "error", "check": "mcp.invalid_args", "message": f"服务 {clean!r} args 必须是数组（null 不等价于 []）"})
        else:
            url = data.get("url") or data.get("server_path")
            if not isinstance(url, str) or not url.strip():
                findings.append({"severity": "error", "check": "mcp.missing_url", "message": f"{transport} 服务 {clean!r} 缺少 url / server_path"})
            elif not url.startswith(("http://", "https://", "ws://", "wss://")) and not ENV_REF_RE.match(url):
                findings.append({"severity": "warning", "check": "mcp.url_scheme", "message": f"服务 {clean!r} url 缺少协议前缀"})
        allowed = data.get("allowed_tools")
        if "allowed_tools" in data and (not isinstance(allowed, list) or not all(isinstance(t, str) for t in allowed)):
            findings.append({"severity": "error", "check": "mcp.invalid_allowed_tools", "message": f"服务 {clean!r} allowed_tools 必须是字符串数组（agent-core#3602）"})
        if "env" in data and not isinstance(data["env"], dict):
            findings.append({"severity": "error", "check": "mcp.invalid_env", "message": f"服务 {clean!r} env 必须是对象"})
        serialized = json.dumps(data, ensure_ascii=False, default=str)
        if _contains_plaintext_secret(serialized):
            findings.append({
                "severity": "error",
                "check": "mcp.plaintext_secret",
                "message": f"服务 {clean!r} 配置疑似含明文凭据，请改用环境变量引用",
            })
    return len(items)


def _result(findings: list[dict[str, Any]], server_count: int = 0, *, error: str | None = None) -> dict[str, Any]:
    """Build a uniform response shape for both normal and early-return paths."""
    if error is not None:
        findings.append({"severity": "error", "check": "mcp.config_error", "message": error})
    total = len(findings)
    errors = [f for f in findings if f["severity"] == "error"]
    warnings = [f for f in findings if f["severity"] == "warning"]
    truncated = total > MAX_FINDINGS
    if truncated:
        findings = (errors + warnings)[:MAX_FINDINGS]
        errors = [f for f in findings if f["severity"] == "error"]
        warnings = [f for f in findings if f["severity"] == "warning"]
    return {
        "success": not error and not errors and not truncated,
        "server_count": server_count,
        "truncated": truncated,
        "total_findings": total,
        "error_count": len(errors),
        "warning_count": len(warnings),
        "errors": errors,
        "warnings": warnings,
    }


class LintMcpServerConfigTool(Tool):
    """离线预检 MCP 服务配置（JSON 对象或受限 YAML 文本）。"""

    def __init__(self) -> None:
        super().__init__(
            ToolCard(
                id="lint_mcp_server_config",
                name="lint_mcp_server_config",
                description=(
                    "MCP 服务配置预检工具：传入 config（JSON 对象/JSON 字符串/受限 YAML 文本），"
                    "检查 mcp.servers 为 null、非法类型、重复服务名、非法传输类型、"
                    "缺失 command/url、allowed_tools 与明文凭据。"
                    "只读入参、不写文件、不联网、不启动 MCP 子进程。"
                ),
                input_params={
                    "type": "object",
                    "properties": {
                        "config": {
                            "type": ["string", "object"],
                            "description": "MCP 服务配置（JSON 字符串、JSON 对象或受限 YAML 文本）",
                        },
                    },
                    "required": ["config"],
                },
            )
        )

    async def invoke(self, inputs: Any, **kwargs: Any) -> dict[str, Any]:
        try:
            return await self._run_lint(inputs)
        except (ValueError, TypeError, RecursionError) as exc:
            return _result([], error=f"MCP 配置预检失败: {exc}")

    async def _run_lint(self, inputs: Any) -> dict[str, Any]:
        raw = inputs.get("config") if isinstance(inputs, dict) else getattr(inputs, "config", None)
        if raw is None:
            return _result([], error="缺少必填参数 config")
        text = raw if isinstance(raw, str) else json.dumps(raw, ensure_ascii=False, default=str)
        if not text.strip():
            return _result([], error="config 不能为空")
        if len(text) > MAX_TEXT_CHARS:
            return _result([], error=f"config 超过 {MAX_TEXT_CHARS} 字符上限")
        findings: list[dict[str, Any]] = []
        if isinstance(raw, dict):
            config: Any = raw
        else:
            try:
                config = json.loads(text)
            except json.JSONDecodeError:
                config = _parse_simple_yaml(text, findings)
        server_count = _audit_servers(_unwrap(config), findings)
        return _result(findings, server_count)

    async def stream(self, inputs: Any, **kwargs: Any):
        yield await self.invoke(inputs, **kwargs)
