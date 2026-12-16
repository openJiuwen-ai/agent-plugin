---
name: sarif-security-analyzer
description: SARIF v2.1.0 与 Semgrep JSON 静态安全扫描报告分析与分诊。当用户需要解析 CodeQL/Semgrep/Bandit/Trivy 导出的 SARIF 或 Semgrep JSON 报告、统计漏洞严重度与 CWE 分布、去重并生成修复优先级清单时使用本技能。
---

# SARIF 与 Semgrep 安全报告分析

## 目标

基于 `sarif_analyzer` 工具的真实解析结果，对静态安全扫描报告进行去重、严重度分级与 CWE 汇总，产出可执行的修复优先级清单。

- 核心约束：所有漏洞条目、文件路径、行号、规则 ID 与 CWE 必须严格来自 `sarif_analyzer` 的返回值，禁止编造未出现在报告中的漏洞。
- 失败降级：若 `sarif_analyzer` 返回 `success=false`，直接向用户说明具体错误原因（如 JSON 格式错误、文件不存在或超限），不虚构分析结果。

## 工作流

1. 确认输入来源：
   - 若用户直接粘贴了 SARIF / Semgrep JSON 文本，传入 `content`。
   - 若用户提供了报告文件路径，传入 `report_path`。
   - 若用户指定了最低严重度（如只要 `high` 及以上），传入 `min_severity`；否则默认全量统计。
2. 调用 `sarif_analyzer` 工具。
3. 校验返回值：
   - `success=false`：停止并明确汇报 `error`。
   - `success=true`：读取 `summary`、`findings` 与 `markdown_report`。
4. 整理并输出分诊结论：
   - 展示总体统计（报告格式、工具名、原始条数、去重后条数、各严重度分布与高频 CWE）。
   - 给出工具生成的优先级表格，并为排名前列的高危/严重条目补充人工复核关注点（如是否存在外部不可信输入、是否存在前置鉴权/净化）。

## 验收标准

- 严重度计数、规则 ID、文件路径与行号与工具返回值完全一致。
- 清晰区分原始命中数与去重后有效告警数。
- 当报告中无符合条件的告警时，如实说明 0 条命中，不凭空补充条目。
