# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""Offline unified-diff security gate tool.

Parses standard unified diffs using Python stdlib only, distinguishing added
lines (``+``) from removed lines (``-``) to catch newly introduced CWE risks,
hardcoded secrets, path traversal, sensitive surface changes, and scope creep.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from openjiuwen.core.foundation.tool import Tool, ToolCard

_MAX_DIFF_BYTES = 5 * 1024 * 1024  # 5 MiB read guard
_DEFAULT_MAX_FILES = 10
_DEFAULT_MAX_ADDED_LINES = 300

_HUNK_RE = re.compile(r"^@@\s+-(\d+)(?:,(\d+))?\s+\+(\d+)(?:,(\d+))?\s+@@")
_DIFF_GIT_RE = re.compile(r"^diff --git a/(.+?)\s+b/(.+)$")
_TEST_FILE_RE = re.compile(
    r"(^|/)(tests?|__tests__|spec)/|(^|/)test_[^/]+\.py$|_test\.(py|go)$|\.(test|spec)\.[jt]sx?$|Test\.java$",
    re.IGNORECASE,
)

# (rule_id, cwe, base_severity, message, recommendation, compiled_regex)
_RISK_RULES: tuple[tuple[str, str, str, str, str, re.Pattern[str]], ...] = (
    (
        "SHELL_TRUE_EXEC",
        "CWE-78",
        "BLOCK",
        "新增子进程 shell=True 或 shell 命令执行调用，存在命令注入风险",
        "改用参数列表形式调用 subprocess.run([...], shell=False) 或 create_subprocess_exec",
        re.compile(
            r"\b(?:subprocess\.\w+\([^\n]*?shell\s*=\s*True|os\.system\s*\(|os\.popen\s*\(|create_subprocess_shell\s*\()"
        ),
    ),
    (
        "DYNAMIC_CODE_EXEC",
        "CWE-94",
        "BLOCK",
        "新增 eval/exec 动态代码执行调用",
        "移除 eval/exec，改用 ast.literal_eval 或显式白名单分发",
        re.compile(r"(?<![.\w])(?:eval|exec)\s*\("),
    ),
    (
        "UNSAFE_DESERIALIZATION",
        "CWE-502",
        "BLOCK",
        "新增不安全反序列化调用（pickle / marshal / 未指定 SafeLoader 的 yaml.load）",
        "改用 json 或 yaml.safe_load / 指定 Loader=yaml.SafeLoader",
        re.compile(
            r"\b(?:pickle\.loads?\s*\(|marshal\.loads?\s*\(|yaml\.load\s*\((?![^)]*Loader\s*=\s*(?:yaml\.)?(?:Safe|Base)Loader))"
        ),
    ),
    (
        "TLS_VERIFY_DISABLED",
        "CWE-295",
        "BLOCK",
        "新增禁用 TLS 证书校验的配置（verify=False / CERT_NONE / unverified context）",
        "保持默认 TLS 校验或显式传入可信 CA 证书束",
        re.compile(
            r"\bverify\s*=\s*False\b|ssl\._create_unverified_context\b|ssl\.CERT_NONE\b"
        ),
    ),
    (
        "SQL_STRING_INTERPOLATION",
        "CWE-89",
        "WARN",
        "疑似在 SQL 执行语句中通过字符串拼接或插值构造查询",
        "改用参数化查询占位符（如 ? / %s / :param）绑定变量",
        re.compile(
            r"\.execute\s*\(\s*(?:f['\"]|['\"][^'\"]*(?:SELECT|INSERT|UPDATE|DELETE)\b[^'\"]*['\"]\s*(?:\+|%|\.format\s*\())",
            re.IGNORECASE,
        ),
    ),
    (
        "OVERPERMISSIVE_MODE",
        "CWE-732",
        "WARN",
        "新增过宽文件权限（0o777/0o666）或通配符 CORS 响应头",
        "收紧文件权限至最小必要范围（如 0o600/0o750）并限制可信 Origin",
        re.compile(
            r"\b0o?(?:777|666)\b|Access-Control-Allow-Origin['\"]?\s*[:=]\s*['\"]?\*"
        ),
    ),
    (
        "BARE_EXCEPT_PASS",
        "CWE-703",
        "WARN",
        "新增裸 except 或静默吞异常语句，可能掩盖安全校验失败",
        "捕获具体异常类型并记录日志或 fail-closed 返回错误",
        re.compile(r"^\s*except\s*:\s*(?:pass\b)?$"),
    ),
)

