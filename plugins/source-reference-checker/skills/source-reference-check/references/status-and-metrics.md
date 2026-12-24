# 状态优先级、坐标协议与指标分母口径

## 1. 10 种状态及判定优先级

| 优先级 | 状态 | `match_layer` | 含义 |
| --- | --- | --- | --- |
| 1 | `unsupported` | `none` | 非文本 `source.format`、非 `line_span` 的 `location.kind`、非法行列跨度、纯空白非空 `quote`、缺失 `quote` 与 `location`、全源扫描预算耗尽（`scan_budget_exhausted`）、或带坐标规范化视图与标准规范化不一致时的保守降级（`normalization_mapping_unavailable`） |
| 2 | `missing_source` | `none` | `source_id` 不在 `sources` 中 |
| 3 | `out_of_range` | `none` | 声明位置超出源文本行列边界（即使无 `quote` 也优先报出）；若带 `quote` 且 `allow_relocation=true`，会在独立 `suggestion` 字段给出修复线索，但主状态仍为 `out_of_range` |
| 4 | `location_only` | `none` | 声明位置合法，但未提供非空 `quote` |
| 5 | `located` | `L3_located` | 未提供 `location`，全源扫描确认唯一命中（`line_delta: null`） |
| 6 | `exact` | `L1_exact` | 声明位置内原文逐字符唯一命中（不改写 CRLF/LF、缩进或空格） |
| 7 | `normalized_match` | `L2_normalized` | 声明位置内经已启用确定性规范化后唯一命中（列出 `normalizations_applied`） |
| 8 | `relocated` | `L3_relocated` | 声明位置未命中，全源扫描确认唯一命中（提供 `line_delta`） |
| 9 | `ambiguous` | `none` | 声明切片内或全源命中 ≥ 2 处（允许重叠起始偏移扫描），绝不猜测第一处 |
| 10 | `mismatch` | `none` | 未命中且不存在全源匹配（或 `allow_relocation=false` 时声明位置未命中） |

## 2. 行列坐标协议（输入/输出双射）

- 行号与列号均为 **1-based 闭区间**，列号按 Unicode code point 计数（Tab 计 1 code point）。
- 空文本 `""` 行数为 0，任意 `start_line >= 1` 均为 `out_of_range`。
- 末尾换行 `"a\n"` 不产生多余空行（行数仍为 1）；`"a\n\n"` 行数为 2，第 2 行为仅含换行符的行（`raw_len = 1`）。
- 显式 `start_col` / `end_col` 的合法范围为 `1 <= col <= line.raw_len`（包含该行自身的 `\r`/`\n` 换行符），确保引擎返回的任何 `matched_location` 原样回填作为 `location` 重新核验时不会误报 `out_of_range`。
- 多行跨度允许 `end_col < start_col`（如第 10 行第 20 列到第 15 行第 5 列）；仅当 `start_line == end_line` 时要求 `start_col <= end_col`。
- `start_col` 与 `end_col` 必须成对出现或同时省略；当调用方省略列号时，返回的 `declared_location` 只含 `start_line` 与 `end_line`（不虚构列号）。
- **子串语义说明**：仅提供行范围（未提供列号）时，`exact` 表示该行范围内存在唯一的原文子串匹配，**不保证整行缩进完全一致**（例如行内 4 空格缩进中的 2 空格子串也可命中）。如需严格核验整行缩进，请显式传入完整列范围或多行上下文。

## 3. 6 项正交指标分母

所有指标输出 `{numerator, denominator, value, definition}`；`denominator == 0` 时 `value` 固定为 `null`。

- `overall_exact_rate`: `exact / total_references`
- `overall_match_rate`: `(exact + normalized_match + relocated + located) / total_references`（仅代表字符/位置层面找到唯一匹配，不代表全文唯一或语义支持）
- `anchored_quote_match_rate`: `(exact + normalized_match) / refs_with_location_and_quote`（分母含 `missing_source`、`out_of_range`、`unsupported` 等所有同时提供位置与非空摘录的引用）
- `source_coverage_rate`: `refs_whose_source_id_exists_in_sources / total_references`（独立于状态优先级计算，即使同时存在 `unsupported` 也能准确反映来源是否缺失）
- `quote_coverage_rate`: `refs_with_nonblank_quote / total_references`
- `unverifiable_rate`: `(location_only + unsupported) / total_references`（显式排除 `ambiguous`、`mismatch`、`out_of_range`、`missing_source`）
