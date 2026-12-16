# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""SARIF v2.1.0 与 Semgrep JSON 安全报告离线分析工具。

继承 ``openjiuwen.core.foundation.tool.Tool``，通过 ``ToolCard`` 声明能力。
纯标准库实现（``json`` + ``pathlib`` + ``re``）：
- ``import`` 期无副作用；不联网、不起子进程、不写文件。
- 支持直接传入 JSON 文本（``content``）或只读读取指定报告文件（``report_path``，限 10MB）。
- 自动识别 SARIF v2.1.0 与 Semgrep JSON，按 ``(rule_id, file, start_line)`` 去重并提取 CWE。
"""

from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

from openjiuwen.core.foundation.tool import Tool, ToolCard

_MAX_REPORT_BYTES = 10 * 1024 * 1024  # 10MB
_DEFAULT_MAX_FINDINGS = 100
_HARD_MAX_FINDINGS = 500
_CWE_RE = re.compile(r"CWE-\d+", re.IGNORECASE)

_SEVERITY_RANK: dict[str, int] = {
    "critical": 4,
    "high": 3,
    "medium": 2,
    "low": 1,
    "info": 0,
}

_SEVERITY_ALIASES: dict[str, str] = {
    "critical": "critical",
    "crit": "critical",
    "blocker": "critical",
    "high": "high",
    "error": "high",
    "medium": "medium",
    "moderate": "medium",
    "warning": "medium",
    "warn": "medium",
    "low": "low",
    "note": "low",
    "info": "info",
    "informational": "info",
    "none": "info",
}


def normalize_severity(raw: Any, security_score: Any = None) -> str:
    """将不同扫描器的严重度或 CVSS/security-severity 分数归一化为 5 级。"""
    if security_score is not None:
        try:
            score = float(security_score)
            if score >= 9.0:
                return "critical"
            if score >= 7.0:
                return "high"
            if score >= 4.0:
                return "medium"
            if score > 0.0:
                return "low"
            return "info"
        except (TypeError, ValueError):
            pass

    text = str(raw or "").strip().lower()
    return _SEVERITY_ALIASES.get(text, "medium" if text else "info")


def _extract_cwes(*values: Any) -> list[str]:
    """从规则标签、metadata 或文本中提取并去重标准 CWE 编号。"""
    found: list[str] = []
    seen: set[str] = set()

    def _walk(item: Any) -> None:
        if isinstance(item, str):
            for match in _CWE_RE.findall(item):
                code = match.upper()
                if code not in seen:
                    seen.add(code)
                    found.append(code)
        elif isinstance(item, (list, tuple, set)):
            for child in item:
                _walk(child)
        elif isinstance(item, dict):
            for child in item.values():
                _walk(child)

    for value in values:
        _walk(value)
    return found


def _parse_sarif(payload: dict[str, Any]) -> tuple[list[str], list[dict[str, Any]]]:
    """解析 SARIF v2.1.0 文档。"""
    tools: list[str] = []
    findings: list[dict[str, Any]] = []
    runs = payload.get("runs")
    if not isinstance(runs, list):
        return tools, findings

    for run in runs:
        if not isinstance(run, dict):
            continue
        driver = (run.get("tool") or {}).get("driver") or {}
        tool_name = str(driver.get("name") or "unknown-sarif-tool").strip()
        if tool_name and tool_name not in tools:
            tools.append(tool_name)

        rule_index: dict[str, dict[str, Any]] = {}
        for rule in driver.get("rules") or []:
            if isinstance(rule, dict) and rule.get("id"):
                rule_index[str(rule["id"])] = rule

        for result in run.get("results") or []:
            if not isinstance(result, dict):
                continue
            rule_id = str(result.get("ruleId") or "unknown-rule").strip()
            rule_meta = rule_index.get(rule_id, {})
            rule_props = rule_meta.get("properties") or {}
            res_props = result.get("properties") or {}

            score = res_props.get("security-severity") or rule_props.get("security-severity")
            default_level = (rule_meta.get("defaultConfiguration") or {}).get("level")
            severity = normalize_severity(result.get("level") or default_level, score)

            message_obj = result.get("message") or {}
            message = str(
                message_obj.get("text")
                or message_obj.get("markdown")
                or (rule_meta.get("shortDescription") or {}).get("text")
                or ""
            ).strip()

            file_path = "<unknown>"
            start_line = 0
            locations = result.get("locations") or []
            if isinstance(locations, list) and locations:
                phys = (locations[0] or {}).get("physicalLocation") or {}
                artifact = phys.get("artifactLocation") or {}
                region = phys.get("region") or {}
                if artifact.get("uri"):
                    file_path = str(artifact["uri"])
                if isinstance(region.get("startLine"), int):
                    start_line = region["startLine"]

            cwes = _extract_cwes(
                rule_props.get("tags"),
                rule_props.get("cwe"),
                res_props.get("tags"),
                message,
            )
            findings.append(
                {
                    "tool": tool_name,
                    "rule_id": rule_id,
                    "severity": severity,
                    "file": file_path,
                    "start_line": start_line,
                    "cwe": cwes,
                    "message": message[:300],
                }
            )
    return tools, findings


def _parse_semgrep(payload: dict[str, Any]) -> tuple[list[str], list[dict[str, Any]]]:
    """解析 Semgrep JSON 输出。"""
    findings: list[dict[str, Any]] = []
    results = payload.get("results")
    if not isinstance(results, list):
        return ["semgrep"], findings

    for item in results:
        if not isinstance(item, dict):
            continue
        extra = item.get("extra") or {}
        metadata = extra.get("metadata") or {}
        rule_id = str(item.get("check_id") or "semgrep-rule").strip()
        severity = normalize_severity(
            metadata.get("impact") or extra.get("severity") or "medium"
        )
        start_obj = item.get("start") or {}
        start_line = int(start_obj.get("line") or 0)
        file_path = str(item.get("path") or "<unknown>")
        message = str(extra.get("message") or "").strip()
        cwes = _extract_cwes(metadata.get("cwe"), metadata.get("references"), message)
        findings.append(
            {
                "tool": "semgrep",
                "rule_id": rule_id,
                "severity": severity,
                "file": file_path,
                "start_line": start_line,
                "cwe": cwes,
                "message": message[:300],
            }
        )
    return ["semgrep"], findings


def _render_markdown(
    report_format: str,
    tools: list[str],
    summary: dict[str, Any],
    findings: list[dict[str, Any]],
) -> str:
    """将分诊结果渲染为精简 Markdown 报告。"""
    lines = [
        f"# 安全扫描分诊报告（{report_format.upper()}）",
        "",
        f"- 扫描工具：{', '.join(tools) if tools else 'unknown'}",
        (
            f"- 告警统计：原始 {summary['raw_count']} 条 → 去重后 {summary['dedup_count']} 条"
            f"（展示 {summary['returned_count']} 条）"
        ),
        (
            "- 严重度分布："
            f"Critical {summary['severity_counts']['critical']} / "
            f"High {summary['severity_counts']['high']} / "
            f"Medium {summary['severity_counts']['medium']} / "
            f"Low {summary['severity_counts']['low']} / "
            f"Info {summary['severity_counts']['info']}"
        ),
    ]
    if summary["top_cwes"]:
        cwe_text = ", ".join(f"{item['cwe']}({item['count']})" for item in summary["top_cwes"])
        lines.append(f"- 高频 CWE：{cwe_text}")
    lines.append("")

    if not findings:
        lines.append("当前过滤条件下无命中告警。")
        return "\n".join(lines)

    lines.extend(
        [
            "| 严重度 | 规则 ID | 位置 | CWE | 摘要 |",
            "| --- | --- | --- | --- | --- |",
        ]
    )
    for finding in findings:
        loc = (
            f"`{finding['file']}:{finding['start_line']}`"
            if finding["start_line"]
            else f"`{finding['file']}`"
        )
        cwe_str = ", ".join(finding["cwe"]) if finding["cwe"] else "-"
        msg = finding["message"].replace("|", "\\|").replace("\n", " ")[:120]
        lines.append(
            f"| {finding['severity'].upper()} | `{finding['rule_id']}` | {loc} | {cwe_str} | {msg} |"
        )
    return "\n".join(lines)


def analyze_report_payload(
    payload: Any,
    min_severity: str = "info",
    max_findings: int = _DEFAULT_MAX_FINDINGS,
) -> dict[str, Any]:
    """解析、去重、过滤并汇总 SARIF / Semgrep JSON 对象。"""
    if not isinstance(payload, dict):
        return {"success": False, "error": "报告根节点必须是 JSON 对象"}

    if isinstance(payload.get("runs"), list):
        report_format = "sarif"
        tools, raw_findings = _parse_sarif(payload)
    elif isinstance(payload.get("results"), list):
        report_format = "semgrep"
        tools, raw_findings = _parse_semgrep(payload)
    else:
        return {
            "success": False,
            "error": "未识别的报告结构：需要 SARIF v2.1.0（含 runs 数组）或 Semgrep JSON（含 results 数组）",
        }

    min_level = normalize_severity(min_severity)
    min_rank = _SEVERITY_RANK.get(min_level, 0)
    capped_max = max(1, min(int(max_findings), _HARD_MAX_FINDINGS))

    deduped: list[dict[str, Any]] = []
    seen_keys: set[tuple[str, str, int]] = set()
    for item in raw_findings:
        key = (item["rule_id"], item["file"], item["start_line"])
        if key in seen_keys:
            continue
        seen_keys.add(key)
        deduped.append(item)

    filtered = [
        item for item in deduped if _SEVERITY_RANK.get(item["severity"], 0) >= min_rank
    ]
    filtered.sort(
        key=lambda x: (-_SEVERITY_RANK.get(x["severity"], 0), x["file"], x["start_line"], x["rule_id"])
    )

    severity_counts = {level: 0 for level in ("critical", "high", "medium", "low", "info")}
    cwe_counter: Counter[str] = Counter()
    for item in filtered:
        severity_counts[item["severity"]] = severity_counts.get(item["severity"], 0) + 1
        for cwe in item["cwe"]:
            cwe_counter[cwe] += 1

    returned = filtered[:capped_max]
    summary = {
        "report_format": report_format,
        "tools": tools,
        "raw_count": len(raw_findings),
        "dedup_count": len(deduped),
        "filtered_count": len(filtered),
        "returned_count": len(returned),
        "min_severity": min_level,
        "severity_counts": severity_counts,
        "top_cwes": [{"cwe": k, "count": v} for k, v in cwe_counter.most_common(10)],
    }

    return {
        "success": True,
        "summary": summary,
        "findings": returned,
        "markdown_report": _render_markdown(report_format, tools, summary, returned),
    }


def _read_report_file(report_path: str) -> tuple[str | None, str | None]:
    """安全只读读取报告文件（普通文件校验 + 10MB 上限）。"""
    path = Path(report_path)
    if not path.exists():
        return None, f"报告文件不存在：{report_path}"
    if not path.is_file():
        return None, f"目标路径不是普通文件：{report_path}"
    size = path.stat().st_size
    if size > _MAX_REPORT_BYTES:
        return None, f"报告文件超过 10MB 上限（当前 {size} 字节）"
    try:
        return path.read_text(encoding="utf-8"), None
    except (OSError, UnicodeDecodeError) as exc:
        return None, f"读取报告文件失败：{exc}"


class SarifAnalyzerTool(Tool):
    """SARIF v2.1.0 与 Semgrep JSON 安全报告离线分析工具。"""

    def __init__(self) -> None:
        super().__init__(
            ToolCard(
                id="sarif_analyzer",
                name="sarif_analyzer",
                description=(
                    "离线解析 SARIF v2.1.0 或 Semgrep JSON 扫描报告，自动去重、"
                    "归一化严重度并聚合 CWE，返回结构化分诊结果与 Markdown 报告。"
                ),
                input_params={
                    "type": "object",
                    "properties": {
                        "content": {
                            "type": "string",
                            "description": "SARIF v2.1.0 或 Semgrep JSON 原始文本（与 report_path 二选一）",
                        },
                        "report_path": {
                            "type": "string",
                            "description": "本地 SARIF / Semgrep JSON 报告文件路径（只读，限 10MB，与 content 二选一）",
                        },
                        "min_severity": {
                            "type": "string",
                            "enum": ["info", "low", "medium", "high", "critical"],
                            "description": "最低保留严重度，默认 info",
                        },
                        "max_findings": {
                            "type": "integer",
                            "description": "最多返回的告警条数（1-500），默认 100",
                        },
                    },
                },
            )
        )

    async def invoke(self, inputs: dict[str, Any], **kwargs: Any) -> dict[str, Any]:
        del kwargs
        if not isinstance(inputs, dict):
            return {"success": False, "error": "inputs 必须是 JSON 对象"}

        raw_content = inputs.get("content")
        report_path = inputs.get("report_path")

        if isinstance(raw_content, str) and raw_content.strip():
            if len(raw_content.encode("utf-8")) > _MAX_REPORT_BYTES:
                return {"success": False, "error": "content 文本超过 10MB 上限"}
            text = raw_content
        elif isinstance(report_path, str) and report_path.strip():
            text, err = _read_report_file(report_path.strip())
            if err is not None or text is None:
                return {"success": False, "error": err or "无法读取报告文件"}
        else:
            return {"success": False, "error": "请提供 content（JSON 文本）或 report_path（报告文件路径）"}

        try:
            payload = json.loads(text)
        except json.JSONDecodeError as exc:
            return {"success": False, "error": f"JSON 解析失败：{exc}"}

        min_severity = str(inputs.get("min_severity") or "info")
        max_findings_raw = inputs.get("max_findings", _DEFAULT_MAX_FINDINGS)
        try:
            max_findings = int(max_findings_raw)
        except (TypeError, ValueError):
            return {"success": False, "error": "max_findings 必须是整数"}

        return analyze_report_payload(payload, min_severity=min_severity, max_findings=max_findings)

    async def stream(self, inputs: dict[str, Any], **kwargs: Any):
        yield await self.invoke(inputs, **kwargs)
