# agent-plugin 技术定位与检视参考

依据本仓 `f05b329` 的实际代码整理（2026-12-09）。
这是检视导航，不是全仓代码审计，也不替代项目维护的权威规约。待审版本发生变化时重新读取实际文件；不要硬编码本文未列出的能力值、默认值或状态数量。

## 仓库定位

openJiuwen / JiuwenSwarm 官方插件包集合仓（Hub 市场资产类型 `agent-plugin`）。
插件是能力包：skill 指导、tool 执行、rail 生命周期监听，三类组件至少声明一类。
分发链路有三条：Hub 在线安装、jiuwenswarm `built_in` 内置、开发者本地直装
（`~/.jiuwenswarm/agent/workspace/plugins/plugin_packages/local/`）。
本仓同时维护插件工具链（init / validate / catalog / build / publish / sync_builtin）。

## 目录与依据导航

表中路径均为当前真实存在的入口。先读根 `CONTRIBUTING.md` 与 `docs/plugin-spec.md`，
再向下读取实际影响的子目录。集中 spec（`.agents/agent-docs/specs/<module>/`）正在建立；
找不到相应规约时记录缺口，使用真实导出、`docs/` 与行为测试，不虚构模块规范。

| 目录 | 技术职责与需审视的边界 | 入口与文档 |
|---|---|---|
| `plugins/<name>/` | 插件包实体，扁平一层：manifest.json、README、avatars、skills/、tools/、rails/。**内容 = 用户拿到的内容**，开发态文件禁止入内。id = 目录名 = manifest.id，发布后不可变。 | [example-plugin](../../../../plugins/example-plugin)（参考实现）；[plugin-spec](../../../../docs/plugin-spec.md) |
| `scripts/` | 工具链：init.py（脚手架）、validate.py（L0/L1/L2 三层校验）、catalog.py（目录清单生成）、build.py、publish.py、sync_builtin.py（同步 jiuwenswarm built_in）、pr_check.py。 | [scripts](../../../../scripts)；[hub-publish](../../../../docs/hub-publish.md) |
| `templates/plugin-template/` | 脚手架模板，由 `scripts/init.py` 消费。 | [templates](../../../../templates/plugin-template) |
| `catalog/catalog.json` | 生成物：lockfile 式插件目录清单，由 catalog.py 生成，不手改。 | [catalog](../../../../catalog) |
| `tests/` | 工具链单测 + 各插件行为测试（`tests/plugins/<name>/`），不随包分发。 | [tests](../../../../tests)；pytest.ini |
| `docs/` | 插件包规范（权威来源）、Hub 发布流程、PR 安全审查清单、仓库设计文档。 | [docs](../../../../docs)；[review-checklist](../../../../docs/review-checklist.md) |

## 重点审视边界

- 插件边界：插件是能力包，禁止声明 `persona` / `agent_card` / `model` / `subagents` / `memories` / `rubrics` / `mcps`；未使用段整段省略，禁止空数组。
- 安全审查：tools/rails 是可执行代码，PR 走 `docs/review-checklist.md`；新引入的第三方依赖、网络访问、文件写入需逐项说明。
- 不变量：`renames.json` 登记 id 改名映射；`catalog/catalog.json` 与 README 插件表必须由脚本生成后提交。
- 热加载：L2 校验依赖 jiuwenswarm 运行环境，缺环境时 PARTIAL 不算通过。
- 下游同步：旗舰插件随 jiuwenswarm `built_in` 分发，改动需核对 `sync_builtin.py` 的同步产物与主仓 plugin-creator 规范的一致性。

## 验证和文档口径

- 测试入口见 `.agents/rules/testing.md`；新增/修改插件必须跑 `validate.py --only <name>` 与 `catalog.py`。
- 本地不运行仓库未配置的格式化与静态检查。
- 规范变更（plugin-spec.md）走本仓 PR 评审，并与 jiuwenswarm 主仓 plugin-creator 技能同步。
- manifest 双语字段、README 中英两个版本同 PR 更新；不假装 L2 热加载已在无环境时执行。
