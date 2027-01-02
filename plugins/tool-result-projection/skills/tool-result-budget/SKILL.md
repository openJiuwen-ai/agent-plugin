---
name: tool-result-budget
description: 工具结果入模前的脱敏与预算裁剪。当用户要在对话里贴入或复述大体积工具输出、HTTP 响应 JSON、日志或含 Authorization / API Key / Bearer Token / Cookie 的工具结果时使用本技能。
---

# 工具结果脱敏与预算裁剪

## 目标

把工具返回里会撑爆上下文或泄露凭据的部分裁掉，再交给模型复述或继续推理。

- 核心目标：所有脱敏与裁剪结果必须来自 `project_tool_result` 工具的真实返回值，禁止模型自行"原则上不输出密钥"来替代实际脱敏。
- 关键成功条件：`success=true` 时确认 `redacted`、`truncated` 与 `stats` 字段，后续只引用 `projected` 内容。

## 工作流

1. 拿到工具结果原文；若来自 HTTP 响应，保留原始 status 与 headers 以便核对。
2. 调用 `project_tool_result`，入参 `result` 为原始结果的 JSON 字符串或文本；按需设置 `max_array_items`（默认 25）、`max_object_keys`（默认 50）、`max_depth`（默认 32）、`max_chars`（默认 8000）、`sensitive_keys`（额外敏感键名）。
3. 检查返回值：`success=false` 时按 `error` 说明参数错误并停止；`success=true` 时读取 `projected`、`redacted`、`truncated`、`stats`。
4. 只把 `projected` 带入后续对话或回复；若 `truncated=true`，如实说明被裁掉的条目/键/字符数（`stats`），不得声称"完整结果如下"。
5. `ToolResultBudgetRail` 会在模型调用前自动注入预算提示，并在卸载时清理，无需手动管理提示词段。

## 验收标准

- 已知内置敏感键（含 camelCase、`secretValue` / `passwordHash` / `tokenValue` 等前缀形态、`admin_pwd` / `db_pass` / `basic_auth` 等复合后缀，以及 `app.token` / `cfg.password` 等点号形态）、明确凭据值的短键（`pwd` / `pass` / `auth` / `credential`）及自定义 `sensitive_keys` 的值是 `[REDACTED]`；文本中符合凭据形态的 `Bearer`/`Basic`/`Token`/`ApiKey` 凭据体及带凭据键名的 KV 值做有界正则掩码，自定义 `sensitive_keys` 在纯文本路径按 `key=value` / `key: value` 形式生效。脱敏基于已知键名与凭据形态，`session_count` / `token_limit` 等元数据字段不脱敏，短令牌或纯字母令牌可能原样保留，投影结果仍需人工核查后再入模。
- `projected` 中字符串长度不超过 `max_chars` + 截断后缀，数组/对象/深度不超过设定上限。
- 被裁剪时明确给出 `truncated=true` 与统计；不把 `[REDACTED]` 当成真实凭据复述。
