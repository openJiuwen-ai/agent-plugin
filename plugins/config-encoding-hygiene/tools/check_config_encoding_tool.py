# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""Preflight encoding and placeholder hygiene for Agent/MCP config files.

Pure stdlib; no file reads/writes, no network access, no subprocess spawning,
no secrets. All file contents come from caller-supplied inputs.
"""

from __future__ import annotations

import base64
import json
import re
from typing import Any

from openjiuwen.core.foundation.tool import Tool, ToolCard

MAX_FILES = 200
MAX_FILE_BYTES = 512_000
MAX_TOTAL_BYTES = 2_000_000
MAX_FINDINGS = 2000
UTF8_BOM = b"\xef\xbb\xbf"
UNRESOLVED_PLACEHOLDER_RE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?::-[^}]*)?\}|\{\{([A-Za-z_][A-Za-z0-9_]*)\}\}")
DUMMY_PLACEHOLDER_RE = re.compile(r"(?i)\b(?:your[-_][a-z0-9_-]+|replace[-_]me|changeme|todo[-_]fill)\b")
CREDENTIAL_LITERAL_RE = re.compile(
    r"(?i)\b[A-Za-z0-9_-]*(?:api[_-]?key|secret|access[_-]?token|password|passwd)[A-Za-z0-9_-]*"
    r"['\"]?\s*[:=]\s*['\"]?[A-Za-z0-9_\-./+]{16,}={0,2}['\"]?(?=[\s,}\]]|$)"
)
SECRET_RE = re.compile(
    r"-----BEGIN (?:RSA |EC |DSA |OPENSSH )?PRIVATE KEY-----|\bAKIA[0-9A-Z]{16}\b"
    r"|\bgh[pousr]_[A-Za-z0-9]{30,}\b|\bgitcode_pat_[A-Za-z0-9]{20,}\b"
    r"|\bsk-[A-Za-z0-9]{20,}\b|\bxox[baprs]-[A-Za-z0-9-]{16,}\b"
)


def _decode_file(raw: str, encoding: str) -> dict[str, Any]:
    """Decode a single caller-supplied file value.

    Accepts plain text, ``{"base64": "..."}`` or ``{"hex": "..."}``.
    """
    if isinstance(raw, dict):
        if "base64" in raw and isinstance(raw["base64"], str):
            compact = re.sub(r"\s+", "", raw["base64"])
            if len(compact) > MAX_FILE_BYTES * 4 // 3 + 4:
                return {"ok": False, "error": f"单文件超过 {MAX_FILE_BYTES} 字节上限"}
            try:
                data = base64.b64decode(compact, validate=True)
            except ValueError as exc:
                return {"ok": False, "error": f"base64 解码失败: {exc}"}
        elif "hex" in raw and isinstance(raw["hex"], str):
            compact = re.sub(r"\s+", "", raw["hex"])
            if len(compact) > MAX_FILE_BYTES * 2:
                return {"ok": False, "error": f"单文件超过 {MAX_FILE_BYTES} 字节上限"}
            try:
                data = bytes.fromhex(compact)
            except ValueError as exc:
                return {"ok": False, "error": f"hex 解码失败: {exc}"}
        else:
            return {"ok": False, "error": "文件映射值必须是字符串或含 base64/hex 键的对象"}
    elif isinstance(raw, str):
        if len(raw) > MAX_FILE_BYTES:
            return {"ok": False, "error": f"单文件超过 {MAX_FILE_BYTES} 字节上限"}
        try:
            data = raw.encode("utf-8")
        except UnicodeEncodeError as exc:
            return {"ok": False, "error": f"文本含无法编码为 UTF-8 的字符（如孤立代理项）: {exc}"}
    else:
        return {"ok": False, "error": "文件映射值必须是字符串或含 base64/hex 键的对象"}

    if len(data) > MAX_FILE_BYTES:
        return {"ok": False, "error": f"单文件超过 {MAX_FILE_BYTES} 字节上限"}
    has_bom = data.startswith(UTF8_BOM)
    try:
        text = data.decode("utf-8-sig" if encoding == "utf-8" else encoding)
    except UnicodeDecodeError as exc:
        hint = ""
        try:
            data.decode("gbk")
            hint = "（按 GBK/CP936 可解码，疑似 Windows 本地编码写入）"
        except UnicodeDecodeError:
            pass
        return {"ok": False, "error": f"按 {encoding} 解码失败: {exc}{hint}", "bom": has_bom}
    return {"ok": True, "text": text, "bom": has_bom, "size": len(data)}


def _line_ending_stats(text: str) -> dict[str, int]:
    crlf = text.count("\r\n")
    lf = text.count("\n") - crlf
    cr = text.count("\r") - crlf
    return {"crlf": crlf, "lf": lf, "cr": cr}


class CheckConfigEncodingTool(Tool):
    """对调用方提供的配置文件映射做编码与占位符预检。"""

    def __init__(self) -> None:
        super().__init__(
            ToolCard(
                id="check_config_encoding",
                name="check_config_encoding",
                description=(
                    "配置文件编码与占位符预检工具：传入 files（{相对路径: 文本内容 或 {'base64'/'hex': ...}}）、"
                    "可选 allowed_env_vars（允许保留的 ${VAR} 变量名白名单）与 encoding（默认 utf-8），"
                    "检测 UTF-8 BOM、非法 UTF-8、混合换行、未替换占位符、示例值与凭据形态字面量。"
                    "只读入参、不写文件、不联网、不读取宿主环境变量。"
                ),
                input_params={
                    "type": "object",
                    "properties": {
                        "files": {
                            "type": "object",
                            "description": "配置文件映射：键为相对路径，值为文本内容或 base64/hex 编码对象",
                        },
                        "allowed_env_vars": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "可选：允许在配置中保留的 ${VAR} 占位符变量名",
                        },
                        "encoding": {
                            "type": "string",
                            "description": "期望文本编码，默认 utf-8",
                        },
                    },
                    "required": ["files"],
                },
            )
        )

    @staticmethod
    def _error_result(check: str, message: str, file: str = "") -> dict[str, Any]:
        finding = {"severity": "error", "check": check, "message": message}
        if file:
            finding["file"] = file
        return {
            "success": False,
            "error": message,
            "checked_files": 0,
            "error_count": 1,
            "warning_count": 0,
            "errors": [finding],
            "warnings": [],
        }

    async def invoke(self, inputs: Any, **kwargs: Any) -> dict[str, Any]:
        files = inputs.get("files") if isinstance(inputs, dict) else getattr(inputs, "files", None)
        if not isinstance(files, dict) or not files:
            return self._error_result("input", "缺少必填参数 files（非空对象）", "missing_files")
        if len(files) > MAX_FILES:
            return self._error_result("size_limit", f"文件数超过 {MAX_FILES} 上限", "files_limit")
        allowed_raw = inputs.get("allowed_env_vars") if isinstance(inputs, dict) else getattr(inputs, "allowed_env_vars", None)
        if allowed_raw is None:
            allowed: set[str] = set()
        elif isinstance(allowed_raw, list) and all(isinstance(x, str) for x in allowed_raw):
            allowed = set(allowed_raw)
        else:
            return self._error_result("input", "allowed_env_vars 必须是字符串数组", "allowed_env_vars")
        encoding = inputs.get("encoding") if isinstance(inputs, dict) else getattr(inputs, "encoding", None)
        encoding = encoding.strip().lower().replace("utf8", "utf-8", 1) if isinstance(encoding, str) and encoding.strip() else "utf-8"
        if encoding not in ("utf-8", "gbk", "latin-1"):
            return self._error_result("input", f"不支持的 encoding: {encoding!r}", "encoding")

        findings: list[dict[str, Any]] = []
        checked = 0
        total_bytes = 0
        for path, raw in files.items():
            if not isinstance(path, str) or not path or path.startswith(("/", "\\")) or re.match(r"^[A-Za-z]:", path) or ".." in path.replace("\\", "/").split("/"):
                findings.append({"severity": "error", "check": "path", "file": str(path), "message": "文件路径必须是相对路径且不得包含 .."})
                continue
            decoded = _decode_file(raw, encoding)
            checked += 1
            if not decoded["ok"]:
                check = "size_limit" if "字节上限" in decoded["error"] else "encoding"
                findings.append({"severity": "error", "check": check, "file": path, "message": decoded["error"]})
                if decoded.get("bom"):
                    findings.append({
                        "severity": "error",
                        "check": "utf8_bom",
                        "file": path,
                        "message": "文件含 UTF-8 BOM，部分加载器会拒绝解析；请另存为无 BOM UTF-8",
                    })
                if len(findings) >= MAX_FINDINGS:
                    break
                continue
            total_bytes += decoded["size"]
            if total_bytes > MAX_TOTAL_BYTES:
                findings.append({
                    "severity": "error",
                    "check": "size_limit",
                    "file": path,
                    "message": f"总字节数超过 {MAX_TOTAL_BYTES} 上限",
                })
                break
            text = decoded["text"]
            if decoded["bom"]:
                findings.append({
                    "severity": "error",
                    "check": "utf8_bom",
                    "file": path,
                    "message": "文件含 UTF-8 BOM，部分加载器（如 openjiuwen manifest / MCP 配置解析）会拒绝解析；请另存为无 BOM UTF-8",
                })
            endings = _line_ending_stats(text)
            present = [k for k, v in endings.items() if v]
            if len(present) > 1:
                findings.append({
                    "severity": "error",
                    "check": "mixed_line_endings",
                    "file": path,
                    "message": f"混合换行符 {endings}，建议统一为 LF",
                })
            for line_no, line in enumerate(text.split("\n"), start=1):
                if len(findings) >= MAX_FINDINGS:
                    break
                for match in UNRESOLVED_PLACEHOLDER_RE.finditer(line):
                    var = match.group(1) or match.group(2)
                    if var not in allowed:
                        findings.append({
                            "severity": "error",
                            "check": "unresolved_placeholder",
                            "file": path,
                            "line": line_no,
                            "message": f"未替换或未列入 allowed_env_vars 的占位符 {match.group(0)}",
                        })
                    if len(findings) >= MAX_FINDINGS:
                        break
                if len(findings) >= MAX_FINDINGS:
                    break
                for match in DUMMY_PLACEHOLDER_RE.finditer(line):
                    findings.append({
                        "severity": "warning",
                        "check": "dummy_placeholder",
                        "file": path,
                        "line": line_no,
                        "message": f"示例值 {match.group(0)!r} 可能流入真实配置",
                    })
                    if len(findings) >= MAX_FINDINGS:
                        break
                if SECRET_RE.search(line):
                    findings.append({
                        "severity": "error",
                        "check": "secret_literal",
                        "file": path,
                        "line": line_no,
                        "message": "检测到私钥或云厂商凭据形态字面量，请移除并改用环境变量/凭据管理",
                    })
                elif CREDENTIAL_LITERAL_RE.search(line):
                    findings.append({
                        "severity": "error",
                        "check": "credential_literal",
                        "file": path,
                        "line": line_no,
                        "message": "检测到凭据形态字面量（api_key/secret/token/password = 长字符串），请改用环境变量",
                    })
                if len(findings) >= MAX_FINDINGS:
                    break
            if path.lower().endswith(".json"):
                try:
                    json.loads(text)
                except (json.JSONDecodeError, RecursionError, ValueError) as exc:
                    findings.append({
                        "severity": "error",
                        "check": "json_syntax",
                        "file": path,
                        "message": f"JSON 解析失败: {exc}",
                    })
                if len(findings) >= MAX_FINDINGS:
                    break
        errors = [f for f in findings if f["severity"] == "error"]
        warnings = [f for f in findings if f["severity"] == "warning"]
        return {
            "success": not errors,
            "checked_files": checked,
            "error_count": len(errors),
            "warning_count": len(warnings),
            "errors": errors,
            "warnings": warnings,
        }

    async def stream(self, inputs: Any, **kwargs: Any):
        yield await self.invoke(inputs, **kwargs)
