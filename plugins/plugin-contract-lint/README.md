# 插件契约预检（plugin-contract-lint）

对调用方提供的插件清单与文件映射做发布前契约预检，找出声明路径缺失、字段漂移、重复键、BOM 与 ToolCard Schema 缺陷，避免官方 `skillhub#388` / `pull/391` 中「声明的 tools 入口不存在仍可发布成功、直到运行时才发现」的问题。

## English

Preflight manifest, declared file paths, i18n fields, duplicate keys, BOM and ToolCard schema from a caller-supplied file map.

## 为什么需要它

官方 `skillhub#388` 与 `pull/391` 记录了 manifest 中声明不存在的 tool 入口仍可发布成功；`jiuwenswarm#17102` 记录了插件参数个数不匹配导致 `TypeError` 装载失败；`skillhub#406` 记录了 CLI 与服务端 frontmatter 校验不一致。本插件按官方 `docs/plugin-spec.md` 把这些契约做成一次离线预检。

## 核心能力

- **lint_plugin_contract（tool）**：输入 `plugin_id` 与 `files`（`{相对路径: 文本内容 或 {"base64"/"hex": ...}}`）；检查 manifest 必填字段/禁用字段/semver/双语字段/`default_init_input` 与 `quick_inputs[0]` 逐字一致、声明路径真实存在、SKILL.md frontmatter、JSON 重复键与语法、UTF-8 BOM、Python 语法、ToolCard Schema（`id`/`name`/`type: object`/禁用属性/`required` 已声明/`async invoke`）与 Rail 生命周期钩子。只读入参，不读写宿主文件系统、不联网，仅依赖标准库与宿主 openjiuwen 运行时。
- **plugin-contract-doctor（skill）**：规定从收集文件映射到按 `errors[].check` 修复、复检再提交的工作流与验收标准。

## 组件协作

```
插件文件映射 ──► plugin-contract-doctor skill（指导）
                    │ 调用
                    ▼
        lint_plugin_contract tool（契约体检）
                    │ 结构化缺陷报告
                    ▼
        修 manifest / 补文件 / 去重 ──► success=true ──► validate.py / catalog.py
```

## 目录结构

```
plugin-contract-lint/
├── manifest.json
├── README.md
├── skills/plugin-contract-doctor/SKILL.md
└── tools/lint_plugin_contract_tool.py   # LintPluginContractTool(Tool)
```

## 验收标准

- `success=true`、`error_count=0`；manifest 声明的每个 skill/tool/rail 路径与类真实存在。
- 官方 `scripts/validate.py --only plugin-contract-lint --require-hot-load` 与 `scripts/catalog.py --check` 均通过。
