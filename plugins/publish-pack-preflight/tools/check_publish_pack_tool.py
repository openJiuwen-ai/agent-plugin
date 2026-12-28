# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""Preflight a plugin distribution ZIP from a caller-supplied file manifest.

Pure stdlib; no filesystem reads/writes, no network access, no subprocess, no
secrets. All file contents come from caller-supplied inputs.
"""

from __future__ import annotations

import base64
import io
import re
import zipfile
from typing import Any

from openjiuwen.core.foundation.tool import Tool, ToolCard

MAX_FILES = 10000
MAX_FILE_BYTES = 64_000_000
MAX_TOTAL_BYTES = 128_000_000
MAX_ZIP_BYTES = 50 * 1024 * 1024
MAX_PATH_DEPTH = 32
MAX_COMPRESSION_RATIO = 50.0
EXCLUDED_DIRS = {".git", ".archive", "__pycache__", ".pytest_cache", "node_modules", "out", ".venv", "tests", ".idea"}
EXCLUDED_FILES = {"id_rsa", "id_ed25519", "credentials.json", "token.json", "tokens.json", ".ds_store"}
EXCLUDED_SUFFIXES = (".key", ".p12", ".pfx", ".pyc")
ENV_TEMPLATES = {".env.example", ".env.template"}
SECRET_RE = re.compile(
    r"(?i)(?:-----BEGIN (?:RSA |EC |DSA |OPENSSH )?PRIVATE KEY-----|\bAKIA[0-9A-Z]{16}\b"
    r"|\bgh[pousr]_[A-Za-z0-9]{30,}\b|\bgitcode_pat_[A-Za-z0-9]{20,}\b"
    r"|\b(?:api[_-]?key|secret|access[_-]?token|password|passwd)\b['\"]?\s*[:=]\s*['\"][A-Za-z0-9_\-]{16,}['\"])"
)


def _decode_content(raw: Any) -> tuple[bytes | None, str | None]:
    if isinstance(raw, str):
        try:
            return raw.encode("utf-8"), None
        except UnicodeEncodeError as exc:
            return None, f"文本含无法编码为 UTF-8 的字符（如孤立代理项）: {exc}"
    if isinstance(raw, dict):
        if "base64" in raw and isinstance(raw["base64"], str):
            compact = re.sub(r"\s+", "", raw["base64"])
            if len(compact) > MAX_FILE_BYTES * 4 // 3 + 4:
                return None, f"单文件超过 {MAX_FILE_BYTES} 字节上限"
            try:
                return base64.b64decode(compact, validate=True), None
            except ValueError as exc:
                return None, f"base64 解码失败: {exc}"
        if "hex" in raw and isinstance(raw["hex"], str):
            compact = re.sub(r"\s+", "", raw["hex"])
            if len(compact) > MAX_FILE_BYTES * 2:
                return None, f"单文件超过 {MAX_FILE_BYTES} 字节上限"
            try:
                return bytes.fromhex(compact), None
            except ValueError as exc:
                return None, f"hex 解码失败: {exc}"
    return None, "文件内容必须是字符串或含 base64/hex 键的对象"


def _is_path_safe(path: str) -> str | None:
    if not path or path.startswith(("/", "\\")) or re.match(r"^[A-Za-z]:", path):
        return "路径必须是相对路径，禁止绝对路径与盘符"
    normalized = path.replace("\\", "/")
    parts = normalized.split("/")
    if ".." in parts or "." in parts:
        return "路径包含 .. 或 . 段"
    if len(parts) > MAX_PATH_DEPTH:
        return f"路径深度超过 {MAX_PATH_DEPTH}"
    if "\x00" in path or any(ord(ch) < 32 for ch in path):
        return "路径包含控制字符"
    try:
        path.encode("utf-8")
    except UnicodeEncodeError:
        return "路径包含无法编码为 UTF-8 的字符"
    if any(part.lower() in EXCLUDED_DIRS for part in parts[:-1]):
        return "路径包含打包黑名单目录"
    name = parts[-1].lower()
    if name in EXCLUDED_FILES or (name.startswith(".env") and name not in ENV_TEMPLATES) or name.endswith(EXCLUDED_SUFFIXES):
        return "命中密钥类或生成产物黑名单文件"
    return None


class CheckPublishPackTool(Tool):
    """对调用方提供的文件清单做发布包体积与合规性预演。"""

    def __init__(self) -> None:
        super().__init__(
            ToolCard(
                id="check_publish_pack",
                name="check_publish_pack",
                description=(
                    "发布包打包预检工具：传入 files（{相对路径: 文本内容 或 {'base64'/'hex': ...}}），"
                    "预演 ZIP 体积（上限 50MB）、单文件压缩比（>50:1 常被市场拒收）、"
                    "路径穿越、黑名单目录/生成产物与密钥类文件，并返回 projected_zip_bytes 与 findings。"
                    "只读入参、不写文件、不联网、不读取宿主文件系统。"
                ),
                input_params={
                    "type": "object",
                    "properties": {
                        "files": {
                            "type": "object",
                            "description": "待打包文件清单：键为相对路径，值为文本内容或 base64/hex 编码对象",
                        },
                        "max_zip_bytes": {
                            "type": "integer",
                            "description": "ZIP 体积上限（默认 52428800，即 50MB）",
                        },
                        "max_compression_ratio": {
                            "type": "integer",
                            "description": "单文件压缩比上限（默认 50）",
                        },
                    },
                    "required": ["files"],
                },
            )
        )

    async def invoke(self, inputs: Any, **kwargs: Any) -> dict[str, Any]:
        files = inputs.get("files") if isinstance(inputs, dict) else getattr(inputs, "files", None)
        if not isinstance(files, dict) or not files:
            return {"success": False, "error": "缺少必填参数 files（非空对象）"}
        if len(files) > MAX_FILES:
            return {"success": False, "error": f"文件数超过 {MAX_FILES} 上限", "errors": [{"severity": "error", "check": "file_limit", "message": f"文件数超过 {MAX_FILES} 上限"}], "warnings": []}
        max_zip_bytes = inputs.get("max_zip_bytes") if isinstance(inputs, dict) else getattr(inputs, "max_zip_bytes", None)
        if max_zip_bytes is not None:
            if isinstance(max_zip_bytes, bool) or not isinstance(max_zip_bytes, int) or not 1 <= max_zip_bytes <= MAX_ZIP_BYTES:
                return {"success": False, "error": f"max_zip_bytes 必须是 1..{MAX_ZIP_BYTES} 的整数"}
        else:
            max_zip_bytes = MAX_ZIP_BYTES
        max_ratio = inputs.get("max_compression_ratio") if isinstance(inputs, dict) else getattr(inputs, "max_compression_ratio", None)
        if max_ratio is not None:
            if isinstance(max_ratio, bool) or not isinstance(max_ratio, (int, float)) or not 1 <= max_ratio <= 1000:
                return {"success": False, "error": "max_compression_ratio 必须是 1..1000 的数值"}
        else:
            max_ratio = MAX_COMPRESSION_RATIO

        findings: list[dict[str, Any]] = []
        entries: list[tuple[str, bytes]] = []
        total_bytes = 0
        seen: set[str] = set()
        for path, raw in files.items():
            if not isinstance(path, str):
                findings.append({"severity": "error", "check": "path", "file": str(path), "message": "路径键必须是字符串"})
                continue
            path_err = _is_path_safe(path)
            if path_err:
                findings.append({"severity": "error", "check": "path.excluded", "file": path, "message": path_err})
                continue
            normalized = re.sub(r"/+", "/", path.replace("\\", "/")).lower()
            if normalized in seen:
                findings.append({"severity": "error", "check": "path.duplicate", "file": path, "message": "文件路径重复（大小写/分隔符归一后）"})
                continue
            seen.add(normalized)
            content, decode_err = _decode_content(raw)
            if decode_err is not None or content is None:
                findings.append({"severity": "error", "check": "content", "file": path, "message": decode_err or "内容解码失败"})
                continue
            if len(content) > MAX_FILE_BYTES:
                findings.append({"severity": "error", "check": "size", "file": path, "message": f"单文件超过 {MAX_FILE_BYTES} 字节上限"})
                continue
            total_bytes += len(content)
            if total_bytes > MAX_TOTAL_BYTES:
                findings.append({
                    "severity": "error",
                    "check": "size.total",
                    "message": f"总字节数超过 {MAX_TOTAL_BYTES} 上限",
                })
                return {
                    "success": False,
                    "error": f"总字节数超过 {MAX_TOTAL_BYTES} 上限",
                    "file_count": len(entries),
                    "total_bytes": total_bytes,
                    "error_count": len(findings),
                    "errors": findings,
                    "warnings": [],
                }
            entries.append((normalized, content))
            if SECRET_RE.search(content.decode("utf-8", errors="ignore")):
                findings.append({
                    "severity": "error",
                    "check": "secret_content",
                    "file": path,
                    "message": "文件内容含私钥或云厂商凭据形态字面量，禁止打包",
                })

        buf = io.BytesIO()
        plugin_id = inputs.get("plugin_id") if isinstance(inputs, dict) else getattr(inputs, "plugin_id", None)
        if not isinstance(plugin_id, str) or not plugin_id:
            plugin_id = next((p.split("/")[0] for p, _ in entries if "/" in p), "plugin")
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
            for path, content in entries:
                arcname = path if path.startswith(plugin_id + "/") else f"{plugin_id}/{path}"
                info = zipfile.ZipInfo(arcname, date_time=(2020, 1, 1, 0, 0, 0))
                info.compress_type = zipfile.ZIP_DEFLATED
                info.external_attr = 0o644 << 16
                zf.writestr(info, content)
        projected_zip_bytes = buf.tell()
        # 直接按最终 ZIP 条目的 size/compress_size 计算压缩比（与官方 build.py 一致，无 1024B 下限）
        with zipfile.ZipFile(io.BytesIO(buf.getvalue()), "r") as zf:
            for info in zf.infolist():
                if info.compress_size <= 0:
                    findings.append({
                        "severity": "error",
                        "check": "compression_ratio",
                        "file": info.filename,
                        "message": "ZIP 条目压缩后大小为 0，无法计算压缩比",
                    })
                    continue
                ratio = info.file_size / info.compress_size if info.file_size > 0 else 0.0
                if ratio > max_ratio:
                    findings.append({
                        "severity": "error",
                        "check": "compression_ratio",
                        "file": info.filename,
                        "message": f"单文件压缩比 {ratio:.1f}:1 超过 {max_ratio:.0f}:1，可能被市场校验器拒收",
                        "ratio": round(ratio, 2),
                    })
        if projected_zip_bytes > max_zip_bytes:
            findings.append({
                "severity": "error",
                "check": "zip_budget",
                "message": f"预计 ZIP 体积 {projected_zip_bytes} B 超过上限 {max_zip_bytes} B",
            })

        errors = [f for f in findings if f["severity"] == "error"]
        return {
            "success": not errors,
            "file_count": len(entries),
            "total_bytes": total_bytes,
            "projected_zip_bytes": projected_zip_bytes,
            "max_zip_bytes": max_zip_bytes,
            "error_count": len(errors),
            "errors": errors,
            "warnings": [f for f in findings if f["severity"] == "warning"],
        }

    async def stream(self, inputs: Any, **kwargs: Any):
        yield await self.invoke(inputs, **kwargs)
