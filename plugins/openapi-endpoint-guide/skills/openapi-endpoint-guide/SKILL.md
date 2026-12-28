---
name: openapi-endpoint-guide
description: 把本地 OpenAPI 3 或 Swagger 2 JSON 规范整理为端点清单与 curl 调用示例。当用户要求「列出接口清单」「生成 curl 示例」「整理 OpenAPI/Swagger 文档」时使用本技能，调用 openapi_endpoint_guide 工具。
---

# OpenAPI 接口速查

## 目标

把用户给出的 OpenAPI 3 / Swagger 2 JSON 规范整理为端点清单与 shell 安全的 curl 示例，并如实报告响应码、认证与请求体声明。

- 核心目标：所有端点、参数与响应码必须来自 `openapi_endpoint_guide` 的真实返回值，禁止臆造规范里没有的接口、字段或请求体。
- 关键成功条件：输出包含端点表与 curl 代码块；标注服务地址来源；如实报告截断和跳过的数量。

## 工作流

1. 从用户消息中获取原始 `spec`（JSON 文本）；若为空，向用户索取规范文本，不要自行编写示例规范充当结果。
2. 可选获取 `base_url`（须为 http(s) URL，覆盖规范中的 servers/host）、`method`（按 HTTP 方法过滤）、`max_items` 不适用，本工具使用 `max_endpoints`（1-100，默认 50）。
3. 调用 `openapi_endpoint_guide` 工具，必填 `spec`。
4. 检查返回值：
   - `success=false`：向用户说明 `error`（如非法 JSON、不支持的版本、参数错误），停止，不要编造结果。
   - `success=true`：直接以 `markdown` 字段作为速查正文呈现；若 `base_url_source="default"`，提醒用户当前使用的是示例服务地址，需自行替换 `<token>`、`<value>`、`<request body>` 等占位符（`base_url_source` 取值 `spec` / `input` / `default`）。
5. 明确告知用户这是本地确定性解析结果，不发起任何网络调用；未声明认证的接口不代表无需鉴权，应以实际服务为准。

## 验收标准

- 端点表中的方法、路径、响应码都能在原文规范对应位置找到依据。
- curl 示例中的占位符不改变原规范的路径与参数语义，且单引号包裹避免 shell 注入。
- 无端点时如实显示「未从规范中识别到」，不填占位内容。
