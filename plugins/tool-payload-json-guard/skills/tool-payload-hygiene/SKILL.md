---
name: tool-payload-hygiene
description: 工具载荷 JSON 守卫。当工具调用参数出现「JSON 序列化不了」、tool.call 事件 arguments 含 set/bytes/NaN、或工具参数 Schema 与实际载荷类型不一致时使用本技能。
---

# 工具载荷 JSON 守卫

## 目标

在工具调用进入序列化/协议链路前，离线找出不可 JSON 序列化内容与 Schema 类型漂移；所有结论必须来自 `check_tool_payload` 工具的真实返回值。

- 核心目标：提前拦下 `jiuwenswarm#16035`（`tool.call` 事件把 arguments 改写成 Python `set` 导致序列化失败）与 `#16581`（`send_file_to_user` 参数 schema 只允许 string 与描述不一致）。
- 关键成功条件：`success=true` 才视为载荷安全。

## 工作流

1. 取得工具调用参数文本 `payload`（Python 表达式或 JSON 字符串）；可选提供 `format`（`auto` / `python` / `json`）与工具 `schema`（`input_params`）。
2. 调用 `check_tool_payload`。
3. 按 `errors` 修复：`payload.set` / `payload.non_json_object` / `payload.non_json_literal` 改为 list/dict/str；`payload.non_finite_number` 去掉 NaN/Infinity；`payload.schema_type_mismatch` / `payload.missing_required` 按 Schema 修正参数。
4. 修复后重跑工具，直到 `success=true`。

## 验收标准

- `success=true`、`error_count=0`，载荷中无 set/bytes/NaN/Infinity/自定义对象，且所有字段符合声明 Schema。
