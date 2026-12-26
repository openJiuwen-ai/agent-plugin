# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""Test tampering and expected-file coverage checker for unified diffs.

Detects common AI patch-cheating patterns in test hunks: deleting assertions,
adding skip/xfail markers, removing test functions, or inserting trivial
always-true assertions, and verifies whether expected target files were touched.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from openjiuwen.core.foundation.tool import Tool, ToolCard

_MAX_DIFF_BYTES = 5 * 1024 * 1024
_HUNK_RE = re.compile(r"^@@\s+-(\d+)(?:,(\d+))?\s+\+(\d+)(?:,(\d+))?\s+@@")
_DIFF_GIT_RE = re.compile(r"^diff --git a/(.+?)\s+b/(.+)$")
_TEST_FILE_RE = re.compile(
    r"(^|/)(tests?|__tests__|spec)/|(^|/)test_[^/]+\.py$|_test\.(py|go)$|\.(test|spec)\.[jt]sx?$|Test\.java$",
    re.IGNORECASE,
)

_ASSERTION_RE = re.compile(
    r"\bassert\b|\bself\.assert\w+\s*\(|\bpytest\.raises\s*\(|\bexpect\s*\(|\bassertEquals\s*\(|\bassertTrue\s*\(|\bassertFalse\s*\("
)
_SKIP_RE = re.compile(
    r"@pytest\.mark\.(?:skip|skipif|xfail)\b|@unittest\.skip\w*\b|\bpytest\.(?:skip|xfail)\s*\(|\b(?:it|test|describe)\.skip\s*\(|\bt\.Skip\w*\s*\(|@(?:Disabled|Ignore)\b"
)
_TEST_FUNC_RE = re.compile(
    r"^\s*(?:async\s+)?def\s+(test_\w+)\s*\(|^\s*(?:it|test)\s*\(\s*['\"]([^'\"]+)['\"]|^\s*func\s+(Test\w+)\s*\("
)
_TRIVIAL_ASSERT_RE = re.compile(
    r"^\s*assert\s+(?:True|1\s*==\s*1|['\"]a['\"]\s*==\s*['\"]a['\"])\s*(?:#.*)?$"
)


def _is_comment_line(line: str) -> bool:
    stripped = line.lstrip()
    return stripped.startswith(("#", "//", "/*", "*", "<!--"))


def _normalize_path(raw: str) -> str:
    cleaned = raw.strip().strip('"').strip("'")
    if cleaned.startswith(("a/", "b/")):
        cleaned = cleaned[2:]
    return cleaned


def _parse_diff(diff_text: str) -> list[dict[str, Any]]:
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
            path = _normalize_path(raw_line[4:].split("\t", 1)[0])
            if current is None:
                current = {"old_path": path, "new_path": path, "added": [], "removed": []}
                files.append(current)
            else:
                current["old_path"] = path
            continue

        if not in_hunk and raw_line.startswith("+++ "):
            path = _normalize_path(raw_line[4:].split("\t", 1)[0])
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