_SECRET_RULES: tuple[tuple[str, str, re.Pattern[str]], ...] = (
    (
        "PRIVATE_KEY_HEADER",
        "检测到 PEM 私钥头部",
        re.compile(r"-----BEGIN (?:RSA |EC |DSA |OPENSSH )?PRIVATE KEY-----"),
    ),
    (
        "GITHUB_TOKEN",
        "检测到疑似 GitHub 访问令牌",
        re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b|\bgithub_pat_[A-Za-z0-9_]{20,}\b"),
    ),
    (
        "AWS_ACCESS_KEY",
        "检测到疑似 AWS Access Key ID",
        re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    ),
    (
        "WEBHOOK_KEY_URL",
        "检测到疑似企微/飞书/钉钉/Slack Webhook 密钥链接",
        re.compile(
            r"https://(?:qyapi\.weixin\.qq\.com/cgi-bin/webhook/send\?key=|open\.feishu\.cn/open-apis/bot/v2/hook/|oapi\.dingtalk\.com/robot/send\?access_token=|hooks\.slack\.com/services/)[A-Za-z0-9_\-/]{12,}"
        ),
    ),
    (
        "HARDCODED_CREDENTIAL",
        "检测到疑似硬编码密钥或口令赋值",
        re.compile(
            r"""(?i)\b(?:api_key|apikey|secret_key|access_token|auth_token|private_key|db_password|password)\b\s*[:=]\s*['"]([^'"\s]{12,})['"]"""
        ),
    ),
)

_PLACEHOLDER_HINTS = (
    "example",
    "sample",
    "dummy",
    "placeholder",
    "changeme",
    "your_",
    "your-",
    "replace_me",
    "xxxx",
    "****",
    "test_token",
    "fake_",
    "mock_",
    "<",
)

_SENSITIVE_SURFACE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("CI/CD 工作流配置", re.compile(r"(^|/)\.github/workflows/|(^|/)\.gitlab-ci\.yml$")),
    (
        "认证/权限/安全核心模块",
        re.compile(r"(^|/)(?:auth|oauth|rbac|acl|security|permission|session|token)[^/]*\.", re.IGNORECASE),
    ),
    (
        "容器与部署配置",
        re.compile(r"(^|/)Dockerfile(\.[^/]+)?$|(^|/)docker-compose[^/]*\.ya?ml$", re.IGNORECASE),
    ),
    (
        "依赖与锁文件",
        re.compile(
            r"(^|/)(?:pyproject\.toml|requirements[^/]*\.txt|package\.json|package-lock\.json|pnpm-lock\.yaml|poetry\.lock|go\.sum)$"
        ),
    ),
)


def _mask_secret(value: str) -> str:
    cleaned = value.strip()
    if len(cleaned) <= 8:
        return "***"
    return f"{cleaned[:4]}...{cleaned[-2:]}"


def _is_placeholder_secret(value: str) -> bool:
    low = value.strip().lower()
    return any(hint in low for hint in _PLACEHOLDER_HINTS) or len(set(low)) <= 3


def _is_comment_line(line: str) -> bool:
    stripped = line.lstrip()
    return stripped.startswith(("#", "//", "/*", "*", "<!--"))


def _is_test_file(path: str) -> bool:
    return bool(_TEST_FILE_RE.search(path.replace("\\", "/")))


