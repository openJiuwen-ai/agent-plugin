# Git Workflow Rules（agent-plugin）

依据仓内提交历史（`feat: add web-to-markdown plugin` 等）与 `CONTRIBUTING.md` 整理。

## 提交

- Conventional Commits：`feat: ...`、`fix: ...`、`docs: ...`、`update: ...`；仓库历史无 scope 前缀，保持一致。
- 合入提交的 `!MR号` 前缀由平台生成，本地提交不自行添加。
- 一个提交/PR 只做一件事：新增插件、插件更新、工具链改动、文档改动分开提交。
- 提交前完成本地三件套：`python scripts/validate.py --only <name>`、`python scripts/catalog.py`、`pytest`。
- 所有提交先展示具体计划并取得用户确认；不自动提交、推送或创建 PR。

## 分支

- 特性/修复/文档分支按仓内现有习惯命名（如 `feat/`、`fix/`、`docs/`），从 `main` 拉出。
- 推送与 PR 按仓库授权与用户确认执行；PR 面向 `main`，走 `.gitcode/` 模板与安全审查清单（`docs/review-checklist.md`）。

## 文档同步

- 公共行为变化同步 `README.md` / `README_EN.md`、`docs/plugin-spec.md`、`CONTRIBUTING.md` 与受影响插件包内 README。
- `catalog/catalog.json` 与 README 插件目录表由 `python scripts/catalog.py` 生成，不手改。
- 开发过程资产（D/F/B/S）按 `.agents/skills/` 流程维护；`modules` 以仓库相对路径为准（如 `plugins/<name>`、`scripts`）。
- 文档不写入个人信息与本机绝对路径；作者未确认前 frontmatter author 保持 null。
