---
name: "source-reference-check"
description: "确定性原文引用与行跨度核验技能。当需要检查代码审查意见、技术文档或研究材料中的引用摘录与行号是否同原始文本一致、识别漂移重定位或多处歧义时使用本技能。仅做 L1-L3 确定性核验，不评估语义支持且不认证来源真实性。"
---

# 原文引用核验（source-reference-check）

## 适用边界（必读）

- 本技能调用纯标准库确定性工具 `verify_source_references`，只检验**摘录与声明位置是否和传入源文本一致**（`verification_scope: "reference_integrity"`）。
- **禁止**将核验通过表述为“已证实无幻觉”或 `grounded`。
- 必须原样保留并向用户披露：
  - `semantic_support: "not_evaluated"`（未评估摘录是否语义支持结论）
  - `source_authenticity: "not_verified"`（未认证源文本本身是否伪造）

## 来源可信性守则（强制）

1. `sources[].text` **必须**来自用户上传原件、宿主注入文本或可信只读读取工具的真实输出。
2. **严禁**模型根据待核验结论自行补写、改写或拼凑 `sources` 完成“自证”。
3. 若缺少某份原文，仍保留对应 `references` 条目并让工具如实报告 `missing_source`，不得省略或虚构来源。

## 工作流

1. **收集输入**：整理 `sources: [{id, text, format?}]` 与 `references: [{ref_id, source_id, quote?, location?}]`。不要传入本地磁盘路径。
2. **选择保守选项**：代码核验保持默认严格选项（`normalize_line_endings: true`, `normalize_whitespace: false`, `normalize_unicode_nfc: false`）。仅在非代码散文且用户明确要求时开启行内空白或 NFC 规范化。
3. **调用 `verify_source_references`**：若 `success` 为 `false`，如实转述 `error` 与 `error_code`（如超限或重复 ID）并停止。
4. **按状态解释结果**（完整优先级与分母定义按需读取 `references/status-and-metrics.md`）：
   - `exact` / `normalized_match`：声明位置命中；若为 `normalized_match`，说明 `normalizations_applied` 实际触发项。
   - `relocated`：原位置未命中但全源唯一命中，提示用户核对 `line_delta` 并更新行号。
   - `located`：未提供 `location` 的首次全源唯一定位（不称为“重定位”）。
   - `ambiguous`：存在多处匹配，列出候选范围并要求补充更长摘录或列号，禁止擅自挑选第一项。
   - `out_of_range`：声明位置越界；若返回 `suggestion`，仅作为修复线索展示，不得计入通过。
   - `mismatch` / `missing_source` / `location_only` / `unsupported`：如实标注原因（例如 `scan_budget_exhausted` 表示预算耗尽，不得当作唯一匹配或未找到）。
5. **汇报指标**：始终同时展示 `numerator / denominator` 与 `value`（`denominator == 0` 时保留 `null`）。

## 验收标准

- 汇报中包含 `semantic_support: "not_evaluated"` 与 `source_authenticity: "not_verified"`。
- 未将 `relocated`、`located`、`ambiguous`、`location_only` 或 `out_of_range.suggestion` 混同为 `exact`。
- 所有比率指标均附带显式分母。