def _normalize_diff_path(raw: str) -> str:
    cleaned = raw.strip().strip('"').strip("'")
    if cleaned.startswith(("a/", "b/")):
        cleaned = cleaned[2:]
    return cleaned


def _parse_unified_diff(diff_text: str) -> list[dict[str, Any]]:
    """Parse unified diff text into per-file records with added/removed lines."""
    files: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    old_line = 0
    new_line = 0
    in_hunk = False
    rem_old = 0
    rem_new = 0

    for raw_line in diff_text.splitlines():
        git_match = _DIFF_GIT_RE.match(raw_line)
        if git_match:
            current = {
                "old_path": git_match.group(1),
                "new_path": git_match.group(2),
                "added": [],
                "removed": [],
            }
            files.append(current)
            in_hunk = False
            rem_old = 0
            rem_new = 0
            continue

        if not in_hunk and raw_line.startswith("--- "):
            path = _normalize_diff_path(raw_line[4:].split("\t", 1)[0])
            if current is None:
                current = {"old_path": path, "new_path": path, "added": [], "removed": []}
                files.append(current)
            else:
                current["old_path"] = path
            continue

        if not in_hunk and raw_line.startswith("+++ "):
            path = _normalize_diff_path(raw_line[4:].split("\t", 1)[0])
            if current is None:
                current = {"old_path": path, "new_path": path, "added": [], "removed": []}
                files.append(current)
            else:
                current["new_path"] = path
            continue

        hunk_match = _HUNK_RE.match(raw_line)
        if hunk_match and current is not None:
            old_line = int(hunk_match.group(1))
            rem_old = int(hunk_match.group(2)) if hunk_match.group(2) is not None else 1
            new_line = int(hunk_match.group(3))
            rem_new = int(hunk_match.group(4)) if hunk_match.group(4) is not None else 1
            in_hunk = True
            continue

        if current is None or not in_hunk:
            continue

        if raw_line.startswith("+"):
            current["added"].append((new_line, raw_line[1:]))
            new_line += 1
            rem_new = max(0, rem_new - 1)
        elif raw_line.startswith("-"):
            current["removed"].append((old_line, raw_line[1:]))
            old_line += 1
            rem_old = max(0, rem_old - 1)
        elif raw_line.startswith(" "):
            old_line += 1
            new_line += 1
            rem_old = max(0, rem_old - 1)
            rem_new = max(0, rem_new - 1)
        elif raw_line.startswith("\\"):
            continue
        else:
            in_hunk = False
            continue

        if rem_old == 0 and rem_new == 0:
            in_hunk = False

    return files