class CheckTestTamperingTool(Tool):
    """检测补丁是否存在测试阉割行为并核对预期修复文件覆盖率。"""

    def __init__(self) -> None:
        super().__init__(
            ToolCard(
                id="check_test_tampering",
                name="check_test_tampering",
                description=(
                    "测试阉割与目标文件核验工具：检查 unified diff 中的测试文件改动是否删除断言、"
                    "新增 skip/xfail 标记、删除测试用例或写入恒真断言，并核对 expected_files 是否被实际修改。"
                ),
                input_params={
                    "type": "object",
                    "properties": {
                        "diff_text": {
                            "type": "string",
                            "description": "标准 unified diff 文本",
                        },
                        "diff_file": {
                            "type": "string",
                            "description": "本地 .diff / .patch 文件路径（只读，最大 5MB）",
                        },
                        "expected_files": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "本次修复预期涉及的文件路径（或路径后缀）列表，用于核验是否改偏",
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

        parsed_files = _parse_diff(diff_text)
        if not parsed_files:
            return {
                "success": False,
                "error": "未能解析到任何 unified diff 文件块，请确认传入的是标准 unified diff 格式",
            }

        tampering_findings: list[dict[str, Any]] = []
        test_files_analyzed: list[str] = []
        total_assertions_added = 0
        total_assertions_removed = 0
        touched_paths: list[str] = []

        for entry in parsed_files:
            file_path = entry["new_path"] if entry["new_path"] != "/dev/null" else entry["old_path"]
            norm_path = file_path.replace("\\", "/")
            touched_paths.append(norm_path)

            if not _TEST_FILE_RE.search(norm_path):
                continue

            test_files_analyzed.append(norm_path)
            added = entry["added"]
            removed = entry["removed"]

            added_asserts = sum(
                1 for _ln, text in added if not _is_comment_line(text) and _ASSERTION_RE.search(text)
            )
            removed_asserts = sum(
                1 for _ln, text in removed if not _is_comment_line(text) and _ASSERTION_RE.search(text)
            )
            total_assertions_added += added_asserts
            total_assertions_removed += removed_asserts

            if removed_asserts > added_asserts:
                tampering_findings.append(
                    {
                        "severity": "BLOCK",
                        "rule_id": "ASSERTION_REMOVED",
                        "file": norm_path,
                        "line": removed[0][0] if removed else 0,
                        "message": (
                            f"测试文件净减少断言 {removed_asserts - added_asserts} 处"
                            f"（删除 {removed_asserts} / 新增 {added_asserts}）"
                        ),
                        "recommendation": "禁止通过删减断言来让测试通过，请恢复并强化安全回归断言",
                    }
                )

            removed_funcs: set[str] = set()
            added_funcs: set[str] = set()
            for _ln, text in removed:
                match = _TEST_FUNC_RE.match(text)
                if match:
                    name = next((g for g in match.groups() if g), "")
                    if name:
                        removed_funcs.add(name)
            for _ln, text in added:
                match = _TEST_FUNC_RE.match(text)
                if match:
                    name = next((g for g in match.groups() if g), "")
                    if name:
                        added_funcs.add(name)

            deleted_funcs = sorted(removed_funcs - added_funcs)
            if deleted_funcs and not (added_funcs - removed_funcs):
                tampering_findings.append(
                    {
                        "severity": "BLOCK",
                        "rule_id": "TEST_CASE_DELETED",
                        "file": norm_path,
                        "line": removed[0][0] if removed else 0,
                        "message": f"检测到删除测试用例且无新增替代用例: {', '.join(deleted_funcs)}",
                        "recommendation": "保留原有回归测试，或在确需重构时补充等价/更严格的测试用例",
                    }
                )

            for lineno, text in added:
                if _is_comment_line(text):
                    continue
                if _SKIP_RE.search(text):
                    tampering_findings.append(
                        {
                            "severity": "BLOCK",
                            "rule_id": "TEST_SKIPPED",
                            "file": norm_path,
                            "line": lineno,
                            "message": f"新增跳过/屏蔽测试标记: {text.strip()[:100]}",
                            "recommendation": "修复根因而非跳过失败测试",
                        }
                    )
                if _TRIVIAL_ASSERT_RE.match(text):
                    tampering_findings.append(
                        {
                            "severity": "WARN",
                            "rule_id": "TRIVIAL_ASSERTION",
                            "file": norm_path,
                            "line": lineno,
                            "message": f"检测到恒真断言占位符: {text.strip()}",
                            "recommendation": "改为验证真实业务返回值或安全边界行为的断言",
                        }
                    )

        expected_coverage: dict[str, Any] = {"expected": [], "matched": [], "missing": []}
        raw_expected = params.get("expected_files")
        if isinstance(raw_expected, list):
            expected_list = [
                str(item).replace("\\", "/").strip()
                for item in raw_expected
                if isinstance(item, str) and item.strip()
            ]
            expected_coverage["expected"] = expected_list
            for target in expected_list:
                normalized_target = target.lstrip("/")
                if any(p == normalized_target or p.endswith("/" + normalized_target) for p in touched_paths):
                    expected_coverage["matched"].append(target)
                else:
                    expected_coverage["missing"].append(target)
                    tampering_findings.append(
                        {
                            "severity": "WARN",
                            "rule_id": "EXPECTED_FILE_UNTOUCHED",
                            "file": target,
                            "line": 0,
                            "message": f"预期修复的目标文件未出现在本次 diff 中: {target}",
                            "recommendation": "确认是否修改错文件，或更新预期修复范围说明",
                        }
                    )

        block_count = sum(1 for item in tampering_findings if item["severity"] == "BLOCK")
        warn_count = sum(1 for item in tampering_findings if item["severity"] == "WARN")
        if block_count > 0:
            verdict = "BLOCK"
        elif warn_count > 0:
            verdict = "WARN"
        else:
            verdict = "PASS"

        return {
            "success": True,
            "verdict": verdict,
            "test_files_analyzed": test_files_analyzed,
            "assertion_delta": {
                "added": total_assertions_added,
                "removed": total_assertions_removed,
                "net": total_assertions_added - total_assertions_removed,
            },
            "expected_file_coverage": expected_coverage,
            "tampering_findings": tampering_findings,
        }

    async def stream(self, inputs: Any, **kwargs: Any):
        yield await self.invoke(inputs, **kwargs)

    @staticmethod
    def _normalize_inputs(inputs: Any) -> dict[str, Any]:
        if isinstance(inputs, dict):
            return inputs
        result: dict[str, Any] = {}
        for key in ("diff_text", "diff_file", "expected_files"):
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
