# Rail 契约审计（rail-contract-audit）

离线审计 JiuwenSwarm `DeepAgentRail` 源码与事件日志，找出零钩子、提示词段跨会话泄漏、路径越界、静默吞异常与 `AFTER_INVOKE` 缺失，覆盖官方 `agent-core#3002`（`before_invoke` 抛异常导致 `AFTER_INVOKE` 永不触发、Rail 锁与提示词段泄漏）与 `#2455`（热重配丢失 `PromptSection`）记录的问题；`uninit` 阻塞类运行时问题需配合真实事件日志与超时探针另行验证，不在本离线 AST 审计范围内。

## English

Audit Rail source and event logs for missing hooks, PromptSection leaks, path violations and swallowed exceptions.

## 为什么需要它

官方 `docs/plugin-spec.md` §5 与 `docs/review-checklist.md` 第 5 条要求 Rail 无参构造、至少一个生命周期钩子、`add_section` 与 `uninit` 中 `remove_section` 对称、禁止直写 `ctx.prompt` / `ctx.messages` 与 `agent.rails`；但官方 L0/L1 校验不检查这些约束，L2 热加载在 CI 中默认未启用。`agent-core#3002` 记录了 `before_invoke` 抛异常导致 `AFTER_INVOKE` 永不触发、Rail 锁与提示词段泄漏；`#2455` 记录了热重配丢失 `PromptSection`。本插件把这些检查做成一次离线审计。

## 核心能力

- **audit_rail_source（tool）**：输入 `source`（Rail 模块 Python 源码）与可选 `event_log`（JSON 事件数组或字符串）；基于 AST 检查无参构造、8 个生命周期钩子、`PromptSection` 注入与 `uninit` 清理对称性、`ctx.prompt`/`ctx.messages` 直写、`agent.rails` 隔离、禁止根目录变量、`cwd()` / `__file__` 包内路径写、静默吞异常；事件日志模式核对 `AFTER_INVOKE` 缺失与回调异常；返回 `success`、`summary`、`errors`、`warnings`、`truncated`。只读入参，不写文件、不联网，仅依赖标准库与宿主 openjiuwen 运行时。
- **rail-lifecycle（skill）**：规定从准备源码/事件日志到按 `errors[].check` 修复、复检的固定工作流与验收标准。

## 组件协作

```
Rail 源码 + 事件日志 ──► rail-lifecycle skill（指导）
                            │ 调用
                            ▼
              audit_rail_source tool（AST 契约审计）
                            │ 结构化缺陷报告
                            ▼
        补钩子 / 对称清理 / 去直写 ──► success=true
```

## 目录结构

```
rail-contract-audit/
├── manifest.json
├── README.md
├── skills/rail-lifecycle/SKILL.md
└── tools/audit_rail_source_tool.py   # AuditRailSourceTool(Tool)
```

## 验收标准

- `success=true`、`error_count=0`；`summary.hooks` 非空且 `summary.sections_added ⊆ summary.sections_removed`。
- 官方 `scripts/validate.py --only rail-contract-audit --require-hot-load` 与 `scripts/catalog.py --check` 均通过。