class AuditPatchDiffTool(Tool):
    """离线解析 unified diff 并执行补丁安全门禁审计。"""

    def __init__(self) -> None:
        super().__init__(
            ToolCard(
                id="audit_patch_diff",
                name="audit_patch_diff",
                description=(
                    "补丁安全门禁审计工具：解析 unified diff（支持 diff_text 或只读 diff_file），"
                    "区分新增行与删除行检测新引入的 CWE 漏洞模式、硬编码密钥、路径穿越、"
                    "敏感面改动与范围膨胀，返回 PASS/WARN/BLOCK 结构化证据单。"
                ),
                input_params={
                    "type": "object",
                    "properties": {
                        "diff_text": {
                            "type": "string",
                            "description": "标准 unified diff 文本（如 git diff 输出）",
                        },
                        "diff_file": {
                            "type": "string",
                            "description": "本地 .diff / .patch 文件路径（只读，最大 5MB）",
                        },
                        "max_files": {
                            "type": "integer",
                            "description": "最小改动文件数预警阈值，默认 10",
                        },
                        "max_added_lines": {
                            "type": "integer",
                            "description": "最小改动新增行数预警阈值，默认 300",
                        },
                    },
                },
            )
        )

    async def invoke(self, inputs: Any, **kwargs: Any) -> dict[str, Any]:
        params = self._normalize_inputs(inputs)
        diff_text, err = self._load_diff_text(params)
        if err is not None:
            return {"success": False, "error": err}

        max_files = self._positive_int(params.get("max_files"), _DEFAULT_MAX_FILES)
        max_added = self._positive_int(params.get("max_added_lines"), _DEFAULT_MAX_ADDED_LINES)

        parsed_files = _parse_unified_diff(diff_text)
        if not parsed_files:
            return {
                "success": False,
                "error": "未能解析到任何 unified diff 文件块，请确认传入的是标准 git diff / unified diff 格式",
            }

        findings: list[dict[str, Any]] = []
        improvements: list[dict[str, Any]] = []
        sensitive_files: list[dict[str, str]] = []
        total_added = 0
        total_removed = 0

        for entry in parsed_files:
            file_path = entry["new_path"] if entry["new_path"] != "/dev/null" else entry["old_path"]
            is_test = _is_test_file(file_path)
            added = entry["added"]
            removed = entry["removed"]
            total_added += len(added)
            total_removed += len(removed)

            # 1. Path traversal / absolute path check
            norm_path = file_path.replace("\\", "/")
            if norm_path.startswith("/") or ".." in norm_path.split("/"):
                findings.append(
                    {
                        "severity": "BLOCK",
                        "rule_id": "PATCH_PATH_TRAVERSAL",
                        "cwe": "CWE-22",
                        "file": file_path,
                        "line": 0,
                        "message": "补丁目标路径包含绝对路径或父目录穿越片段（..）",
                        "recommendation": "确保补丁路径均为仓库内合法相对路径",
                    }
                )

            # 2. Sensitive surface check
            for surface_label, surface_re in _SENSITIVE_SURFACE_PATTERNS:
                if surface_re.search(norm_path):
                    sensitive_files.append({"file": file_path, "category": surface_label})
                    findings.append(
                        {
                            "severity": "WARN",
                            "rule_id": "SENSITIVE_SURFACE_TOUCHED",
                            "cwe": "CWE-284",
                            "file": file_path,
                            "line": 0,
                            "message": f"补丁触及敏感攻击面（{surface_label}）",
                            "recommendation": "确认该敏感文件改动为本次修复所必需，并安排人工复核",
                        }
                    )
                    break

            # 3. Track removed dangerous patterns (positive security improvements)
            removed_rule_hits: set[str] = set()
            for lineno, content in removed:
                if _is_comment_line(content):
                    continue
                for rule_id, cwe, _sev, _msg, _rec, pattern in _RISK_RULES:
                    if pattern.search(content):
                        removed_rule_hits.add(rule_id)
                        improvements.append(
                            {
                                "rule_id": rule_id,
                                "cwe": cwe,
                                "file": file_path,
                                "removed_line": lineno,
                                "summary": f"移除了旧的 {rule_id}（{cwe}）风险调用",
                            }
                        )

            # 4. Scan added lines for newly introduced CWE patterns and secrets
            for lineno, content in added:
                if not _is_comment_line(content):
                    for rule_id, cwe, base_sev, msg, rec, pattern in _RISK_RULES:
                        if pattern.search(content):
                            severity = "WARN" if (is_test and base_sev == "BLOCK") else base_sev
                            note = "（位于测试文件，降级为 WARN，请确认仅用于安全回归用例）" if (
                                is_test and base_sev == "BLOCK"
                            ) else ""
                            findings.append(
                                {
                                    "severity": severity,
                                    "rule_id": rule_id,
                                    "cwe": cwe,
                                    "file": file_path,
                                    "line": lineno,
                                    "message": f"{msg}{note}",
                                    "recommendation": rec,
                                    "snippet": content.strip()[:120],
                                }
                            )

                for rule_id, msg, secret_re in _SECRET_RULES:
                    match = secret_re.search(content)
                    if not match:
                        continue
                    captured = match.group(1) if match.lastindex else match.group(0)
                    if _is_placeholder_secret(captured):
                        continue
                    findings.append(
                        {
                            "severity": "BLOCK",
                            "rule_id": rule_id,
                            "cwe": "CWE-798",
                            "file": file_path,
                            "line": lineno,
                            "message": f"{msg}（已脱敏：{_mask_secret(captured)}）",
                            "recommendation": "移除明文凭证，改用环境变量或受管密钥存储",
                        }
                    )

        # 5. Scope creep checks
        if len(parsed_files) > max_files:
            findings.append(
                {
                    "severity": "WARN",
                    "rule_id": "SCOPE_CREEP_FILES",
                    "cwe": "N/A",
                    "file": "<patch>",
                    "line": 0,
                    "message": f"补丁涉及 {len(parsed_files)} 个文件，超出最小改动阈值（{max_files}）",
                    "recommendation": "确认是否混入无关重构，建议拆分为独立提交",
                }
            )
        if total_added > max_added:
            findings.append(
                {
                    "severity": "WARN",
                    "rule_id": "SCOPE_CREEP_LINES",
                    "cwe": "N/A",
                    "file": "<patch>",
                    "line": 0,
                    "message": f"补丁新增 {total_added} 行，超出最小改动阈值（{max_added}）",
                    "recommendation": "复核补丁是否足够精简，避免引入未覆盖的副作用",
                }
            )

        block_count = sum(1 for item in findings if item["severity"] == "BLOCK")
        warn_count = sum(1 for item in findings if item["severity"] == "WARN")
        if block_count > 0:
            verdict = "BLOCK"
            next_action = f"存在 {block_count} 个阻断项，请先修复后重新运行 audit_patch_diff 复验，切勿直接交付。"
        elif warn_count > 0:
            verdict = "WARN"
            next_action = f"无阻断项，但存在 {warn_count} 个预警项，请在放行单中逐项确认后提交。"
        else:
            verdict = "PASS"
            next_action = "补丁通过离线安全门禁，可继续执行测试核验或提交 PR。"

        return {
            "success": True,
            "verdict": verdict,
            "summary": {
                "files_changed": len(parsed_files),
                "added_lines": total_added,
                "removed_lines": total_removed,
                "block_count": block_count,
                "warn_count": warn_count,
                "security_improvement_count": len(improvements),
            },
            "findings": findings,
            "security_improvements": improvements,
            "sensitive_files_touched": sensitive_files,
            "next_action": next_action,
        }

    async def stream(self, inputs: Any, **kwargs: Any):
        yield await self.invoke(inputs, **kwargs)

    @staticmethod
    def _normalize_inputs(inputs: Any) -> dict[str, Any]:
        if isinstance(inputs, dict):
            return inputs
        result: dict[str, Any] = {}
        for key in ("diff_text", "diff_file", "max_files", "max_added_lines"):
            val = getattr(inputs, key, None)
            if val is not None:
                result[key] = val
        return result

    @staticmethod
    def _load_diff_text(params: dict[str, Any]) -> tuple[str, str | None]:
        raw_text = params.get("diff_text")
        if isinstance(raw_text, str) and raw_text.strip():
            return raw_text, None

        diff_file = params.get("diff_file")
        if isinstance(diff_file, str) and diff_file.strip():
            path = Path(diff_file).expanduser()
            if not path.is_file():
                return "", f"diff_file 不存在或不是常规文件: {diff_file}"
            try:
                size = path.stat().st_size
                if size > _MAX_DIFF_BYTES:
                    return "", f"diff_file 体积超出上限（{_MAX_DIFF_BYTES} 字节）: {size}"
                content = path.read_text(encoding="utf-8", errors="replace")
            except OSError as exc:
                return "", f"读取 diff_file 失败: {exc}"
            if not content.strip():
                return "", f"diff_file 为空: {diff_file}"
            return content, None

        return "", "缺少必填输入：请提供 diff_text 或 diff_file 之一"

    @staticmethod
    def _positive_int(raw: Any, default: int) -> int:
        if isinstance(raw, bool):
            return default
        if isinstance(raw, int) and raw > 0:
            return raw
        return default
