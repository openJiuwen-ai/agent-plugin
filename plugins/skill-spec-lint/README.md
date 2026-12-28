# Skill 规范预检（skill-spec-lint）

按 Hub 服务端严格口径预检 SKILL.md frontmatter 围栏、必填字段、角色 ID 唯一性与重复键，避免本地 CLI 通过、服务端拒收，覆盖官方 `skillhub#406` / `#357` 记录的问题。

## English

Strict SKILL.md frontmatter preflight matching Hub server rules: fences, required fields, role ID uniqueness and duplicate keys.

## 为什么需要它

官方 `skillhub#406` 记录了 CLI `_parse_skill_frontmatter()` 把 `----`、`--- trailing` 误当作闭合围栏，导致本地 validate 通过而服务端拒收；`#357` 记录了 swarm-skill / team-skill 角色 ID 去空格后重复时 CLI 与服务端判定不一致。本插件按服务端规则实现逐行严格解析。

## 核心能力

- **lint_skill_spec（tool）**：输入 `source`（SKILL.md 全文）与可选 `skill_name`；逐行严格解析 frontmatter（开头行去尾空白恰为 `---`，闭合行必须行首无缩进且去尾空白恰为 `---`），检查必填字段 `name`/`description`、重复键、目录名一致性与 `swarm-skill`/`team-skill` 角色 ID 去首尾空格后的唯一性；返回 `success`、`summary`、`errors`、`warnings`。只读入参，不写文件、不联网，仅依赖标准库与宿主 openjiuwen 运行时。
- **skill-spec-doctor（skill）**：规定从传入 SKILL.md 到按 `errors[].check` 修复、复检的固定工作流与验收标准。

## 组件协作

```
SKILL.md 全文 ──► skill-spec-doctor skill（指导）
                    │ 调用
                    ▼
        lint_skill_spec tool（逐行严格 frontmatter 解析）
                    │ 结构化缺陷报告
                    ▼
        修围栏 / 补字段 / 去重复 ──► success=true ──► 发布
```

## 目录结构

```
skill-spec-lint/
├── manifest.json
├── README.md
├── skills/skill-spec-doctor/SKILL.md
└── tools/lint_skill_spec_tool.py   # LintSkillSpecTool(Tool)
```

## 验收标准

- `success=true`、`error_count=0`、`summary.closed=true`。
- 官方 `scripts/validate.py --only skill-spec-lint --require-hot-load` 与 `scripts/catalog.py --check` 均通过。
