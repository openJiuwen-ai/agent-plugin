---
description: Shared instructions for AI coding assistants in agent-plugin.
---

# AGENTS.md

Shared instructions for AI coding assistants working in `agent-plugin`.
Keep this file specific, factual, and cross-tool. Prefer nearby code and
tests over assumptions.

## What This Repo Is

JiuwenSwarm（九问蜂群）官方 plugin 插件包集合仓（Hub 市场资产类型 `agent-plugin`）：
为智能体提供 skill / tool / rail 三类能力扩展的一站式内容源，同时维护插件工具链。

- `plugins/<name>/`：插件包实体，扁平一层。**内容 = 用户拿到的内容**，开发态文件一律放 `tests/plugins/<name>/`。
- `templates/plugin-template/`：脚手架模板，`scripts/init.py` 消费。
- `scripts/`：工具链：init / validate / catalog / build / publish / sync_builtin / pr_check。
- `catalog/catalog.json`：生成物，lockfile 式目录清单，不手改。
- `docs/`：插件包规范（`plugin-spec.md`，权威来源）、Hub 发布流程、PR 安全审查清单、仓库设计文档。
- `tests/`：工具链单测 + 各插件行为测试，不随包分发。

分发链路：Hub 在线安装（扩展中心）；旗舰插件随 jiuwenswarm `built_in` 分发；
开发者直装（`plugins/<name>/` 拷到 `~/.jiuwenswarm/agent/workspace/plugins/plugin_packages/local/`）。

## Instruction Priority

- Follow system, tool, and user instructions first, then this file, then
  module-local docs.
- Before changing behavior, inspect the touched plugin/tool script, its
  manifest, and nearby tests.
- Prefer small, targeted diffs. Do not refactor unrelated plugins or tooling
  opportunistically.

## Core Boundaries

- 插件是能力包，**禁止**声明 `persona` / `agent_card` / `model` / `subagents` / `memories` / `rubrics` / `mcps`。
- `skills` / `tools` / `rails` 至少声明一类；未使用段整段省略，禁止空数组，禁止声明不存在的路径。
- 插件 id = 目录名 = `manifest.id`，kebab-case，发布后不可变；改名走 `renames.json`。
- 工具可执行代码（tools / rails）必须过 `docs/review-checklist.md` 安全审查。
- 规范变更（plugin-spec.md）走本仓 PR 评审，并与 jiuwenswarm 主仓 plugin-creator 同步。

## Commands

- Scaffold: `python scripts/init.py my-plugin --skill usage-guide --tool counter`
- Validate one plugin: `python scripts/validate.py --only <name>`（L0/L1/L2；L2 需 jiuwenswarm 运行环境）
- Refresh catalog: `python scripts/catalog.py`（生成 catalog.json 并同步 README 表格）
- Tests: `pytest`（pytest.ini 配置 testpaths）
- 贡献流程与硬性规则见 `CONTRIBUTING.md`。

## More Detail

- Code style: `.agents/rules/code-style.md`
- Testing: `.agents/rules/testing.md`
- Git workflow: `.agents/rules/git-workflow.md`
- 插件包规范（权威）：`docs/plugin-spec.md`
- Hub 发布流程：`docs/hub-publish.md`
- PR 安全审查清单：`docs/review-checklist.md`

## AI coding 流程与文档基础设施

本仓库项目级 skill 维护在 `.agents/skills/`，按当前任务阶段读取：

- `.agents/skills/jw-coding-flow/SKILL.md`：需求、设计、开发、检视与交付的流程入口。
- `.agents/skills/jw-design/SKILL.md`：仅设计阶段，包含设计概览、架构和特性方案参考。
- `.agents/skills/jw-dev/SKILL.md`：开发、测试、契约同步及 feature / bugfix 记忆维护。
- `.agents/skills/jw-review/SKILL.md`：代码检视入口；按 agent-plugin 技术定位、模块规则/spec 审视工作区、提交或分支差异，核对跨层影响、兼容与回归证据并交接复查，不限定 PR 场景。
- `.agents/skills/jw-testing/SKILL.md`：独立撰写与维护转测文档，输出暂存本地被忽略的 designs/testing/，不进入设计生命周期或索引。

**编码开发必须使用 jw-coding-flow**：凡是实现特性、修复缺陷、重构或补写测试等改动代码的任务，动手前先读取
`.agents/skills/jw-coding-flow/SKILL.md`，按其阶段路由与强制要求选择 jw-design / jw-dev 等阶段 skill，不得跳过直接改代码。

集中 spec 正在按模块逐步建立；缺失时以真实代码、`docs/` 与行为测试为依据，不虚构模块规范。

实际资产位于 `.agents/agent-docs/` 的 `designs/`、`specs/`、`features/`、`bugfix/`。
新 design 使用 `D-YYYYMMDD-HHMM-<slug>`；feature / bugfix 使用 `F_` / `B_` 加 `YYYYMMDD_HHMM` 和主题。时间均采用 Asia/Singapore，
精确到分钟；spec 使用 `specs/<module>/S_NN_<slug>.md`。具体位置与交接规则见对应 skill。
不运行格式化工具或仓库未配置的静态检查。

## D / F / B / S 文档约定

文档根目录为 `.agents/agent-docs/`；元数据、作者与索引规则见 `.agents/skills/jw-design/references/document-metadata.md`。

| 类型 | 用途 | 位置 |
|---|---|---|
| D | 开发前方案、取舍与真实评审/确认 | `designs/proposals/` → `active/` → `archive/` |
| F | 实际实施、开发决策、设计偏差、验证与遗留 | 新文件直接放 `features/F_YYYYMMDD_HHMM_<slug>.md`，不分模块子目录 |
| B | 故障现象、根因、修复决策与回归证据 | `bugfix/<module>/B_YYYYMMDD_HHMM_<slug>.md` |
| S | 当前有效契约、接口、状态与不变量 | `specs/<module>/S_NN_<slug>.md` |

受管文档（含说明与生成索引）必须有 YAML frontmatter。author 使用创建时仓库有效的 Git user.name，author_email 使用对应 user.email；后续普通修改不覆盖原作者；作者未确认前保持 null，不猜测署名。
F/B 必须显式声明 designs；有 D 填完整标识列表，无独立 D 填 [] 并写 design_note，历史待核实用 null 并说明。
`modules` 使用仓库相对路径（如 `plugins/<name>`、`scripts`）；files 记录实际代码范围。
写作、修改、迁移文档后在本任务中自动执行：

```bash
python .agents/skills/jw-design/scripts/sync_documents.py --document <本次新建文档路径>
```

执行 Python 前初始化含 PyYAML 的环境；仅刷新索引时省略 --document。工具维护根总索引及 D/F/B/S 分类索引，不手工改索引。
这项同步是写作收尾，不安装 watcher/Git hook，不授权提交；检视阶段保持候选只读。转测资料继续由 jw-testing 独立管理，不进入正式索引。
