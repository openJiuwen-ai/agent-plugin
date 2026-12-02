# AGENTS.md

## Overall Goal

你正在 JiuwenSwarm（聚问蜂群）官方 plugin 插件包集合仓中协作开发。本仓对应 Hub 市场资产类型 `agent-plugin`，为智能体提供 skill / tool / rail 三类能力扩展的一站式内容源。

默认先阅读 `docs/plugin-spec.md` 与 `CONTRIBUTING.md`，理解插件包规范和贡献流程，再做最小侵入式修改。`plugins/<name>/` 内的任何内容都是要分发给用户的，不要把测试、脚本或仓库层文档放进去。

## Repository Layout

- `README.md`: 仓库简介与插件目录（表格由 `scripts/catalog.py` 生成）。
- `plugins/`: 插件包实体（扁平一层，一包一目录；内容 = 用户拿到的内容）。
- `templates/plugin-template/`: 脚手架模板，`scripts/init.py` 消费。
- `scripts/`: 工具链：init / validate / catalog / build / publish / sync_builtin。
- `catalog/catalog.json`: 生成物：插件目录清单（lockfile 式），勿手改。
- `docs/`: 插件包规范、发布流程、仓库设计文档。
- `tests/`: 工具链单测 + 各插件行为测试（不随包分发）。
- `pytest.ini`: 测试配置，testpaths = tests。

## Core Modules

### Plugin package structure
- `plugins/<name>/manifest.json`: 包定义与能力声明（skills / tools / rails）。
- `plugins/<name>/skills/<name>/SKILL.md`: frontmatter name 必须等于目录名。
- `plugins/<name>/tools/<name>_tool.py`: 进程内执行的工具代码（PR 必审）。
- `plugins/<name>/rails/<name>_rail.py`: 生命周期钩子代码（PR 必审）。

### Toolchain
- `scripts/init.py`: 生成插件骨架（可选预置 skill / tool / rail 组件）。
- `scripts/validate.py`: 三层校验：L0 规范 / L1 静态（AST 级）/ L2 热加载（需 jiuwenswarm 运行环境）。
- `scripts/catalog.py`: 生成 `catalog/catalog.json` 并同步 README 插件目录表格。
- `scripts/publish.py`: 发布到 Hub（需 `JIUWENSWARM_HUB_TOKEN`，合并 main 不自动发布）。
- `scripts/pr_check.py`: PR 质量门禁的本地等价物。

## Runtime Contracts

- 插件 id = 目录名 = `manifest.id`，kebab-case，发布后不可变；改名走「新建插件 + `renames.json` 登记」。
- 1:1 不变量：`plugins/<name>/` 内只放要分发给用户的内容；测试、脚本、文档放仓库层。
- `skills` / `tools` / `rails` 至少声明一类；没有的整段省略，禁止空数组、禁止声明不存在的路径。
- 修改包内容必须递增 `manifest.version`。
- `display_name` / `display_description` / `tags` / `quick_inputs` 一律 `{en, zh}` 双语；`default_init_input` 与 `quick_inputs[0]` 逐字一致。
- `catalog/catalog.json` 与 README 插件目录表是生成物，改动后必须重跑 `python scripts/catalog.py`，勿手改。
- manifest / README 中不得残留 `[TODO]`（L0 校验会拦截）。

## Build, Run, And Test

### Create a plugin

```bash
python scripts/init.py my-plugin --skill usage-guide --tool counter
```

### Validate

```bash
python scripts/validate.py --only my-plugin --hot-load   # L2 需 jiuwenswarm 运行环境
```

### Refresh catalog

```bash
python scripts/catalog.py
```

### Tests

在仓库根目录执行：

```bash
python -m pytest -q
```

插件行为测试放 `tests/plugins/<name>/test_*.py`，不随包分发。提 PR 前用 `python scripts/pr_check.py` 自检。

## Working Rules

- 修改前先确认影响的是插件内容、manifest 声明、工具链行为，还是文档；改包内容必须递增版本并重跑 validate + catalog + pytest。
- `tools/` 与 `rails/` 是进程内执行的 Python 代码：import 期无副作用（不联网、不起子进程、不写文件）；写入路径来自工具入参或 `get_workspace()` 会话目录；密钥零入库；第三方依赖须声明并按「缺依赖 → success=false」降级。
- 遵循「一个插件一个场景」，细粒度小插件优于大杂烩（渐进披露控制 token 成本）。
- 安全审查按 `docs/review-checklist.md` 执行，涉及 tools / rails 的 PR 必审。

## Commit Rules

- Commit 信息使用类型前缀，格式如 `feat: add web-to-markdown plugin` / `chore: 初始化 agent-plugin 仓库`。
- Commit 正文说明具体修改内容和修改原因。
