---
name: tool-schema-contract
description: 工具 JSON Schema 体检。当用户排查 @tool 参数校验失败、int | str | None union 误判、additionalProperties 静默丢字段、enum 绕过或 MCP 工具入参异常时使用本技能。
---

# 工具 JSON Schema 体检

## 目标

在工具发布或接入 MCP 前，用离线方式找出 Schema 与样例入参不一致的缺陷；所有结论必须来自 `probe_tool_schema` 工具的真实返回值。

- 核心目标：提前拦下 `agent-core#4507`（`@tool` 将 `int | str | None` 误判为 object）、`#4528`（typed `additionalProperties` 静默删除数值字段）、`#3209`（enum 绕过）等真实问题。
- 关键成功条件：`success=true` 才允许发布；`errors` 逐条修复，`warnings` 逐条确认。

## 工作流

1. 准备工具的 `input_params` JSON Schema（对象或 JSON 字符串）作为 `schema`；可选准备 `samples`（样例入参数组）与 `python_source`（`@tool` 标注的 Python 源码文本）。
2. 调用 `probe_tool_schema`。
3. 按 `errors` 修复：
   - `schema.root` / `schema.type` / `schema.required` / `schema.combinator`：修正 Schema 结构。
   - `payload.additionalProperties_drop`：把 `additionalProperties` 改为 `true` 或显式列出所有允许键，避免数值字段被删除。
   - `payload.type_mismatch` / `payload.enum_mismatch` / `payload.missing_required`：修正样例或 Schema 约束。
   - `python_source.union_annotation`：多类型 union（如 `int | str | None`、`Optional[Union[int, str]]`）会被 `@tool` 误判为 object；改为单一非 None 类型 `Optional[int]`、不含 None 的 `Union[int, str]`（生成 `anyOf`），或显式提供 `input_params=`。
4. 修复后重新调用工具，直到 `success=true`。

## 验收标准

- `success=true`、`error_count=0`；`stats.checked_samples` 与传入样例数一致。
- Schema 根为 object、无禁用产物根参数、`required` 全部在 `properties` 中声明、样例入参全部通过校验。
