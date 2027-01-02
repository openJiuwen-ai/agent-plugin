# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""Model-facing tool result projection: credential redaction and size budgeting.

Pure stdlib; no file writes, no network access, no secrets. The tool takes
caller-supplied data as inputs and returns a bounded projection, so it never
reads the filesystem or intercepts tool returns transparently.
"""

from __future__ import annotations

import base64
import json
import re
from typing import Any

from openjiuwen.core.foundation.tool import Tool, ToolCard

DEFAULT_MAX_ARRAY_ITEMS = 25
DEFAULT_MAX_OBJECT_KEYS = 50
DEFAULT_MAX_DEPTH = 32
DEFAULT_MAX_CHARS = 8000
DEFAULT_MAX_TOTAL_CHARS = 20000
DEFAULT_SENSITIVE_KEYS = (
    "authorization",
    "proxy_authorization",
    "api_key",
    "x_api_key",
    "access_token",
    "refresh_token",
    "id_token",
    "token",
    "secret",
    "client_secret",
    "password",
    "passwd",
    "pwd",
    "pass",
    "auth",
    "credential",
    "credentials",
    "cookie",
    "set_cookie",
    "session",
    "session_id",
    "sessionid",
    "x_auth_token",
    "private_key",
)
# 短且易歧义的凭据键只按完整键名或明确的凭据后缀匹配，避免 auth_mode / pass_rate / session_count 等误脱敏。
_EXACT_ONLY_SENSITIVE_KEYS = frozenset({
    "pwd", "pass", "auth", "credential", "credentials",
})
_CREDENTIAL_COMPOUND_PREFIXES = ("cookie", "session", "secret")
# 元数据后缀：计数、限额、策略等描述性字段不是凭据值，避免误脱敏。
_CREDENTIAL_METADATA_SUFFIXES = frozenset({
    "count", "total", "note", "desc", "description", "label", "name", "type", "mode",
    "policy", "limit", "max", "min", "size", "length", "num", "usage", "used",
    "budget", "enabled", "flag", "status", "state", "level", "rate", "time", "ttl",
    "expiry", "expires", "scope", "format", "version", "provider",
})
_CREDENTIAL_SUFFIXES = (
    "_token", "_secret", "_password", "_api_key", "_authorization", "_cookie", "_access_key",
    "_pwd", "_pass", "_auth", "_credential", "_credentials",
)
_CREDENTIAL_COMPOUND_SUFFIXES = (
    "auth_token", "auth_key", "auth_header", "auth_secret", "auth_code", "auth_value", "auth_password",
    "pass_word", "pass_phrase", "pass_code", "pass_hash", "pass_value", "pass_secret",
    "pwd_hash", "pwd_value", "pwd_secret", "pwd_phrase",
    "session_token", "session_key", "session_secret", "session_id", "sessionid",
    "secret_key", "secret_value", "secret_token", "cookie_value",
)
SAFE_TOKEN_KEY_PARTS = (
    "max_tokens", "token_count", "tokenizer", "token_budget", "tokens_used",
    "token_usage", "token_limit", "token_max", "token_min", "token_size", "token_length", "token_num",
)
# 凭据体要求至少 4 位且含数字或专用符号；Basic base64 凭据、以及 16+ 位纯字母
# 凭据体（如 Bearer/Token/ApiKey 后跟的长字母 token）单独判定，避免
# "Basic configuration" / "Token budget" 等普通英文误伤。
CREDENTIAL_VALUE_RE = re.compile(
    r"\b(?P<scheme>Bearer|Basic|Token|ApiKey)\s+[\"']?(?P<cred>[A-Za-z0-9._~+/=@!$%#&*?-]{4,})[\"']?",
    re.IGNORECASE,
)
PURE_ALPHA_CREDENTIAL_RE = re.compile(r"^[A-Za-z]{16,}$")
# 凭据体不设长度下限，并允许 @ ! $ % # & * 等符号（凭据键名本身已锚定，
# 非凭据键不受影响）；同时排除 scheme 前缀以免重复脱敏。
# KV 兜底：[?&\s"'`{,^ -] 前缀覆盖串首、查询串、连字符前缀与内嵌 JSON 片段（含引号前的键）。
# 键名支持常见凭据键及其前缀/后缀扩展（如 SecretAccessKey、x-api-key、
# authorization、proxy-authorization、x-auth-token）。
# KV 凭据值允许含空格、冒号、分号、逗号、括号与常见口令符号，避免只脱敏前缀；
# 引号包裹取值不跨引号边界，裸取值遇下一个 "key=" 片段停止。
CREDENTIAL_KV_VALUE_RE = (
    r"[A-Za-z0-9._~+/=@!$%#*?:;,\-()<>\[\]{}|^'\"\\]+"
    r"(?:[ \t]+(?![\w-]{1,64}\s*=[\"']?|[\w-]{1,64}\s*:\s*[\"']|\{)"
    r"[A-Za-z0-9._~+/=@!$%#*?:;,\-()<>\[\]{}|^'\"\\]+)*"
)
# 仅在 CREDENTIAL_VALUE_RE 尚未处理 scheme 形态时，KV 兜底才接管；
# 已脱敏的 "Bearer [REDACTED]" 由 _kv_sub 识别并跳过，避免重复掩码。
_SCHEME_REDACTED_RE = r"(?:Bearer|Basic|Token|ApiKey)\s+\[REDACTED\]"
CREDENTIAL_KV_RE = re.compile(
    r"(?i)(^|[?&\s\"'`,{;(\[|])"
    r"(?P<key>(?:\\?[\"'])?(?:(?:[a-z0-9_.-]{0,32}(?:api[_-]?key|access[_-]?token|refresh[_-]?token|secret|password|passwd|authorization|auth[_-]?token|cookie|session)[a-z0-9_.-]{0,32})|authorization|proxy[_-]?authorization|x[_-]?auth[_-]?token|token|private[_-]?key|id[_-]?token|set[_-]?cookie|[a-z0-9_.-]{0,32}[._-](?:api[_-]?key|secret|token|password|passwd|cookie|authorization|pwd|pass|auth|credential|credentials)|[a-z0-9_.-]*access[_-]?key|token[_-]?(?!budget|count|izer|s\b|usage|limit|max|min|size|length|num)[a-z0-9_-]{1,32}|pwd|pass|auth|credential|credentials|credential[_-]?value|auth[_-](?:token|key|header|secret|code|value|password|info)|pass[_-](?:word|phrase|code|hash|value|secret)|pwd[_-](?:hash|value|secret|phrase))(?:\\?[\"'])?)"
    r"(?P<sep>\\?[\"']?\s*[:=]\s*)"
    r"(?:(?P<q>\\?[\"'])(?!(?:Bearer|Basic|Token|ApiKey)\s|\$\{)(?:\\[\s\S]|(?!(?P=q))[^\\\r\n]){1,256}(?P<close>(?P=q))"
    r"|\\?[\"']?(?!" + _SCHEME_REDACTED_RE + r"|\$\{)" + CREDENTIAL_KV_VALUE_RE + r")"
)
# 只对真正的凭据键（非 Bearer/Basic 等 scheme 前缀）执行 KV 掩码；
# "Authorization: Bearer <cred>" 交给 CREDENTIAL_VALUE_RE 保留 scheme 处理。
CREDENTIAL_KV_KEY_RE = re.compile(
    r"(?i)(?:(?:[a-z0-9_.-]{0,32}(?:api[_-]?key|access[_-]?token|refresh[_-]?token|secret|password|passwd|authorization|auth[_-]?token|cookie|session)[a-z0-9_.-]{0,32})|authorization|proxy[_-]?authorization|x[_-]?auth[_-]?token|token|private[_-]?key|id[_-]?token|set[_-]?cookie|[a-z0-9_.-]{0,32}[._-](?:api[_-]?key|secret|token|password|passwd|cookie|authorization|pwd|pass|auth|credential|credentials)|[a-z0-9_.-]*access[_-]?key|token[_-]?(?!budget|count|izer|s\b|usage|limit|max|min|size|length|num)[a-z0-9_-]{1,32}|pwd|pass|auth|credential|credentials|credential[_-]?value|auth[_-](?:token|key|header|secret|code|value|password|info)|pass[_-](?:word|phrase|code|hash|value|secret)|pwd[_-](?:hash|value|secret|phrase))\Z"
)
# Basic base64 凭据解码后应为含 ':' 的可打印 user:password；纯字母普通英文（如 Basic authentication）不误伤。
BASIC_BASE64_RE = re.compile(r"^[A-Za-z0-9+/]{8,}={0,2}$")
# 键名内嵌凭据（如 {"user:secretpass123": "ok"}）：仅在前缀显式表示凭据用户/口令时匹配。
_KEY_CRED_RE = re.compile(
    r"(?i)^(?P<prefix>[\w.-]{1,32})(?P<sep>[:=])(?P<cred>[A-Za-z0-9._~+/=@!$%#&*?-]{6,})\Z"
)
_KEY_CRED_PREFIXES = frozenset({
    "user", "username", "usr", "pwd", "pass", "password", "passwd", "auth",
    "token", "bearer", "apikey", "api_key", "client", "login", "secret", "cred", "credentials",
})
_TOKEN_METADATA_SUFFIXES = ("usage", "limit", "budget", "count", "izer", "used", "max", "min", "size", "length", "num")


def _looks_like_key_credential(key_str: str) -> bool:
    """Only truncate a dict key when its prefix is credential-shaped and the tail is a secret."""
    if "://" in key_str:
        return False
    match = _KEY_CRED_RE.match(key_str)
    if match is None:
        return False
    prefix = match.group("prefix").lower()
    if prefix not in _KEY_CRED_PREFIXES and not _is_sensitive_key(prefix, set()):
        return False
    cred = match.group("cred")
    if cred.isdigit() or re.match(r"^v?\d+(\.\d+)+$", cred):
        return False
    return any(ch.isdigit() or ch in "_~+/=@!$%#&*?" for ch in cred) or PURE_ALPHA_CREDENTIAL_RE.match(cred) is not None


def _is_basic_credential(cred: str) -> bool:
    if not BASIC_BASE64_RE.match(cred):
        return False
    try:
        decoded = base64.b64decode(cred + "=" * (-len(cred) % 4), validate=True)
    except ValueError:
        return False
    return b":" in decoded and all(32 <= ch < 127 for ch in decoded)


AWS_KEY_RE = re.compile(r"\bAKIA[0-9A-Z]{16}\b")
PEM_KEY_RE = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----",
    re.IGNORECASE,
)
REDACTED = "[REDACTED]"


def _normalize_key(key: str) -> str:
    """Normalize key names for sensitive-key matching, including camelCase and dot separators."""
    split = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", key.strip())
    return re.sub(r"[^a-z0-9]+", "_", split.lower()).strip("_")


def _is_sensitive_key(key: str, extra: set[str]) -> bool:
    lowered = _normalize_key(key)
    if lowered in extra:
        return True
    if any(lowered.endswith("_" + s) for s in _CREDENTIAL_METADATA_SUFFIXES):
        return False
    if any(safe in lowered for safe in SAFE_TOKEN_KEY_PARTS) and not any(
        core in lowered for core in ("secret", "password", "passwd", "authorization", "api_key", "apikey",
                                     "access_token", "refresh_token", "private_key", "cookie")
    ):
        return False
    return (
        lowered in DEFAULT_SENSITIVE_KEYS
        or lowered in ("apikey", "secretkey")
        or any(lowered.endswith(suffix) for suffix in _CREDENTIAL_SUFFIXES)
        or lowered in _EXACT_ONLY_SENSITIVE_KEYS
        or any(lowered.endswith("_" + suffix) for suffix in _CREDENTIAL_COMPOUND_SUFFIXES)
        or any(lowered.startswith(suffix) or ("_" + suffix) in lowered
               for suffix in _CREDENTIAL_COMPOUND_SUFFIXES)
        or any(lowered.startswith(prefix) or ("_" + prefix) in lowered
               for prefix in _CREDENTIAL_COMPOUND_PREFIXES)
        # 已知敏感键作前后缀或居中（含 camelCase/点号归一化后的 authorizationHeader /
        # cookieValue / x_api_key_foo / app.token / cfg.password 等）。
        or any(lowered == k or lowered.endswith("_" + k) or lowered.startswith(k + "_") or ("_" + k + "_") in lowered
               for k in DEFAULT_SENSITIVE_KEYS if k != "token" and k not in _EXACT_ONLY_SENSITIVE_KEYS)
        or any(lowered.startswith(k) or lowered.endswith(k) or ("_" + k) in lowered
               for k in _EXACT_ONLY_SENSITIVE_KEYS if k != "auth")
        or lowered.startswith("auth") and lowered.endswith(("info", "value", "data"))
        or any(lowered.startswith("auth_" + suf) or ("_auth_" + suf) in lowered
               for suf in ("token", "key", "header", "secret", "code", "value", "password", "info"))
        or (lowered.startswith("token_") and not any(
            lowered.endswith("_" + s) for s in _TOKEN_METADATA_SUFFIXES
        ))
        or any(core in lowered for core in (
            "secret", "password", "passwd", "authorization", "api_key", "apikey",
            "access_token", "refresh_token", "private_key",
        ))
    )


def _redact_string(
    text: str,
    stats: dict[str, int],
    depth: int,
    *,
    max_array_items: int,
    max_object_keys: int,
    max_depth: int,
    max_chars: int,
    sensitive_keys: set[str],
) -> str:
    # 内嵌 JSON 字符串（如 HTTP body 字段）先做有界结构化投影，防止内层敏感键明文泄漏，
    # 同时避免正则误吃 JSON 引号导致解析失败。递归深度严格由调用方 max_depth 约束。
    stripped = text.strip()
    if depth < max_depth and len(stripped) > 1 and stripped[0] in "{[" and stripped[-1] in "}]":
        try:
            inner = json.loads(stripped)
        except (json.JSONDecodeError, RecursionError):
            inner = None
        if inner is not None:
            projected_inner = _project(
                inner,
                depth=depth + 1,
                max_array_items=max_array_items,
                max_object_keys=max_object_keys,
                max_depth=max_depth,
                max_chars=max_chars,
                sensitive_keys=sensitive_keys,
                stats=stats,
                nested=True,
            )
            rendered = json.dumps(projected_inner, ensure_ascii=False, default=str)
            # 长度裁剪与 chars_truncated 统计统一由 _project 调用方处理，避免重复计数。
            return rendered

    def _sub(match: re.Match[str]) -> str:
        # 真实凭据通常含数字或专用符号；16+ 位纯字母凭据体（Bearer/Token/ApiKey 场景）
        # 也视为凭据；短纯字母搭配（含句点/连字符结尾的普通英文，如 "Basic authentication." /
        # "Token rate-limit applies"）不得误伤。
        cred = match.group("cred")
        scheme = match.group("scheme").lower()
        if scheme == "basic" and _is_basic_credential(cred):
            stats["redacted_values"] += 1
            return f"{match.group('scheme')} {REDACTED}"
        # Bearer / ApiKey 并非常见英文前导词：凭据体长度 >= 4 即掩码，
        # 覆盖含 '-' / '.' 分隔的纯字母令牌和短令牌；Basic / Token 保留英文短语规避。
        if scheme in ("bearer", "apikey") and len(cred) >= 4:
            stats["redacted_values"] += 1
            return f"{match.group('scheme')} {REDACTED}"
        if not (any(ch.isdigit() or ch in "_~+/=@!$%#&*?" for ch in cred) or PURE_ALPHA_CREDENTIAL_RE.match(cred)):
            return match.group(0)
        stats["redacted_values"] += 1
        return f"{match.group('scheme')} {REDACTED}"

    def _kv_replace(match: re.Match[str]) -> str:
        sep = match.group("sep")
        if sep.endswith("="):
            # 保留原始 "key=value" 写法（包括带引号键的 `\"password\"=[REDACTED]`）。
            sep = "="
        quote = match.group("q")
        if match.group("close") and quote in ('"', "'") and match.group(1) in ('"', "'", "", ",", "{"):
            # 输入是 \"password\":\"secret\" 这类带转义引号的内嵌 JSON 片段时，
            # 保留原始转义引号；普通 "password": "secret" 文本则去掉包裹引号。
            if match.group(1) in ('"', "'") or "\\" + quote in match.group(0):
                quote = "\\" + quote
            else:
                quote = ""
        elif not match.group("close"):
            quote = ""
        stats["redacted_values"] += 1
        return f"{match.group(1)}{match.group('key')}{sep}{quote}{REDACTED}{quote}"

    def _kv_sub(match: re.Match[str]) -> str:
        key = match.group("key").strip("'\"").replace('\\"', "").replace("\\'", "").rstrip("\\")
        normalized = _normalize_key(key)
        if any(normalized.endswith("_" + s) for s in _CREDENTIAL_METADATA_SUFFIXES):
            return match.group(0)
        if any(safe in normalized for safe in SAFE_TOKEN_KEY_PARTS) and not any(
            core in normalized for core in ("secret", "password", "passwd", "pwd", "authorization", "api_key",
                                           "apikey", "access_token", "refresh_token", "private_key", "cookie",
                                           "auth", "credential")
        ):
            return match.group(0)
        if not (CREDENTIAL_KV_KEY_RE.match(key) or _normalize_key(key) in sensitive_keys):
            return match.group(0)
        return _kv_replace(match)

    def _custom_kv_sub(match: re.Match[str]) -> str:
        key = match.group("key").strip("'\"").replace('\\"', "").replace("\\'", "").rstrip("\\")
        if _normalize_key(key) not in sensitive_keys:
            return match.group(0)
        return _kv_replace(match)

    def _count_sub(_match: re.Match[str]) -> str:
        stats["redacted_values"] += 1
        return REDACTED

    out = PEM_KEY_RE.sub(_count_sub, text)
    out = AWS_KEY_RE.sub(_count_sub, out)
    out = CREDENTIAL_VALUE_RE.sub(_sub, out)
    out = CREDENTIAL_KV_RE.sub(_kv_sub, out)
    if sensitive_keys:
        # 纯文本路径也要覆盖调用方自定义敏感键（如 tenant_cred，兼容 tenantCred / tenant-cred）。
        escaped = "|".join(
            re.escape(k).replace(r"_", r"[_\-\s]?")
            for k in sorted(sensitive_keys, key=len, reverse=True)
            if k
        )
        if escaped:
            custom_kv_re = re.compile(
                r"(?i)(^|[?&\s\"'`,{;(\[|])"
                r"(?P<key>(?:\\?[\"'])?(?:" + escaped + r")(?:\\?[\"'])?)"
                r"(?P<sep>\\?[\"']?\s*[:=]\s*)"
                r"(?:(?P<q>\\?[\"'])(?!(?:Bearer|Basic|Token|ApiKey)\s|\$\{)(?:\\[\s\S]|(?!(?P=q))[^\\\r\n]){1,256}(?P<close>(?P=q))"
                r"|\\?[\"']?(?!" + _SCHEME_REDACTED_RE + r"|\$\{)" + CREDENTIAL_KV_VALUE_RE + r")"
            )
            out = custom_kv_re.sub(_custom_kv_sub, out)
    return out


def _project(
    value: Any,
    *,
    depth: int,
    max_array_items: int,
    max_object_keys: int,
    max_depth: int,
    max_chars: int,
    sensitive_keys: set[str],
    stats: dict[str, int],
    nested: bool = False,
) -> Any:
    stats["visited_nodes"] += 1
    if isinstance(value, dict):
        if depth >= max_depth:
            stats["depth_truncated"] += 1
            return {"__truncated__": "max_depth", "keys": len(value)}
        items = list(value.items())
        limit = max(0, max_object_keys - 1) if len(items) > max_object_keys else max_object_keys
        capped = items[:limit]
        dropped = len(items) - len(capped)
        if dropped:
            stats["object_keys_dropped"] += dropped
        out: dict[str, Any] = {}
        for key, item in capped:
            key_str = str(key)
            # 键名本身可能含凭据（如 {"user:secretpass123": "ok"}），按文本规则脱敏键名。
            safe_key = _redact_string(
                key_str,
                stats,
                depth,
                max_array_items=max_array_items,
                max_object_keys=max_object_keys,
                max_depth=max_depth,
                max_chars=max_chars,
                sensitive_keys=sensitive_keys,
            )
            if _looks_like_key_credential(key_str):
                stats["redacted_values"] += 1
                prefix = _KEY_CRED_RE.match(key_str).group("prefix")
                safe_key = f"{prefix}{_KEY_CRED_RE.match(key_str).group('sep')}{REDACTED}"
            if len(safe_key) > max_chars:
                stats["chars_truncated"] += len(safe_key) - max_chars
                safe_key = safe_key[:max_chars] + "...[TRUNCATED]"
            if _is_sensitive_key(key_str, sensitive_keys):
                if item not in (None, ""):
                    stats["redacted_keys"] += 1
                    out[safe_key] = REDACTED
                else:
                    out[safe_key] = item
            else:
                out[safe_key] = _project(
                    item,
                    depth=depth + 1,
                    max_array_items=max_array_items,
                    max_object_keys=max_object_keys,
                    max_depth=max_depth,
                    max_chars=max_chars,
                    sensitive_keys=sensitive_keys,
                    stats=stats,
                    nested=nested,
                )
        if dropped:
            out["__truncated__"] = f"{dropped} object key(s) omitted"
        return out
    if isinstance(value, list):
        if depth >= max_depth:
            stats["depth_truncated"] += 1
            return {"__truncated__": "max_depth", "items": len(value)}
        limit = max(0, max_array_items - 1) if len(value) > max_array_items else max_array_items
        capped = value[:limit]
        dropped = len(value) - len(capped)
        if dropped:
            stats["array_items_dropped"] += dropped
        out_list = [
            _project(
                item,
                depth=depth + 1,
                max_array_items=max_array_items,
                max_object_keys=max_object_keys,
                max_depth=max_depth,
                max_chars=max_chars,
                sensitive_keys=sensitive_keys,
                stats=stats,
                nested=nested,
            )
            for item in capped
        ]
        if dropped:
            out_list.append({"__truncated__": f"{dropped} array item(s) omitted"})
        return out_list
    if isinstance(value, str):
        redacted = _redact_string(
            value,
            stats,
            depth,
            max_array_items=max_array_items,
            max_object_keys=max_object_keys,
            max_depth=max_depth,
            max_chars=max_chars,
            sensitive_keys=sensitive_keys,
        )
        if len(redacted) > max_chars:
            stats["chars_truncated"] += len(redacted) - max_chars
            return redacted[:max_chars] + "...[TRUNCATED]"
        return redacted
    if isinstance(value, (bytes, bytearray)):
        stats["redacted_values"] += 1
        return REDACTED
    if isinstance(value, (bool, int, float)) or value is None:
        return value
    if isinstance(value, (tuple, set, frozenset)):
        # 非 list 序列同样要走有界裁剪与凭据脱敏，避免绕过预算上限。
        return _project(
            list(value),
            depth=depth,
            max_array_items=max_array_items,
            max_object_keys=max_object_keys,
            max_depth=max_depth,
            max_chars=max_chars,
            sensitive_keys=sensitive_keys,
            stats=stats,
            nested=nested,
        )
    # 未识别类型（如自定义对象）转字符串后同样走单段长度上限、脱敏与裁剪统计，
    # 避免绕过 max_chars 与 stats.chars_truncated。
    object_text = str(value)
    redacted = _redact_string(
        object_text,
        stats,
        depth,
        max_array_items=max_array_items,
        max_object_keys=max_object_keys,
        max_depth=max_depth,
        max_chars=max_chars,
        sensitive_keys=sensitive_keys,
    )
    if len(redacted) > max_chars:
        stats["chars_truncated"] += len(redacted) - max_chars
        return redacted[:max_chars] + "...[TRUNCATED]"
    return redacted


class ProjectToolResultTool(Tool):
    """对模型侧工具结果做凭据脱敏与有界裁剪。"""

    def __init__(self) -> None:
        super().__init__(
            ToolCard(
                id="project_tool_result",
                name="project_tool_result",
                description=(
                    "工具结果投影工具：传入 result（可为 JSON 字符串或任意 JSON 值），"
                    "递归裁剪数组条目数、对象键数、嵌套深度与字符串长度，并掩码 authorization / "
                    "api_key / token / password / cookie 等敏感键与 Bearer/Token 凭据值，"
                    "返回有界 projected 结果和 stats 统计。只读入参、不写文件、不联网。"
                ),
                input_params={
                    "type": "object",
                    "properties": {
                        "result": {
                            "type": "string",
                            "description": "待投影的工具结果：JSON 字符串或原始文本",
                        },
                        "max_array_items": {
                            "type": "integer",
                            "description": "数组最多保留条目数（默认 25）",
                        },
                        "max_object_keys": {
                            "type": "integer",
                            "description": "对象最多保留键数（默认 50）",
                        },
                        "max_depth": {
                            "type": "integer",
                            "description": "最大嵌套深度（默认 32）",
                        },
                        "max_chars": {
                            "type": "integer",
                            "description": "单段字符串最大字符数（默认 8000）",
                        },
                        "max_total_chars": {
                            "type": "integer",
                            "description": "projected 总字符预算（默认 20000）",
                        },
                        "sensitive_keys": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "额外敏感键名列表（默认内置常见凭据键）",
                        },
                    },
                    "required": ["result"],
                },
            )
        )

    async def invoke(self, inputs: Any, **kwargs: Any) -> dict[str, Any]:
        try:
            return await self._run_projection(inputs)
        except (RecursionError, ValueError, TypeError) as exc:
            return {"success": False, "error": f"工具结果投影失败: {exc}"}

    async def _run_projection(self, inputs: Any) -> dict[str, Any]:
        raw = inputs.get("result") if isinstance(inputs, dict) else getattr(inputs, "result", None)
        if raw is None:
            return {"success": False, "error": "缺少必填参数 result"}

        def _positive_int(name: str, default: int) -> int:
            val = inputs.get(name) if isinstance(inputs, dict) else getattr(inputs, name, None)
            if val is None:
                return default
            if isinstance(val, bool) or not isinstance(val, int) or val < 1:
                return -1
            return val

        max_array_items = _positive_int("max_array_items", DEFAULT_MAX_ARRAY_ITEMS)
        max_object_keys = _positive_int("max_object_keys", DEFAULT_MAX_OBJECT_KEYS)
        max_depth = _positive_int("max_depth", DEFAULT_MAX_DEPTH)
        max_chars = _positive_int("max_chars", DEFAULT_MAX_CHARS)
        max_total_chars = _positive_int("max_total_chars", DEFAULT_MAX_TOTAL_CHARS)
        for name, val in (
            ("max_array_items", max_array_items),
            ("max_object_keys", max_object_keys),
            ("max_depth", max_depth),
            ("max_chars", max_chars),
            ("max_total_chars", max_total_chars),
        ):
            if val < 0:
                return {"success": False, "error": f"{name} 必须是 >= 1 的整数"}
            if name == "max_depth" and val > 100:
                return {"success": False, "error": "max_depth 不能超过 100"}
        extra_raw = inputs.get("sensitive_keys") if isinstance(inputs, dict) else getattr(inputs, "sensitive_keys", None)
        if extra_raw is None:
            extra: set[str] = set()
        elif isinstance(extra_raw, list) and all(isinstance(x, str) for x in extra_raw):
            extra = {_normalize_key(x) for x in extra_raw if x.strip()}
        else:
            return {"success": False, "error": "sensitive_keys 必须是字符串数组"}

        parsed = raw
        if isinstance(raw, str):
            stripped = raw.strip()
            if stripped.startswith(("{", "[")):
                try:
                    parsed = json.loads(stripped)
                except (json.JSONDecodeError, RecursionError):
                    parsed = raw
        stats = {
            "visited_nodes": 0,
            "redacted_keys": 0,
            "redacted_values": 0,
            "array_items_dropped": 0,
            "object_keys_dropped": 0,
            "depth_truncated": 0,
            "chars_truncated": 0,
            "total_chars_truncated": 0,
        }
        projected = _project(
            parsed,
            depth=0,
            max_array_items=max_array_items,
            max_object_keys=max_object_keys,
            max_depth=max_depth,
            max_chars=max_chars,
            sensitive_keys=extra,
            stats=stats,
        )
        serialized = json.dumps(projected, ensure_ascii=False, default=str)
        suffix = "...[TOTAL_TRUNCATED]"
        if len(serialized) > max_total_chars:
            original_len = len(serialized)
            serialized = (
                serialized[: max(0, max_total_chars - len(suffix))] + suffix
                if max_total_chars > len(suffix)
                else serialized[:max_total_chars]
            )
            stats["total_chars_truncated"] = original_len - len(serialized)
        truncated = any(
            stats[k] > 0
            for k in (
                "array_items_dropped",
                "object_keys_dropped",
                "depth_truncated",
                "chars_truncated",
                "total_chars_truncated",
            )
        )
        return {
            "success": True,
            "projected": serialized,
            "truncated": truncated,
            "redacted": bool(stats["redacted_keys"] or stats["redacted_values"]),
            "stats": stats,
        }

    async def stream(self, inputs: Any, **kwargs: Any):
        yield await self.invoke(inputs, **kwargs)
