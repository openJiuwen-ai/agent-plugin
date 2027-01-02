# 工具结果投影（tool-result-projection）

把智能体即将复述的模型侧工具结果先做凭据脱敏与体积预算裁剪，避免长响应撑爆上下文或把 `Authorization: Bearer …` / `api_key` 原样带进模型对话。

## English

Redact credentials and bound bulky tool results with a structured preview and stats before they reach the model context.

## 为什么需要它

官方 `jiuwenswarm#16728` 与 `#16175` 记录了工具结果入模前的裁剪与脱敏问题：内置脱敏规则 `builtin_kv_sensitive` 对 `Authorization: Bearer <token>` 只掩码了 `Bearer`，真实 Token 仍原样保留；同时数组/对象/深度无预算会导致上下文膨胀。插件层无法透明拦截工具返回值，因此本包提供**显式调用**的投影工具 + 一条 Rail 提示，诚实标注这一边界。

## 核心能力

- **project_tool_result（tool）**：输入 `result`（JSON 字符串或任意文本）与可选预算 `max_array_items` / `max_object_keys` / `max_depth` / `max_chars` / `max_total_chars` / `sensitive_keys`；递归裁剪数组、对象键数、嵌套深度与字符串长度；掩码内置与自定义敏感键的值，并正则脱敏 `Bearer` / `Basic` / `Token` / `ApiKey` 凭据体（含凭据键名后的 scheme 前缀取值；`Basic` / `Token` 后跟普通英文短语时保留原文，短令牌或纯字母令牌可能原样保留，投影结果需人工核查）；返回 `projected`、`truncated`、`redacted`、`stats`。只读入参，不写文件、不联网。
- **tool-result-budget（skill）**：规定从调用工具到只引用 `projected`、如实报告裁剪统计的工作流与验收标准。
- **ToolResultBudgetRail（rail）**：`before_model_call` 通过 `PromptSection` 注入结果预算提示，`uninit` 中 `remove_section` 清理，避免跨会话泄漏。

## 组件协作

```
工具返回 ──► tool-result-budget skill（指导）──► project_tool_result tool（脱敏 + 裁剪）
                                                       │ projected + stats
                                                       ▼
                                          模型只看到有界且已脱敏的结果
ToolResultBudgetRail（旁路）──► before_model_call 注入预算提醒，uninit 清理
```

## 目录结构

```
tool-result-projection/
├── manifest.json
├── README.md
├── skills/tool-result-budget/SKILL.md
├── tools/project_tool_result_tool.py    # ProjectToolResultTool(Tool)
└── rails/tool_result_budget_rail.py     # ToolResultBudgetRail(DeepAgentRail)
```

## 验收标准

- 内置凭据键（含 camelCase、`authorization` / `proxy-authorization` / `x-auth-token` 等前后缀形态、`secretValue` / `passwordHash` / `tokenValue` / `credentialValue` / `authInfo` 等前缀形态、`admin_pwd` / `db_pass` / `basic_auth` 等复合后缀，以及 `app.token` / `cfg.password` 等点号形态；`session_count` / `token_limit` 等元数据后缀豁免）与自定义 `sensitive_keys` 的值掩码为 `[REDACTED]`；文本路径对 `Bearer`/`Basic`/`Token`/`ApiKey` 凭据体及带凭据键名的 KV 值做有界正则脱敏，自定义 `sensitive_keys` 在纯文本路径按 `key=value` / `key: value` 形式生效。脱敏基于已知键名与凭据形态，投影结果仍需人工核查后再入模。
- 裁剪后 `projected` 不超预算，`truncated=true` 时 `stats` 如实给出被裁数量。
- 官方 `scripts/validate.py --only tool-result-projection --require-hot-load` 与 `scripts/catalog.py --check` 均通过。
