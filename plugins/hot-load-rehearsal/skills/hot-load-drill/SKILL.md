---
name: hot-load-drill
description: 插件提交 PR 前的热加载预演与规范体检。当用户写完或修改 JiuwenSwarm 插件包、遇到插件热加载失败 / Tool already bound / manifest 与 catalog 不一致 / Rail 提示词泄漏，或准备提插件 PR 时使用本技能。
---

# 插件热加载预演与提 PR 体检

## 目标

在插件 PR 进入官方评审前，用一次调用把「会被 CI 或 reviewer 拦下」的问题全部找出来，避免反复返工。

- 核心目标：所有结论必须来自 `hot_load_rehearse` 工具的真实返回值，禁止凭经验判断「应该没问题」。
- 关键成功条件：`success=true` 才允许提 PR；`success=false` 时按 `errors` 逐条修复后重跑。

## 工作流

1. 确认待检查的插件包绝对路径 `plugin_dir`；若仓库内有 `catalog/catalog.json`，一并传入 `catalog_path`。
2. 调用 `hot_load_rehearse` 工具，入参 `{"plugin_dir": "...", "catalog_path": "..."}`（首次发布的插件可省略 `catalog_path`）。
3. 检查返回值：`success=false` 时，按 `errors[].check` 与 `errors[].message` 定位修复；`warnings` 逐条确认是否需要处理。
4. 修复后重新调用工具，直到 `success=true` 且 `hot_load.ok=true`。
5. 最后在仓库层执行官方门禁等价命令：`python scripts/pr_check.py` 与 `python scripts/catalog.py --check`；具备 openjiuwen 环境时再跑 `python scripts/validate.py --require-hot-load`。

## 检查范围

- 两次复现官方 canonical 热加载链（`openjiuwen.extensions.harness.<pkg>` 命名空间），检测导入错误、继承链断裂、无参构造失败与「Tool already bound」绑定残留。
- manifest 契约：id 等于目录名、package_type/source、semver、禁用字段、双语展示字段、`default_init_input` 与 `quick_inputs[0]` 逐字一致。
- 目录与路径：声明的 skill/tool/rail 路径真实存在且不越界、SKILL.md frontmatter `name` 等于目录名、包内无开发态文件与占位符残留。
- ToolCard 契约：字面量 id/name、object Schema、禁止暴露产物根参数、`required` 参数已声明、`async invoke` 与 `async stream`。
- Rail 契约：至少实现一个生命周期钩子、`add_section` 与 `uninit` 中 `remove_section` 对称、禁止写 `ctx.prompt` / `ctx.messages`、禁止访问 `agent.rails`。
- import 期副作用：模块顶层网络/子进程/文件写入调用。
- catalog 版本一致性（传入 `catalog_path` 时）。

## 验收标准

- `success=true`、`error_count=0`、`hot_load.ok=true`，且两次热加载 notes 中均无绑定残留。
- 官方 `scripts/pr_check.py` 与 `scripts/catalog.py --check` 均通过。
- 绝不把 `SKIP`（如缺少 openjiuwen 运行时）当成「通过」。
