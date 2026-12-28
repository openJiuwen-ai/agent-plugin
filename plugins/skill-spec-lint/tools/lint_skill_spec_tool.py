# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""Strict SKILL.md frontmatter preflight matching Hub server rules.

Grounded in skillhub#406 (CLI frontmatter fence parser diverges from server)
and #357 (duplicate role IDs accepted by server but rejected by CLI).

Pure stdlib; no file reads/writes, no network access, no subprocess, no secrets.
All content comes from caller-supplied inputs.
"""

from __future__ import annotations

import re
from typing import Any

from openjiuwen.core.foundation.tool import Tool, ToolCard

MAX_SOURCE_CHARS = 200_000
MAX_FINDINGS = 500
REQUIRED_FIELDS = ("name", "description")
ROLE_KINDS = {"swarm-skill", "team-skill", "swarm_skill", "team_skill"}
KEY_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_-]*)\s*:(.*)$")


def _is_closing_fence(line: str) -> bool:
    """Server rule: no indentation, trailing whitespace stripped, exactly '---'."""
    return line.rstrip(" \t") == "---"


def _strip_comment(value: str) -> str:
    in_single = in_double = False
    idx = 0
    while idx < len(value):
        ch = value[idx]
        if ch == "\\" and in_double and idx + 1 < len(value):
            idx += 2
            continue
        if ch == "'" and not in_double:
            if in_single and idx + 1 < len(value) and value[idx + 1] == "'":
                idx += 2
                continue
            in_single = not in_single
        elif ch == '"' and not in_single:
            in_double = not in_double
        elif ch == "#" and not in_single and not in_double and (idx == 0 or value[idx - 1].isspace()):
            return value[:idx]
        idx += 1
    return value


def _parse_scalar_or_list(raw: str, findings: list[dict[str, Any]], line: int) -> Any:
    text = _strip_comment(raw).strip()
    if not text:
        return ""
    if text[0] in ("'", '"'):
        quote = text[0]
        end = -1
        scan = 1
        while scan < len(text):
            ch = text[scan]
            if quote == '"' and ch == "\\":
                scan += 2
                continue
            if quote == "'" and ch == "'" and scan + 1 < len(text) and text[scan + 1] == "'":
                scan += 2
                continue
            if ch == quote:
                end = scan
                break
            scan += 1
        if end == -1:
            findings.append({"severity": "error", "check": "frontmatter.syntax", "line": line, "message": "未闭合的引号"})
            return ""
        tail = text[end + 1 :].strip()
        if tail and not tail.startswith("#"):
            findings.append({"severity": "error", "check": "frontmatter.syntax", "line": line, "message": f"引号后存在非法内容 {tail[:60]!r}"})
        return text[1:end]
    if text.startswith("[") and text.endswith("]"):
        inner = text[1:-1].strip()
        if not inner:
            return []
        items: list[str] = []
        cur: list[str] = []
        quote = ""
        for ch in inner:
            if quote:
                if ch == quote:
                    quote = ""
                else:
                    cur.append(ch)
            elif ch in ("'", '"'):
                quote = ch
            elif ch == ",":
                items.append("".join(cur).strip())
                cur = []
            else:
                cur.append(ch)
        if quote:
            findings.append({"severity": "error", "check": "frontmatter.syntax", "line": line, "message": "内联列表引号未闭合"})
            return items
        items.append("".join(cur).strip())
        return [i for i in items if i]
    return text


def _parse_simple_yaml(block: list[str], findings: list[dict[str, Any]], start_line: int = 2) -> dict[str, Any]:
    """Parse a flat YAML mapping plus block lists of scalar or mapping roles."""
    result: dict[str, Any] = {}
    seen: set[str] = set()
    idx = 0
    while idx < len(block):
        line = block[idx]
        lineno = start_line + idx
        if not line.strip() or line.lstrip().startswith("#"):
            idx += 1
            continue
        if line[0] in (" ", "\t"):
            findings.append({"severity": "warning", "check": "frontmatter.indentation", "line": lineno, "message": "缩进行未解析；请使用扁平标量或块列表"})
            idx += 1
            continue
        match = KEY_RE.match(line)
        if not match:
            findings.append({"severity": "error", "check": "frontmatter.syntax", "line": lineno, "message": f"非法 frontmatter 行: {line[:120]}"})
            idx += 1
            continue
        key = match.group(1)
        if key in seen:
            findings.append({"severity": "error", "check": "frontmatter.duplicate_key", "line": lineno, "message": f"重复键 {key!r}"})
        seen.add(key)
        raw_val = match.group(2).strip()
        if not _strip_comment(raw_val).strip():
            # 尝试解析块列表（"- item" 或 "- id: x"）
            items: list[Any] = []
            j = idx + 1
            while j < len(block):
                nxt = block[j]
                if not nxt.strip() or nxt.lstrip().startswith("#"):
                    j += 1
                    continue
                item_match = re.match(r"^\s*-\s+(.*)$", nxt)
                if not item_match:
                    # An indented continuation line belongs to the previous
                    # mapping-style list item (e.g. "  - id: a" followed by
                    # "    kind: worker"). Carry its "id" into the last item
                    # so continuation-only role IDs are still collected.
                    if nxt[0] in (" ", "\t"):
                        cont = _strip_comment(nxt.strip())
                        kv = re.match(r"^([A-Za-z_][A-Za-z0-9_-]*)\s*:\s*(.*)$", cont)
                        if kv and items and isinstance(items[-1], dict):
                            items[-1][kv.group(1)] = _parse_scalar_or_list(kv.group(2), findings, start_line + j)
                        j += 1
                        continue
                    break
                body = _strip_comment(item_match.group(1).strip()).strip()
                kv = re.match(r"^([A-Za-z_][A-Za-z0-9_-]*)\s*:\s*(.*)$", body)
                if kv:
                    items.append({kv.group(1): _parse_scalar_or_list(kv.group(2), findings, start_line + j)})
                else:
                    items.append(_parse_scalar_or_list(body, findings, start_line + j))
                j += 1
            result[key] = items if items else ""
            idx = j
            continue
        result[key] = _parse_scalar_or_list(raw_val, findings, lineno)
        idx += 1
    return result


def _audit_source(source: str, findings: list[dict[str, Any]]) -> dict[str, Any]:
    lines = source.splitlines()
    if not lines or lines[0].rstrip(" \t") != "---":
        findings.append({
            "severity": "error",
            "check": "frontmatter.open_fence",
            "line": 1,
            "message": "SKILL.md 必须以独立的 '---' 行开头（skillhub#406）",
        })
        return {"fields": [], "roles": [], "closed": False}

    close_idx = None
    for idx in range(1, len(lines)):
        if _is_closing_fence(lines[idx]):
            close_idx = idx
            break
    if close_idx is None:
        findings.append({
            "severity": "error",
            "check": "frontmatter.close_fence",
            "line": len(lines),
            "message": "缺少闭合的 '---' 行；'----'、'--- text' 与缩进 '  ---' 均不算闭合（skillhub#406）",
        })
        return {"fields": [], "roles": [], "closed": False}

    fields = _parse_simple_yaml(lines[1:close_idx], findings)
    for key in REQUIRED_FIELDS:
        val = fields.get(key)
        if not isinstance(val, str) or not val.strip():
            findings.append({"severity": "error", "check": "frontmatter.required", "line": 0, "message": f"frontmatter 缺少必填字段 {key!r}"})
    kind = str(fields.get("kind") or "").strip().lower()
    roles = fields.get("roles") or fields.get("agents") or []
    if kind in ROLE_KINDS:
        if isinstance(roles, list) and roles:
            ids: list[str] = []
            for role in roles:
                if isinstance(role, str):
                    ids.append(role.strip())
                elif isinstance(role, dict):
                    rid = role.get("id")
                    if isinstance(rid, str):
                        ids.append(rid.strip())
            normalized = [i for i in ids if i]
            counts: dict[str, int] = {}
            for rid in normalized:
                counts[rid] = counts.get(rid, 0) + 1
            duplicates = sorted(rid for rid, n in counts.items() if n > 1)
            if duplicates:
                findings.append({
                    "severity": "error",
                    "check": "frontmatter.duplicate_role_id",
                    "line": 0,
                    "message": f"重复角色 ID（去首尾空格后）: {duplicates}（skillhub#357）",
                })
        else:
            findings.append({"severity": "warning", "check": "frontmatter.roles", "line": 0, "message": "swarm-skill/team-skill 未声明 roles 列表，无法核对角色 ID 唯一性"})
    return {
        "fields": sorted(fields),
        "frontmatter_name": fields.get("name") if isinstance(fields.get("name"), str) else "",
        "roles": roles if isinstance(roles, list) else [],
        "closed": True,
    }


class LintSkillSpecTool(Tool):
    """按 Hub 服务端严格口径预检 SKILL.md frontmatter。"""

    def __init__(self) -> None:
        super().__init__(
            ToolCard(
                id="lint_skill_spec",
                name="lint_skill_spec",
                description=(
                    "Skill 规范预检工具：传入 source（SKILL.md 全文）与可选 skill_name（目录名），"
                    "按 Hub 服务端严格规则逐行检查 frontmatter 围栏（'----'/'--- trailing'/缩进 '  ---' 均为非法闭合）、"
                    "必填字段 name/description、重复键、以及 swarm-skill/team-skill 角色 ID 去空格后唯一性。"
                    "只读入参、不写文件、不联网。"
                ),
                input_params={
                    "type": "object",
                    "properties": {
                        "source": {
                            "type": "string",
                            "description": "SKILL.md 全文",
                        },
                        "skill_name": {
                            "type": "string",
                            "description": "可选：技能目录名，用于核对 frontmatter.name",
                        },
                    },
                    "required": ["source"],
                },
            )
        )

    async def invoke(self, inputs: Any, **kwargs: Any) -> dict[str, Any]:
        try:
            return await self._run_lint(inputs)
        except (ValueError, TypeError, RecursionError) as exc:
            return {"success": False, "error": f"Skill 规范预检失败: {exc}"}

    async def _run_lint(self, inputs: Any) -> dict[str, Any]:
        source = inputs.get("source") if isinstance(inputs, dict) else getattr(inputs, "source", None)
        if not isinstance(source, str) or not source.strip():
            return {"success": False, "error": "缺少必填参数 source"}
        if len(source) > MAX_SOURCE_CHARS:
            return {"success": False, "error": f"source 超过 {MAX_SOURCE_CHARS} 字符上限"}
        skill_name = inputs.get("skill_name") if isinstance(inputs, dict) else getattr(inputs, "skill_name", None)
        if skill_name is not None and not isinstance(skill_name, str):
            return {"success": False, "error": "skill_name 必须是字符串"}

        findings: list[dict[str, Any]] = []
        summary = _audit_source(source, findings)
        if skill_name and summary["closed"]:
            actual = summary.get("frontmatter_name", "")
            if actual != skill_name:
                findings.append({
                    "severity": "error",
                    "check": "frontmatter.name_mismatch",
                    "line": 0,
                    "message": f"frontmatter.name {actual!r} 必须等于技能目录名 {skill_name!r}",
                })
        total = len(findings)
        all_errors = [f for f in findings if f["severity"] == "error"]
        all_warnings = [f for f in findings if f["severity"] == "warning"]
        truncated = total > MAX_FINDINGS
        if truncated:
            # 优先保留 error，且截断时强制 success=false，避免 warning 淹没 error 导致假 PASS
            findings = (all_errors + all_warnings)[:MAX_FINDINGS]
        errors = [f for f in findings if f["severity"] == "error"]
        warnings = [f for f in findings if f["severity"] == "warning"]
        return {
            "success": not all_errors and not truncated,
            "summary": summary,
            "truncated": truncated,
            "total_findings": total,
            "total_error_count": len(all_errors),
            "error_count": len(errors),
            "warning_count": len(warnings),
            "errors": errors,
            "warnings": warnings,
        }

    async def stream(self, inputs: Any, **kwargs: Any):
        yield await self.invoke(inputs, **kwargs)
