# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""Offline validator for captured MCP stdio JSON-RPC frames.

Pure stdlib; no subprocess spawning, no file writes, no network access, no
secrets. All data comes from caller-supplied inputs.
"""

from __future__ import annotations

import base64
import json
import re
from typing import Any

from openjiuwen.core.foundation.tool import Tool, ToolCard

JSONRPC_VERSION = "2.0"
CONTAMINATION_HINTS = (
    "INFO",
    "DEBUG",
    "WARNING",
    "ERROR",
    "TRACE",
    "Exception",
    "Traceback",
    "Starting",
    "Listening",
)
MAX_CAPTURE_CHARS = 2_000_000


def _looks_like_protocol_stream(decoded: str) -> bool:
    """A decoded byte stream may start with a contaminated log line or BOM."""
    stripped = decoded.lstrip("﻿")
    return stripped.startswith(("{", "[")) or "\n" in decoded or "\r" in decoded


def _decode_capture(raw: str, encoding: str, fmt: str) -> tuple[str | None, str | None, str]:
    """Decode a captured byte stream encoded as base64 or hex, or plain text.

    Returns (decoded_text, error, decoded_as).
    """
    if encoding not in ("utf-8", "utf-8-sig", "gbk", "latin-1"):
        return None, f"不支持的 encoding: {encoding!r}", "unknown"
    if fmt not in ("auto", "text", "base64", "hex"):
        return None, f"不支持的 format: {fmt!r}", "unknown"
    text = raw.lstrip("﻿")
    if not text.strip():
        return "", None, "text"
    compact = re.sub(r"\s+", "", text)
    if fmt == "text" or (fmt == "auto" and text[0] in "{["):
        return text, None, "text"
    if fmt in ("auto", "hex"):
        if compact and len(compact) % 2 == 0 and re.fullmatch(r"[0-9a-fA-F]+", compact):
            try:
                decoded = bytes.fromhex(compact).decode(encoding)
            except UnicodeDecodeError as exc:
                return None, f"按 {encoding} 解码失败: {exc}（Windows 默认 GBK/CP936 输出常导致此问题）", "hex"
            if fmt == "hex" or (fmt == "auto" and _looks_like_protocol_stream(decoded)):
                return decoded, None, "hex"
        if fmt == "hex":
            return None, "format=hex 但输入不是合法十六进制串", "hex"
    if fmt in ("auto", "base64"):
        # 只有无换行、无空白、长度 4 的倍数的单行串才可能是 base64 字节流；
        # 多行协议文本绝不嗅探成 base64（如混有日志的捕获）。
        is_b64_token = "\n" not in raw and "\r" not in raw and not re.search(r"\s", raw) and len(compact) % 4 == 0
        if fmt == "auto" and not is_b64_token:
            return text, None, "text"
        try:
            data = base64.b64decode(compact, validate=True)
        except ValueError:
            return None, "无法按文本/hex/base64 解析 capture；若为字节流请显式指定 format", "unknown"
        try:
            decoded = data.decode(encoding)
        except UnicodeDecodeError as exc:
            return None, f"按 {encoding} 解码失败: {exc}（Windows 默认 GBK/CP936 输出常导致此问题）", "base64"
        if fmt == "base64" or (fmt == "auto" and _looks_like_protocol_stream(decoded)):
            return decoded, None, "base64"
        return text, None, "text"
    return text, None, "text"


def _valid_input_schema(schema: Any) -> bool:
    return isinstance(schema, dict) and schema.get("type") == "object" and isinstance(schema.get("properties", {}), dict)


def _inspect_payload(
    payload: Any,
    *,
    line_no: int,
    tool_names: dict[str, list[int]],
    list_cursors: list[tuple[str, int]],
    cursor_requests: list[str],
    list_result_lines: list[int],
    findings: list[dict[str, Any]],
    stats: dict[str, int],
) -> None:
    items = payload if isinstance(payload, list) else [payload]
    for item in items:
        if not isinstance(item, dict):
            findings.append({
                "severity": "error",
                "check": "frame.schema",
                "line": line_no,
                "message": "JSON-RPC 帧顶层必须是对象",
            })
            continue
        if item.get("jsonrpc") != JSONRPC_VERSION:
            findings.append({
                "severity": "error",
                "check": "frame.jsonrpc",
                "line": line_no,
                "message": f"jsonrpc 字段必须为 '2.0'，当前为 {item.get('jsonrpc')!r}",
            })
        if "id" not in item and "method" not in item:
            findings.append({
                "severity": "error",
                "check": "frame.schema",
                "line": line_no,
                "message": "JSON-RPC 帧缺少 id 与 method",
            })
        if isinstance(item.get("error"), dict):
            findings.append({
                "severity": "warning",
                "check": "frame.error_response",
                "line": line_no,
                "message": f"JSON-RPC 错误响应（code={item['error'].get('code')}）: {str(item['error'].get('message'))[:120]}",
            })
        params = item.get("params")
        if isinstance(params, dict) and item.get("method") == "tools/list" and isinstance(params.get("cursor"), str):
            cursor_requests.append(params["cursor"])
        result = item.get("result")
        if isinstance(result, dict) and "tools" in result:
            tools = result.get("tools")
            if not isinstance(tools, list):
                findings.append({
                    "severity": "error",
                    "check": "tools.schema",
                    "line": line_no,
                    "message": "tools/list 的 result.tools 必须是数组",
                })
            else:
                for tool in tools:
                    if not isinstance(tool, dict) or not isinstance(tool.get("name"), str) or not tool["name"]:
                        findings.append({
                            "severity": "error",
                            "check": "tools.schema",
                            "line": line_no,
                            "message": "工具条目缺少字符串 name",
                        })
                        continue
                    name = tool["name"]
                    tool_names.setdefault(name, []).append(line_no)
                    if not _valid_input_schema(tool.get("inputSchema")):
                        findings.append({
                            "severity": "error",
                            "check": "tools.inputSchema",
                            "line": line_no,
                            "message": f"工具 {name!r} 的 inputSchema 不是合法的 object Schema",
                        })
            cursor = result.get("nextCursor")
            if isinstance(cursor, str) and cursor:
                list_cursors.append((cursor, line_no))
            stats["tools_list_frames"] += 1
            list_result_lines.append(line_no)


class CheckMcpStdioFramesTool(Tool):
    """离线解析捕获的 MCP stdio 协议流并输出结构化缺陷清单。"""

    def __init__(self) -> None:
        super().__init__(
            ToolCard(
                id="check_mcp_stdio_frames",
                name="check_mcp_stdio_frames",
                description=(
                    "MCP stdio 协议帧离线体检工具：传入 capture（捕获的 stdout 文本，或 base64/hex 编码的字节流）、"
                    "可选 encoding（utf-8 / utf-8-sig / gbk / latin-1）与 expected_tool_names，"
                    "检测混入的非 JSON-RPC 日志行、解码失败、畸形帧、tools/list 分页 nextCursor 遗漏、"
                    "重复工具名与非法 inputSchema。不启动子进程、不写文件、不联网。"
                ),
                input_params={
                    "type": "object",
                    "properties": {
                        "capture": {
                            "type": "string",
                            "description": "捕获的 MCP stdio 输出（纯文本或 base64/hex 字节串）",
                        },
                        "encoding": {
                            "type": "string",
                            "description": "字节流解码编码，默认 utf-8；Windows GBK 输出可传 gbk",
                        },
                        "format": {
                            "type": "string",
                            "description": "capture 格式：auto（默认）/ text / base64 / hex；字节流建议显式指定",
                        },
                        "expected_tool_names": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "可选：期望在工具清单里出现的工具名，用于核对分页完整性",
                        },
                    },
                    "required": ["capture"],
                },
            )
        )

    async def invoke(self, inputs: Any, **kwargs: Any) -> dict[str, Any]:
        capture = inputs.get("capture") if isinstance(inputs, dict) else getattr(inputs, "capture", None)
        if not isinstance(capture, str):
            return {
                "success": False,
                "error": "缺少必填参数 capture（字符串）",
                "errors": [{"severity": "error", "check": "capture.missing", "message": "缺少必填参数 capture（字符串）"}],
                "warnings": [],
                "stats": {},
            }
        if not capture.strip():
            msg = "capture 为空或纯空白，无法进行 JSON-RPC 帧诊断"
            return {
                "success": False,
                "error": msg,
                "errors": [{"severity": "error", "check": "capture.missing", "message": msg}],
                "warnings": [],
                "stats": {},
            }
        encoding = inputs.get("encoding") if isinstance(inputs, dict) else getattr(inputs, "encoding", None)
        encoding = encoding.strip().lower() if isinstance(encoding, str) and encoding.strip() else "utf-8"
        fmt = inputs.get("format") if isinstance(inputs, dict) else getattr(inputs, "format", None)
        fmt = fmt.strip().lower() if isinstance(fmt, str) and fmt.strip() else "auto"
        expected_raw = inputs.get("expected_tool_names") if isinstance(inputs, dict) else getattr(inputs, "expected_tool_names", None)
        if expected_raw is not None and (
            not isinstance(expected_raw, list) or not all(isinstance(x, str) for x in expected_raw)
        ):
            msg = "expected_tool_names 必须是字符串数组"
            return {
                "success": False,
                "error": msg,
                "errors": [{"severity": "error", "check": "capture.param", "message": msg}],
                "warnings": [],
                "stats": {},
            }
        expected = set(expected_raw or ())

        if len(capture) > MAX_CAPTURE_CHARS:
            msg = f"capture 超过 {MAX_CAPTURE_CHARS} 字符上限"
            return {
                "success": False,
                "error": msg,
                "errors": [{"severity": "error", "check": "capture.limit", "message": msg}],
                "warnings": [],
                "stats": {},
            }
        decoded, decode_err, decoded_as = _decode_capture(capture, encoding, fmt)
        if decode_err is not None or decoded is None:
            msg = decode_err or "解码失败"
            return {
                "success": False,
                "error": msg,
                "check": "encoding",
                "decoded_as": decoded_as,
                "errors": [{"severity": "error", "check": "encoding", "message": msg}],
                "warnings": [],
                "stats": {},
            }
        if len(decoded) > MAX_CAPTURE_CHARS:
            msg = f"capture 超过 {MAX_CAPTURE_CHARS} 字符上限"
            return {
                "success": False,
                "error": msg,
                "errors": [{"severity": "error", "check": "capture.limit", "message": msg}],
                "warnings": [],
                "stats": {},
            }

        if not decoded.lstrip("﻿").strip():
            msg = "capture 解码后为空或纯空白，无法进行 JSON-RPC 帧诊断"
            return {
                "success": False,
                "error": msg,
                "errors": [{"severity": "error", "check": "capture.missing", "message": msg}],
                "warnings": [],
                "stats": {},
            }
        findings: list[dict[str, Any]] = []
        stats = {
            "lines": 0,
            "parsed_frames": 0,
            "contaminated_lines": 0,
            "malformed_frames": 0,
            "tools_list_frames": 0,
        }
        tool_names: dict[str, list[int]] = {}
        list_cursors: list[tuple[str, int]] = []
        cursor_requests: list[str] = []
        list_result_lines: list[int] = []

        for line_no, raw_line in enumerate(decoded.lstrip("﻿").split("\n"), start=1):
            line = raw_line.rstrip("\r")
            stats["lines"] += 1
            if not line.strip():
                continue
            try:
                payload = json.loads(line)
            except (json.JSONDecodeError, RecursionError) as exc:
                stats["malformed_frames"] += 1
                hinted = any(h in line for h in CONTAMINATION_HINTS)
                if hinted:
                    stats["contaminated_lines"] += 1
                findings.append({
                    "severity": "error",
                    "check": "frame.contamination" if hinted else "frame.malformed",
                    "line": line_no,
                    "message": (
                        f"非 JSON-RPC 日志混入协议输出流（第 {line_no} 行）: {line[:120]}"
                        if hinted
                        else f"无法解析第 {line_no} 行 JSON: {exc}"
                    ),
                })
                continue
            stats["parsed_frames"] += 1
            _inspect_payload(
                payload,
                line_no=line_no,
                tool_names=tool_names,
                list_cursors=list_cursors,
                cursor_requests=cursor_requests,
                list_result_lines=list_result_lines,
                findings=findings,
                stats=stats,
            )

        for name, lines in tool_names.items():
            if len(lines) > 1:
                findings.append({
                    "severity": "error",
                    "check": "tools.duplicate",
                    "line": lines[0],
                    "message": f"工具名 {name!r} 重复出现于行 {lines}",
                })
        pagination_findings: list[dict[str, Any]] = []
        for cursor, line_no in list_cursors:
            if cursor in cursor_requests:
                continue
            if any(result_line > line_no for result_line in list_result_lines):
                continue
            pagination_findings.append({
                "severity": "error",
                "check": "pagination.next_cursor",
                "line": line_no,
                "message": (
                    f"tools/list 第 {line_no} 行返回了 nextCursor {cursor!r}，但捕获中未见携带该 cursor 的后续请求或后续页结果，"
                    "后续页工具可能未被发现"
                ),
            })
        findings.extend(pagination_findings)
        if expected:
            missing = sorted(expected - set(tool_names))
            if missing:
                findings.append({
                    "severity": "error",
                    "check": "pagination.missing_tools",
                    "line": 0,
                    "message": f"期望工具未出现在捕获的 tools/list 结果中: {missing}",
                })

        errors = [f for f in findings if f["severity"] == "error"]
        # An unresolved cursor is only a failure when no request uses it and no
        # later tools/list result already provided the next page.
        unresolved_cursors = sorted({
            cursor
            for cursor, line_no in list_cursors
            if cursor not in cursor_requests
            and not any(result_line > line_no for result_line in list_result_lines)
        })
        return {
            "success": not errors,
            "encoding": encoding,
            "decoded_as": decoded_as,
            "stats": stats,
            "discovered_tools": sorted(tool_names),
            "next_cursors": [c for c, _ in list_cursors],
            "unresolved_cursors": unresolved_cursors,
            "error_count": len(errors),
            "errors": errors,
            "warnings": [f for f in findings if f["severity"] == "warning"],
        }

    async def stream(self, inputs: Any, **kwargs: Any):
        yield await self.invoke(inputs, **kwargs)
