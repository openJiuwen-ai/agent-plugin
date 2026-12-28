---
name: rail-lifecycle
description: Rail 生命周期契约审计。当用户编写或审查 JiuwenSwarm DeepAgentRail、遇到提示词段跨会话泄漏、热加载零钩子拒绝、回调异常被静默吞掉或 run 事件日志缺少 AFTER_INVOKE 时使用本技能。
---

# Rail 生命周期契约审计

## 目标

在 Rail 进入官方 L2 热加载或合入前，离线找出违反 `docs/plugin-spec.md` §5 与 `docs/review-checklist.md` 第 5 条的缺陷；所有结论必须来自 `audit_rail_source` 工具的真实返回值。

- 核心目标：防止 `agent-core#3002`（`before_invoke` 抛 AbortError 导致 `AFTER_INVOKE` 永不触发、Rail 状态泄漏）、`#2455`（热重配丢失 `PromptSection`）、`#3858`（`uninit` 阻塞 15 秒）等真实问题。
- 关键成功条件：`success=true` 才允许提交；`errors` 逐条修复，`warnings` 逐条确认。

## 工作流

1. 准备 Rail 模块的 Python 源码文本 `source`；可选准备捕获的事件日志 `event_log`（JSON 事件数组或 JSON 字符串）。
2. 调用 `audit_rail_source`。
3. 按 `errors` 修复：补充至少一个生命周期钩子、去掉 `__init__` 必填参数、在 `uninit` 中对每个 `add_section` 名称调用 `remove_section`、改用 `PromptSection` 而非直写 `ctx.prompt` / `ctx.messages`、移除 `agent.rails` 访问、改用 `get_workspace()` 而非 `cwd()` 或包内路径写。
4. 对 `rail.swallowed_exception` 与事件日志警告逐条确认；修复后重跑工具直到 `success=true`。

## 验收标准

- `success=true`、`error_count=0`。
- `summary.hooks` 非空，`summary.sections_added` 全部出现在 `summary.sections_removed` 中，事件日志无 `AFTER_INVOKE` 缺失或回调静默异常。
