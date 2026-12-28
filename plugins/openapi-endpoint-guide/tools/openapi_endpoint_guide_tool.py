# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""OpenAPI 接口速查工具：把本地 OpenAPI 3 / Swagger 2 JSON 规范整理为端点清单与 curl 示例。

继承 ``openjiuwen.core.foundation.tool.Tool``，通过 ``ToolCard`` 声明能力。
纯标准库实现：不联网、不写文件、无三方依赖、无运行时对象注入。
"""

from __future__ import annotations

import json
import re
import shlex
from typing import Any

from openjiuwen.core.foundation.tool import Tool, ToolCard

MAX_SPEC_CHARS = 200_000
MAX_ENDPOINTS = 100
DEFAULT_MAX_ENDPOINTS = 50
MAX_PARAM_CHARS = 64
_MAX_TEXT_CHARS = 120
_METHODS = ("get", "put", "post", "delete", "options", "head", "patch", "trace")
_STATUS_RE = re.compile(r"^(?:[1-5]\d\d|default)$")
_CLEAN_RE = re.compile(r"[#\[\]`>|]")
_CTRL_RE = re.compile(r"[\x00-\x1f\x7f]")
# Base URLs are concatenated with endpoint paths, so they must not contain
# query/fragment/Markdown delimiters either.
_URL_RE = re.compile(r"^https?://[^\s\x00-\x1f\x7f<>|`?#]+$")
_HOST_RE = re.compile(r"^[^\s\x00-\x1f\x7f<>|`?#/]+$")
_BASE_PATH_RE = re.compile(r"^/[^\s\x00-\x1f\x7f<>|`?#]*$")


class OpenApiEndpointGuideTool(Tool):
    """把 OpenAPI 3 / Swagger 2 JSON 规范整理为端点表与 shell 安全的 curl 示例。"""

    def __init__(self) -> None:
        super().__init__(
            ToolCard(
                id="openapi_endpoint_guide",
                name="openapi_endpoint_guide",
                description=(
                    "OpenAPI 接口速查工具：当用户给出一段 OpenAPI 3 或 Swagger 2 JSON 规范，"
                    "希望列出接口端点、响应码或生成 curl 调用示例时调用。给定 spec 文本，"
                    "纯本地确定性解析并返回 Markdown 端点清单、结构化明细与 shell 安全的 curl 示例；"
                    "不联网、不写文件、不臆造规范里没有的参数或请求体。"
                ),
                input_params={
                    "type": "object",
                    "properties": {
                        "spec": {
                            "type": "string",
                            "description": "OpenAPI 3 或 Swagger 2 的 JSON 规范文本",
                        },
                        "base_url": {
                            "type": "string",
                            "description": "可选，覆盖规范中的服务地址（须为 http(s) URL）",
                        },
                        "method": {
                            "type": "string",
                            "description": "可选，仅输出该 HTTP 方法（如 get）",
                        },
                        "max_endpoints": {
                            "type": "integer",
                            "description": "最多输出端点数，默认 50，范围 1-100",
                        },
                    },
                    "required": ["spec"],
                },
            )
        )

    async def invoke(self, inputs: Any, **kwargs: Any) -> dict[str, Any]:
        spec = self._get(inputs, "spec")
        if not isinstance(spec, str) or not spec.strip():
            return {"success": False, "error": "缺少必填参数 spec：请提供 OpenAPI JSON 规范文本"}
        if len(spec) > MAX_SPEC_CHARS:
            return {
                "success": False,
                "error": f"spec 超过 {MAX_SPEC_CHARS} 字符上限，请分段或精简后传入",
            }
        try:
            doc = json.loads(spec)
        except (ValueError, RecursionError):
            return {"success": False, "error": "spec 不是合法的 JSON 文本"}
        if not isinstance(doc, dict):
            return {"success": False, "error": "spec 顶层必须是 JSON 对象"}

        version = self._detect_version(doc)
        if version is None:
            return {"success": False, "error": "仅支持 OpenAPI 3.x（openapi 字段）或 Swagger 2.0（swagger 字段）"}

        raw_base = self._get(inputs, "base_url")
        spec_url = self._base_url_from_spec(doc, version)
        if raw_base is not None:
            if not isinstance(raw_base, str) or not _URL_RE.match(raw_base.strip()):
                return {"success": False, "error": "base_url 必须是合法的 http(s) URL，且不含空白、控制字符或 ?/#"}
            base_url = raw_base.strip().rstrip("/")
            base_source = "input"
        elif spec_url:
            base_url = spec_url.rstrip("/")
            base_source = "spec"
        else:
            base_url = "https://api.example.com"
            base_source = "default"

        raw_method = self._get(inputs, "method")
        if raw_method is not None:
            if not isinstance(raw_method, str) or raw_method.strip().lower() not in _METHODS:
                return {"success": False, "error": "method 必须是受支持的 HTTP 方法，如 get / post"}
            method_filter = raw_method.strip().lower()
        else:
            method_filter = None

        raw_max = self._get(inputs, "max_endpoints")
        try:
            max_val = DEFAULT_MAX_ENDPOINTS if raw_max is None else int(raw_max)
        except (TypeError, ValueError, OverflowError):
            return {"success": False, "error": "max_endpoints 必须是整数"}
        max_val = max(1, min(MAX_ENDPOINTS, max_val))

        paths = doc.get("paths")
        if not isinstance(paths, dict):
            return {"success": False, "error": "规范缺少合法的 paths 对象"}

        endpoints, truncated, skipped = self._collect(doc, paths, base_url, method_filter, max_val)
        markdown = self._render(version, base_url, endpoints, truncated, skipped, bool(method_filter))
        return {
            "success": True,
            "spec_version": version,
            "base_url": base_url,
            "base_url_source": base_source,
            "base_url_from_spec": base_source == "spec",
            "counts": {
                "endpoints": len(endpoints),
                "truncated_endpoints": truncated,
                "skipped_operations": skipped,
            },
            "items": {"endpoints": endpoints},
            "markdown": markdown,
        }

    async def stream(self, inputs: Any, **kwargs: Any):
        yield await self.invoke(inputs, **kwargs)

    @staticmethod
    def _get(inputs: Any, key: str) -> Any:
        if isinstance(inputs, dict):
            return inputs.get(key)
        return getattr(inputs, key, None)

    @staticmethod
    def _detect_version(doc: dict[str, Any]) -> str | None:
        oa = doc.get("openapi")
        if isinstance(oa, str) and re.fullmatch(r"3\.\d+(?:\.\d+)?", oa.strip()):
            return oa.strip()
        sw = doc.get("swagger")
        if isinstance(sw, str) and re.fullmatch(r"2\.\d+(?:\.\d+)?", sw.strip()):
            return sw.strip()
        return None

    @staticmethod
    def _base_url_from_spec(doc: dict[str, Any], version: str) -> str | None:
        if version.startswith("3."):
            servers = doc.get("servers")
            if isinstance(servers, list):
                for server in servers:
                    url = server.get("url") if isinstance(server, dict) else None
                    if isinstance(url, str) and _URL_RE.match(url.strip()):
                        return url.strip()
            return None
        host = doc.get("host")
        if not isinstance(host, str) or not _HOST_RE.match(host.strip()):
            return None
        schemes = doc.get("schemes")
        scheme = "https"
        if isinstance(schemes, list) and schemes and isinstance(schemes[0], str):
            if schemes[0].strip() in ("http", "https"):
                scheme = schemes[0].strip()
        base_path = doc.get("basePath")
        suffix = ""
        if isinstance(base_path, str) and _BASE_PATH_RE.match(base_path.strip()):
            suffix = base_path.strip()
        return f"{scheme}://{host.strip()}{suffix}"

    @staticmethod
    def _clean_text(value: Any, limit: int = _MAX_TEXT_CHARS) -> str:
        if not isinstance(value, str):
            return ""
        text = _CLEAN_RE.sub("", " ".join(_CTRL_RE.sub(" ", value).split()))
        return text[:limit].strip()

    @staticmethod
    def _parameters(path_item: dict[str, Any], operation: dict[str, Any]) -> list[dict[str, Any]]:
        # OpenAPI parameter override semantics: operation-level parameters
        # replace path-level ones with the same (in, name). Iterate operation
        # first so its definition wins and deduplication keeps precedence.
        merged: list[dict[str, Any]] = []
        seen: set[tuple[str, str]] = set()
        for source in (operation.get("parameters"), path_item.get("parameters")):
            if not isinstance(source, list):
                continue
            for param in source[:50]:
                if not isinstance(param, dict):
                    continue
                name = OpenApiEndpointGuideTool._clean_text(param.get("name"), MAX_PARAM_CHARS)
                location = param.get("in")
                if not name or location not in ("path", "query", "header"):
                    continue
                if _CTRL_RE.search(name) or name in ("<value>", "{}"):
                    continue
                key = (location, name)
                if key in seen:
                    continue
                seen.add(key)
                merged.append(
                    {
                        "name": name,
                        "in": location,
                        "required": param.get("required") is True or location == "path",
                    }
                )
        return merged[:50]

    @staticmethod
    def _status_codes(operation: dict[str, Any]) -> list[str]:
        responses = operation.get("responses")
        if not isinstance(responses, dict):
            return []
        return sorted(k.strip() for k in responses if isinstance(k, str) and _STATUS_RE.match(k.strip()))[:50]

    @staticmethod
    def _curl(
        method: str, url: str, params: list[dict[str, Any]], has_body: bool, needs_auth: bool
    ) -> str:
        parts = ["curl", "-X", method.upper(), shlex.quote(url)]
        if needs_auth:
            parts.append("-H 'Authorization: <token>'")
        for param in params:
            if param["in"] == "header" and param["required"]:
                parts.append(shlex.quote("-H"))
                parts.append(shlex.quote(f"{param['name']}: <value>"))
        query_required = [p["name"] for p in params if p["in"] == "query" and p["required"]]
        if query_required:
            pairs = "&".join(f"{name}=<value>" for name in query_required)
            parts[3] = shlex.quote(f"{url}?{pairs}") if "?" not in url else shlex.quote(f"{url}&{pairs}")
        if has_body:
            parts.append("-H 'Content-Type: application/json'")
            parts.append("-d '<request body>'")
        return " ".join(parts)

    @staticmethod
    def _has_security(security: Any) -> bool:
        """Only a non-empty requirement object demands auth; [{}] is anonymous."""
        return isinstance(security, list) and any(
            isinstance(item, dict) and item for item in security
        )

    @staticmethod
    def _collect(
        doc: dict[str, Any],
        paths: dict[str, Any],
        base_url: str,
        method_filter: str | None,
        max_val: int,
    ) -> tuple[list[dict[str, Any]], int, int]:
        endpoints: list[dict[str, Any]] = []
        truncated = 0
        skipped = 0
        top_security = doc.get("security")
        global_needs_auth = OpenApiEndpointGuideTool._has_security(top_security)
        for raw_path in sorted(paths):
            path = raw_path.strip()
            if (not path.startswith("/") or _CTRL_RE.search(path)
                    or any(ch in path for ch in ("?", "#", "|", "`", "<", ">", "[", "]"))):
                skipped += 1
                continue
            path_item = paths[raw_path]
            if not isinstance(path_item, dict):
                skipped += 1
                continue
            for method in _METHODS:
                if method_filter and method != method_filter:
                    continue
                operation = path_item.get(method)
                if operation is None:
                    continue
                if not isinstance(operation, dict):
                    skipped += 1
                    continue
                if len(endpoints) >= max_val:
                    truncated += 1
                    continue
                params = OpenApiEndpointGuideTool._parameters(path_item, operation)
                path_params = {p["name"] for p in params if p["in"] == "path"}
                safe_path = re.sub(
                    r"\{([^{}]+)\}",
                    lambda m: "{" + (m.group(1) if m.group(1) in path_params else "<name>") + "}",
                    path,
                )
                url = base_url + safe_path
                has_body = False
                if method in ("post", "put", "patch"):
                    body = operation.get("requestBody")
                    has_body = (isinstance(body, dict) and isinstance(body.get("content"), dict)
                                and bool(body["content"]))
                    if not has_body and isinstance(operation.get("parameters"), list):
                        has_body = any(
                            isinstance(p, dict) and p.get("in") == "body"
                            for p in operation["parameters"][:50]
                        )
                # An explicit operation-level security list overrides global
                # security: [] means disabled, [{}] means anonymous.
                op_security = operation.get("security")
                if isinstance(op_security, list):
                    needs_auth = OpenApiEndpointGuideTool._has_security(op_security)
                else:
                    needs_auth = bool(global_needs_auth)
                statuses = OpenApiEndpointGuideTool._status_codes(operation)
                endpoints.append(
                    {
                        "method": method.upper(),
                        "path": safe_path,
                        "summary": OpenApiEndpointGuideTool._clean_text(
                            operation.get("summary") or operation.get("description")
                        ),
                        "status_codes": statuses,
                        "parameters": params,
                        "auth_required": needs_auth,
                        "request_body": has_body,
                        "curl": OpenApiEndpointGuideTool._curl(
                            method, url, params, has_body, needs_auth
                        ),
                    }
                )
        return endpoints, truncated, skipped

    @staticmethod
    def _render(
        version: str,
        base_url: str,
        endpoints: list[dict[str, Any]],
        truncated: int,
        skipped: int,
        filtered: bool,
    ) -> str:
        lines = [
            "# OpenAPI 端点速查",
            "",
            f"- 规范版本：{OpenApiEndpointGuideTool._clean_text(version, 40)}",
            f"- 服务地址：{OpenApiEndpointGuideTool._clean_text(base_url, 300)}",
            "",
            "## 端点清单",
            "",
        ]
        if not endpoints:
            lines.append("- （未从规范中识别到端点）")
        else:
            lines.append("| 方法 | 路径 | 说明 | 响应码 | 认证 | 请求体 |")
            lines.append("| --- | --- | --- | --- | --- | --- |")
            for ep in endpoints:
                desc = ep["summary"] or "—"
                statuses = ", ".join(ep["status_codes"]) or "—"
                auth = "需要" if ep["auth_required"] else "未声明"
                body = "是" if ep["request_body"] else "否"
                lines.append(
                    f"| {ep['method']} | `{ep['path']}` | {desc} | {statuses} | {auth} | {body} |"
                )
            lines.append("")
            lines.append("## curl 示例")
            lines.append("")
            for ep in endpoints:
                lines.append(f"### {ep['method']} `{ep['path']}`")
                lines.append("")
                lines.append("```sh")
                lines.append(ep["curl"])
                lines.append("```")
                lines.append("")
        lines.append(
            "> 本清单由本地确定性规则生成，仅包含规范中出现的内容；"
            f"因上限截断端点：{truncated}；跳过的非法路径/操作：{skipped}；"
            f"按方法过滤：{'是' if filtered else '否'}。占位符需用户自行填写。"
        )
        return "\n".join(lines)
