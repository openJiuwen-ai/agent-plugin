---
name: plugin-contract-doctor
description: 插件契约发布前预检。当用户准备发布或提交 Agent 插件包、遇到 manifest 声明路径缺失、双语字段不全、SKILL.md frontmatter 不匹配、JSON 重复键或 ToolCard Schema 错误时使用本技能。
---

# 插件契约预检

## 目标

在插件包进入官方装载器或 Hub 前，用调用方提供的清单与文件映射做一次契约体检；所有结论必须来自 `lint_plugin_contract` 工具的真实返回值。

- 核心目标：提前拦下 `skillhub#388` / `pull/391` 中「声明的 tools 入口不存在仍可发布成功」、`jiuwenswarm#17102` 中「参数个数不匹配」等运行时才发现的问题。
- 关键成功条件：`success=true` 才允许发布或提交 PR；`success=false` 时按 `errors[].check` 与 `errors[].file` 逐条修复。

## 工作流

1. 收集插件包内文件映射 `files`：`{"相对路径": "文本内容"}`；二进制内容用 `{"base64": "..."}` 或 `{"hex": "..."}`；并给出 `plugin_id`（必须等于包目录名，kebab-case）。
2. 调用 `lint_plugin_contract`，入参 `{"plugin_id": "...", "files": {...}}`。
3. 按 `errors` 修复：`manifest.id` / `manifest.default_init_input` / `manifest.*` 双语字段、`declared_file.missing` / `skill.missing` / `declared_class.missing`、`skill.frontmatter`、`json.duplicate_key` / `json_syntax`、`utf8_bom`、`toolcard.schema` / `toolcard.invoke`、`rail.hooks`。
4. 修复后重跑工具，直到 `success=true`，再执行官方 `python scripts/validate.py --only <id>` 与 `python scripts/catalog.py --check`。

## 验收标准

- `success=true`、`error_count=0`。
- manifest 声明的每个 skill/tool/rail 路径与类真实存在，所有展示字段双语齐全，`default_init_input` 与 `quick_inputs[0]` 逐字一致。
