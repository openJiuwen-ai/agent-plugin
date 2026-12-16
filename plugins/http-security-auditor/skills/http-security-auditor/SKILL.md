---
name: http-security-auditor
description: 离线审计原始 HTTP 请求/响应报文与 JWT 令牌安全配置。当用户需要检查 HTTP 安全响应头（HSTS/CSP/X-Frame-Options）、Set-Cookie 安全属性、CORS 跨域配置、请求凭据泄露或 JWT Header/Payload 风险时使用本技能。
---

# HTTP 安全报文与 JWT 审计

## 目标

通过 `http_security_auditor` 工具对用户提供的原始 HTTP 报文或 JWT 令牌执行确定性离线审计，输出可落地的加固建议。

- 核心约束：所有发现项、评分与解析字段必须严格来自 `http_security_auditor` 返回值，禁止编造未在报文中出现的响应头或风险。
- 隐私与脱敏：严禁在最终回复中复述完整明文凭据（如 `Authorization`、`Cookie` 或 JWT 签名段）。

## 工作流

1. 提取输入：
   - 若用户提供了原始 HTTP 请求或响应文本，传入 `raw_http`。
   - 若用户提供了单独的 JWT 字符串，传入 `jwt_token`（若 `raw_http` 的 `Authorization: Bearer ...` 中含 JWT，工具也会自动识别）。
2. 调用 `http_security_auditor` 工具。
3. 检查返回值：
   - `success=false`：停止并明确告知 `error`，不伪造审计结果。
   - `success=true`：读取 `score`、`findings`、`jwt_audit` 与 `markdown_report`。
4. 整理输出：
   - 给出总体安全评分与各严重度命中统计；
   - 按 `Critical → High → Medium → Low` 顺序列出风险点、证据与推荐配置片段。

## 验收标准

- 所有风险项与工具返回的 `findings` 一致，无凭空捏造。
- 输出中不泄露任何未脱敏的敏感 Token 或 Cookie 值。
- 报文无高危配置缺陷时如实说明，不强行凑风险项。
