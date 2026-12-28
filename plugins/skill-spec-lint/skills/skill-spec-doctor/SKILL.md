---
name: skill-spec-doctor
description: SKILL.md frontmatter 严格预检。当用户准备发布 Skill / Swarm Skill / Team Skill 到 Hub、遇到本地 validate 通过但服务端报 frontmatter 缺少闭合 '---' 或角色 ID 重复时使用本技能。
---

# SKILL.md 规范预检

## 目标

按 Hub 服务端严格口径预检 SKILL.md frontmatter，避免本地 CLI 通过、服务端拒收；所有结论必须来自 `lint_skill_spec` 工具的真实返回值。

- 核心目标：拦下 `skillhub#406`（`----` / `--- trailing` / 缩进 `  ---` 被 CLI 误当作闭合围栏）与 `#357`（swarm-skill / team-skill 角色 ID 去空格后重复）。
- 关键成功条件：`success=true` 才允许发布或提交 PR。

## 工作流

1. 传入 `source`（SKILL.md 全文）与可选 `skill_name`（技能目录名）。
2. 调用 `lint_skill_spec`。
3. 按 `errors[].check` 修复：`frontmatter.open_fence` / `frontmatter.close_fence` 改为行首独立 `---`；`frontmatter.required` 补齐 `name` / `description`；`frontmatter.duplicate_key` 删除重复字段；`frontmatter.duplicate_role_id` 为角色分配唯一 ID；`frontmatter.name_mismatch` 与目录名对齐。
4. 修复后重跑工具，直到 `success=true`。

## 验收标准

- `success=true`、`error_count=0`；`summary.closed=true`，frontmatter 围栏、必填字段与角色 ID 均符合服务端规则。
