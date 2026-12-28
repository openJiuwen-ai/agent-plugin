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
SECRET_RE = re.compile(
    r"(?i)(?:[A-Za-z0-9_-]*[_-])?(?:api[_-]?key|secret|access[_-]?token|password|passwd|authorization)[A-Za-z0-9_-]*"
    r"['\"]?\s*[:=]\s*['\"]?[A-Za-z0-9_\-./+=]{8,}"
    r"|-----BEGIN (?:RSA |EC |DSA |OPENSSH )?PRIVATE KEY-----|\bAKIA[0-9A-Z]{16}\b"
    r"|\bgh[pousr]_[A-Za-z0-9]{30,}\b|\bBearer\s+[A-Za-z0-9._~+/=-]{8,}"
)
ENV_REF_RE = re.compile(r"^\$\{[A-Za-z_][A-Za-z0-9_]*\}$")


def _strip_inline_comment(text: str) -> str:
    """Strip a YAML trailing comment while preserving '#' inside quoted values."""
    quote = ""
    escaped = False
    for idx, ch in enumerate(text):
        if escaped:
            escaped = False
            continue
        if quote and ch == "\\" and quote == '"':
            escaped = True
            continue
        if quote:
            if ch == quote:
                # YAML doubles the quote character to escape it.
                if idx + 1 < len(text) and text[idx + 1] == quote:
                    continue
                quote = ""
            continue
        if ch in ("'", '"'):
            quote = ch
        elif ch == "#" and (idx == 0 or text[idx - 1].isspace()):
            return text[:idx].rstrip()
    return text.rstrip()


def _parse_simple_yaml(text: str, findings: list[dict[str, Any]]) -> Any:
    """Parse a restricted YAML subset (mappings/lists/scalars) without PyYAML."""
    lines = [(i + 1, raw.rstrip("\r")) for i, raw in enumerate(text.splitlines())]
    root: dict[str, Any] = {}
    stack: list[tuple[int, Any]] = [(-1, root)]
    seen_by_node: dict[int, set[str]] = {id(root): set()}
    for lineno, line in lines:
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        indent = len(line) - len(line.lstrip(" "))
        content = _strip_inline_comment(line.strip())
        if not content:
            continue
        while len(stack) > 1:
            top_indent, top_node = stack[-1]
            if indent > top_indent:
                break
            # YAML allows sequence items at the same indentation as their key.
            if content.startswith("- ") and isinstance(top_node, list) and indent == top_indent:
                break
            stack.pop()
        parent = stack[-1][1]
        if content.startswith("- "):
            if not isinstance(parent, list):
                findings.append({"severity": "error", "check": "yaml.syntax", "line": lineno, "message": "列表项出现在非列表节点下"})
                continue
            item_body = content[2:].strip()
            if ":" in item_body and not item_body.startswith(("{", "[")):
                key, raw_val = item_body.split(":", 1)
                key = key.strip()
                item: Any = {key: _scalar(raw_val.strip())}
                seen_by_node[id(item)] = {key}
                parent.append(item)
                stack.append((indent, item))
            else:
                parent.append(_scalar(item_body))
            continue
        if not isinstance(parent, dict):
            findings.append({"severity": "error", "check": "yaml.syntax", "line": lineno, "message": "映射键出现在非映射节点下"})
            continue
        seen = seen_by_node.setdefault(id(parent), set())
        if content.endswith(":"):
            key = content[:-1].strip()
            if key in seen:
                findings.append({"severity": "error", "check": "yaml.duplicate_key", "line": lineno, "message": f"重复 YAML 键 {key!r}"})
            seen.add(key)
            child: Any = None
            next_idx = next(
                (j for j in range(lineno, len(lines))
                 if _strip_inline_comment(lines[j][1].strip()) and not lines[j][1].lstrip().startswith("#")),
                None,
            )
            if next_idx is not None:
                nxt = lines[next_idx][1]
                nxt_indent = len(nxt) - len(nxt.lstrip(" "))
                nxt_content = _strip_inline_comment(nxt.strip())
                if nxt_indent > indent or (nxt_indent == indent and nxt_content.startswith("- ")):
                    child = [] if nxt_content.startswith("- ") else {}
            parent[key] = child
            if child is not None:
                stack.append((indent, child))
        elif ":" in content:
            key, raw_val = content.split(":", 1)
            key = key.strip()
            if key in seen:
                findings.append({"severity": "error", "check": "yaml.duplicate_key", "line": lineno, "message": f"重复 YAML 键 {key!r}"})
            seen.add(key)
            parent[key] = _scalar(raw_val.strip())
        else:
            findings.append({
                "severity": "error",
                "check": "yaml.syntax",
                "line": lineno,
                "message": f"无法解析第 {lineno} 行 YAML（长度 {len(content)}，片段已省略以避免回显凭据）",
            })
    return root


def _scalar(raw: str) -> Any:
    if raw in ("", "null", "~", "None"):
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
        if SECRET_RE.search(serialized):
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
