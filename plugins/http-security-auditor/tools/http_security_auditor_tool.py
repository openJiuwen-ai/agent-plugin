# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""HTTP 安全报文与 JWT 离线审计工具。

继承 ``openjiuwen.core.foundation.tool.Tool``，通过 ``ToolCard`` 声明能力。
纯标准库实现（``base64`` + ``json`` + ``re`` + ``urllib.parse``）：
- ``import`` 期无副作用；不联网、不起子进程、不写文件。
- 自动脱敏输出中的敏感请求头（Authorization / Cookie / X-Api-Key）与 JWT 签名段。
"""

from __future__ import annotations

import base64
import json
import re
import urllib.parse
from typing import Any

from openjiuwen.core.foundation.tool import Tool, ToolCard

_MAX_INPUT_BYTES = 512 * 1024  # 512KB
_SENSITIVE_HEADERS = frozenset(
    {"authorization", "proxy-authorization", "cookie", "x-api-key", "x-auth-token"}
)
_SENSITIVE_JWT_KEYS = frozenset({"password", "secret", "private_key", "credit_card"})
_SENSITIVE_QUERY_KEYS = frozenset(
    {"token", "access_token", "api_key", "apikey", "secret", "password", "passwd", "pwd", "jwt"}
)
_RESPONSE_STATUS_RE = re.compile(r"^HTTP/\d(?:\.\d)?\s+(\d{3})(?:\s+(.*))?$", re.IGNORECASE)
_REQUEST_LINE_RE = re.compile(
    r"^(GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS|TRACE|CONNECT)\s+(\S+)\s+HTTP/\d(?:\.\d)?$",
    re.IGNORECASE,
)
_SEVERITY_WEIGHT = {"critical": 30, "high": 20, "medium": 10, "low": 5, "info": 0}
_SEVERITY_RANK = {"critical": 4, "high": 3, "medium": 2, "low": 1, "info": 0}


def _mask_secret(value: str) -> str:
    """隐藏敏感凭据；短凭据全量打码，长凭据仅保留极短前后缀。"""
    stripped = value.strip()
    if len(stripped) <= 12:
        return "***"
    return f"{stripped[:3]}...{stripped[-2:]}"


def _mask_set_cookie(value: str) -> str:
    """保留 Set-Cookie 名称与安全属性，脱敏 Cookie 值部分。"""
    parts = value.split(";")
    first = parts[0]
    if "=" in first:
        cookie_name, cookie_val = first.split("=", 1)
        masked_first = f"{cookie_name.strip()}={_mask_secret(cookie_val)}"
    else:
        masked_first = "***"
    if len(parts) == 1:
        return masked_first
    return ";".join([masked_first, *parts[1:]])


def _b64url_decode_json(segment: str) -> tuple[dict[str, Any] | None, str | None]:
    """安全解码 JWT 的 base64url JSON 段。"""
    padded = segment + "=" * (-len(segment) % 4)
    try:
        raw = base64.urlsafe_b64decode(padded.encode("ascii"))
        obj = json.loads(raw.decode("utf-8"))
    except Exception as exc:  # noqa: BLE001
        return None, f"JWT Base64URL/JSON 解码失败：{exc}"
    if not isinstance(obj, dict):
        return None, "JWT 段解析结果不是 JSON 对象"
    return obj, None


def audit_jwt(token: str) -> tuple[dict[str, Any], list[dict[str, str]]]:
    """离线解码并审计 JWT Header 与 Payload（不验证远端密钥，不回显签名）。"""
    findings: list[dict[str, str]] = []
    parts = token.strip().split(".")
    if len(parts) != 3:
        return {"valid_structure": False, "error": "JWT 必须包含 3 段（header.payload.signature）"}, [
            {
                "severity": "medium",
                "category": "jwt",
                "title": "JWT 结构非法",
                "evidence": f"检测到 {len(parts)} 段，标准 JWT 为 3 段",
                "remediation": "检查令牌是否被截断或格式错误。",
            }
        ]

    header, h_err = _b64url_decode_json(parts[0])
    payload, p_err = _b64url_decode_json(parts[1])
    if h_err or p_err or header is None or payload is None:
        return {"valid_structure": False, "error": h_err or p_err or "JWT 解码失败"}, [
            {
                "severity": "medium",
                "category": "jwt",
                "title": "JWT 解码失败",
                "evidence": str(h_err or p_err),
                "remediation": "确认传入的是标准 Base64URL 编码的 JWT。",
            }
        ]

    alg = str(header.get("alg") or "").strip()
    if alg.lower() == "none" or not alg:
        findings.append(
            {
                "severity": "critical",
                "category": "jwt",
                "title": "JWT 允许 alg=none 或空算法",
                "evidence": f"header.alg={alg!r}",
                "remediation": "服务端必须强制白名单算法（如 RS256/ES256/HS256），显式拒绝 alg=none。",
            }
        )
    if not parts[2]:
        findings.append(
            {
                "severity": "critical",
                "category": "jwt",
                "title": "JWT 缺少签名段",
                "evidence": "signature 段为空",
                "remediation": "拒绝无签名令牌并校验服务端签名验证逻辑。",
            }
        )
    if "exp" not in payload:
        findings.append(
            {
                "severity": "high",
                "category": "jwt",
                "title": "JWT 缺少过期时间声明（exp）",
                "evidence": "payload 中未包含 exp 字段",
                "remediation": "为所有访问令牌设置较短的 exp 过期时间并配合刷新机制。",
            }
        )
    for sensitive_key in sorted(_SENSITIVE_JWT_KEYS):
        if sensitive_key in {k.lower() for k in payload}:
            findings.append(
                {
                    "severity": "high",
                    "category": "jwt",
                    "title": "JWT Payload 疑似包含明文敏感字段",
                    "evidence": f"payload 包含敏感键：{sensitive_key}",
                    "remediation": "JWT Payload 仅 Base64 编码不加密，禁止存放密码或密钥。",
                }
            )

    safe_payload = {
        k: ("***" if k.lower() in _SENSITIVE_JWT_KEYS else v)
        for k, v in payload.items()
    }
    return (
        {
            "valid_structure": True,
            "header": header,
            "payload": safe_payload,
            "has_signature": bool(parts[2]),
        },
        findings,
    )


def _parse_raw_http(raw_http: str) -> dict[str, Any]:
    """解析原始 HTTP 请求或响应的起始行与头部。"""
    normalized = raw_http.replace("\r\n", "\n").strip("\n")
    head_part = normalized.split("\n\n", 1)[0]
    lines = [line for line in head_part.split("\n") if line.strip()]
    if not lines:
        return {"kind": "unknown", "start_line": "", "headers": []}

    start_line = lines[0].strip()
    headers: list[tuple[str, str]] = []
    kind = "unknown"
    target: str | None = None

    resp_match = _RESPONSE_STATUS_RE.match(start_line)
    req_match = _REQUEST_LINE_RE.match(start_line)
    if resp_match:
        kind = "response"
        header_lines = lines[1:]
    elif req_match:
        kind = "request"
        target = req_match.group(2)
        header_lines = lines[1:]
    else:
        header_lines = lines

    for line in header_lines:
        if ":" not in line:
            continue
        name, value = line.split(":", 1)
        if name.strip():
            headers.append((name.strip(), value.strip()))

    if kind == "unknown" and headers:
        header_names = {k.lower() for k, _ in headers}
        if header_names & {"set-cookie", "strict-transport-security", "content-security-policy", "server"}:
            kind = "response"
        elif header_names & {"host", "user-agent", "cookie", "authorization"}:
            kind = "request"
        else:
            kind = "response"

    return {
        "kind": kind,
        "start_line": start_line,
        "target": target,
        "headers": headers,
    }


def _audit_response_headers(headers: list[tuple[str, str]]) -> list[dict[str, str]]:
    """审计 HTTP 响应安全头、Cookie 属性与 CORS 策略。"""
    findings: list[dict[str, str]] = []
    lower_map: dict[str, list[str]] = {}
    for name, value in headers:
        lower_map.setdefault(name.lower(), []).append(value)

    required_headers = [
        ("strict-transport-security", "medium", "缺少 HSTS（Strict-Transport-Security）响应头",
         "添加 Strict-Transport-Security: max-age=31536000; includeSubDomains。"),
        ("content-security-policy", "medium", "缺少 CSP（Content-Security-Policy）响应头",
         "配置最小权限 Content-Security-Policy 以降低 XSS 注入面。"),
        ("x-content-type-options", "low", "缺少 X-Content-Type-Options 响应头",
         "添加 X-Content-Type-Options: nosniff 防止 MIME 类型嗅探。"),
        ("x-frame-options", "low", "缺少点击劫持防护头（X-Frame-Options / frame-ancestors）",
         "添加 X-Frame-Options: DENY 或在 CSP 中配置 frame-ancestors 'none'。"),
    ]
    csp_values = " ".join(lower_map.get("content-security-policy", [])).lower()
    for hdr, sev, title, fix in required_headers:
        if hdr == "x-frame-options" and "frame-ancestors" in csp_values:
            continue
        if hdr not in lower_map:
            findings.append(
                {
                    "severity": sev,
                    "category": "headers",
                    "title": title,
                    "evidence": f"响应中未包含 {hdr}",
                    "remediation": fix,
                }
            )

    acao_list = lower_map.get("access-control-allow-origin", [])
    acac_list = lower_map.get("access-control-allow-credentials", [])
    acao_star = any(v.strip() == "*" for v in acao_list)
    acac_true = any(v.strip().lower() == "true" for v in acac_list)
    if acao_star and acac_true:
        findings.append(
            {
                "severity": "critical",
                "category": "cors",
                "title": "高危 CORS 配置：通配源同时允许携带凭据",
                "evidence": "Access-Control-Allow-Origin: * 且 Access-Control-Allow-Credentials: true",
                "remediation": "改为显式可信 Origin 白名单，严禁通配符与 Allow-Credentials 同时启用。",
            }
        )
    elif acao_star:
        findings.append(
            {
                "severity": "low",
                "category": "cors",
                "title": "CORS 允许任意来源（*）",
                "evidence": "Access-Control-Allow-Origin: *",
                "remediation": "若接口涉及用户私有数据，请改为显式 Origin 白名单。",
            }
        )

    for cookie in lower_map.get("set-cookie", []):
        cookie_name = cookie.split("=", 1)[0].strip()
        attrs = {part.strip().lower().split("=", 1)[0] for part in cookie.split(";")[1:]}
        missing = [flag for flag in ("httponly", "secure", "samesite") if flag not in attrs]
        if missing:
            sev = "high" if ("httponly" in missing or "secure" in missing) else "medium"
            findings.append(
                {
                    "severity": sev,
                    "category": "cookie",
                    "title": f"Set-Cookie `{cookie_name}` 缺少安全属性",
                    "evidence": f"缺失属性：{', '.join(missing)}",
                    "remediation": "为会话类 Cookie 补充 HttpOnly; Secure; SameSite=Lax（或 Strict）。",
                }
            )

    for fp_hdr in ("server", "x-powered-by"):
        for val in lower_map.get(fp_hdr, []):
            if re.search(r"\d+\.\d+", val):
                findings.append(
                    {
                        "severity": "low",
                        "category": "fingerprint",
                        "title": f"响应头 {fp_hdr} 暴露精确版本号",
                        "evidence": f"{fp_hdr}: {val}",
                        "remediation": "在网关或 Web 服务器配置中隐藏精确版本信息。",
                    }
                )
    return findings


def _audit_request(parsed: dict[str, Any]) -> tuple[list[dict[str, str]], str | None]:
    """审计 HTTP 请求行与请求头，并提取 Bearer JWT（如有）。"""
    findings: list[dict[str, str]] = []
    detected_jwt: str | None = None
    target = parsed.get("target") or ""
    if "?" in target:
        query_str = urllib.parse.urlsplit(target).query
        for key, _ in urllib.parse.parse_qsl(query_str, keep_blank_values=True):
            if key.lower() in _SENSITIVE_QUERY_KEYS:
                findings.append(
                    {
                        "severity": "high",
                        "category": "credential",
                        "title": "URL 查询参数疑似暴露敏感凭据",
                        "evidence": f"查询参数包含敏感键：{key}",
                        "remediation": "将 Token/密钥移至 Authorization 请求头或请求体，避免写入日志与 Referer。",
                    }
                )

    for name, value in parsed.get("headers") or []:
        lname = name.lower()
        if lname == "authorization":
            if value.lower().startswith("basic "):
                findings.append(
                    {
                        "severity": "medium",
                        "category": "auth",
                        "title": "请求使用 HTTP Basic 认证",
                        "evidence": f"Authorization: Basic {_mask_secret(value[6:])}",
                        "remediation": "确保全程强制 HTTPS，优先升级为短期有效的 Bearer/OAuth2 令牌。",
                    }
                )
            elif value.lower().startswith("bearer "):
                candidate = value[7:].strip()
                if candidate.count(".") == 2:
                    detected_jwt = candidate
    return findings, detected_jwt


def _render_markdown(
    message_kind: str,
    score: int,
    findings: list[dict[str, str]],
) -> str:
    """渲染审计结果 Markdown 摘要。"""
    lines = [
        f"# HTTP / JWT 安全审计报告（{message_kind}）",
        "",
        f"- 综合评分：**{score} / 100**",
        f"- 风险条目：**{len(findings)} 条**",
        "",
    ]
    if not findings:
        lines.append("未检测到明显安全配置缺陷。")
        return "\n".join(lines)

    lines.extend(
        [
            "| 严重度 | 分类 | 标题 | 证据 | 修复建议 |",
            "| --- | --- | --- | --- | --- |",
        ]
    )
    for item in findings:
        title = item["title"].replace("|", "\\|").replace("\n", " ")
        ev = item["evidence"].replace("|", "\\|").replace("\n", " ")
        fix = item["remediation"].replace("|", "\\|").replace("\n", " ")
        lines.append(
            f"| {item['severity'].upper()} | {item['category']} | {title} | {ev} | {fix} |"
        )
    return "\n".join(lines)


class HttpSecurityAuditorTool(Tool):
    """离线审计原始 HTTP 报文与 JWT 令牌的安全工具。"""

    def __init__(self) -> None:
        super().__init__(
            ToolCard(
                id="http_security_auditor",
                name="http_security_auditor",
                description=(
                    "离线审计原始 HTTP 请求/响应头、Set-Cookie 安全属性、CORS 策略与 JWT 令牌，"
                    "自动脱敏敏感凭据并返回风险清单与 Markdown 报告。"
                ),
                input_params={
                    "type": "object",
                    "properties": {
                        "raw_http": {
                            "type": "string",
                            "description": "原始 HTTP 请求或响应文本（与 jwt_token 至少提供一项）",
                        },
                        "jwt_token": {
                            "type": "string",
                            "description": "待离线解码和审计的 JWT 令牌字符串（可选）",
                        },
                    },
                },
            )
        )

    async def invoke(self, inputs: dict[str, Any], **kwargs: Any) -> dict[str, Any]:
        del kwargs
        if not isinstance(inputs, dict):
            return {"success": False, "error": "inputs 必须是 JSON 对象"}

        raw_http = inputs.get("raw_http")
        jwt_token = inputs.get("jwt_token")
        has_http = isinstance(raw_http, str) and bool(raw_http.strip())
        has_jwt = isinstance(jwt_token, str) and bool(jwt_token.strip())
        if not has_http and not has_jwt:
            return {"success": False, "error": "请至少提供 raw_http 或 jwt_token"}

        if has_http and len(raw_http.encode("utf-8")) > _MAX_INPUT_BYTES:
            return {"success": False, "error": "raw_http 超过 512KB 上限"}

        findings: list[dict[str, str]] = []
        masked_headers: list[dict[str, str]] = []
        message_kind = "jwt-only"
        detected_jwt: str | None = None

        if has_http:
            parsed = _parse_raw_http(raw_http)
            message_kind = parsed["kind"]
            if message_kind == "unknown":
                return {
                    "success": False,
                    "error": "无法解析为合法的 HTTP 请求或响应报文（未检测到有效起始行或头部）",
                }
            for name, value in parsed["headers"]:
                lname = name.lower()
                if lname == "set-cookie":
                    safe_val = _mask_set_cookie(value)
                elif lname in _SENSITIVE_HEADERS:
                    safe_val = _mask_secret(value)
                else:
                    safe_val = value
                masked_headers.append({"name": name, "value": safe_val})
            if message_kind == "response":
                findings.extend(_audit_response_headers(parsed["headers"]))
            elif message_kind == "request":
                req_findings, detected_jwt = _audit_request(parsed)
                findings.extend(req_findings)

        jwt_audit_result: dict[str, Any] | None = None
        effective_jwt = jwt_token.strip() if has_jwt else detected_jwt
        if effective_jwt:
            jwt_audit_result, jwt_findings = audit_jwt(effective_jwt)
            findings.extend(jwt_findings)

        findings.sort(key=lambda x: (-_SEVERITY_RANK.get(x["severity"], 0), x["category"], x["title"]))
        penalty = sum(_SEVERITY_WEIGHT.get(item["severity"], 0) for item in findings)
        score = max(0, 100 - penalty)

        return {
            "success": True,
            "message_kind": message_kind,
            "score": score,
            "findings": findings,
            "masked_headers": masked_headers,
            "jwt_audit": jwt_audit_result,
            "markdown_report": _render_markdown(message_kind, score, findings),
        }

    async def stream(self, inputs: dict[str, Any], **kwargs: Any):
        yield await self.invoke(inputs, **kwargs)
