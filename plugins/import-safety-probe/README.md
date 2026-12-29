# 导入安全体检（import-safety-probe）

离线审计 Agent 插件 `tools/` 与 `rails/` 模块顶层代码，找出 import 期副作用、未声明三方依赖与缺失降级，避免装载期崩溃；落实官方 `docs/review-checklist.md` 第 1、4 条。

## English

AST audit of plugin top-level code for import-time side effects, undeclared third-party imports and missing graceful degradation.

## 为什么需要它

官方 `docs/review-checklist.md` 规定「import 期无副作用：模块顶层不发起网络请求、不起子进程、不写文件系统」与「依赖声明：三方库必须在 PR 描述声明、README 标注，且运行时按依赖缺失 → `success=false` 降级」，但 `scripts/validate.py` 的 L0/L1 不自动检查这两条，仅靠人工复核容易漏过。`agent-core#4443` 等 issue 中也多次出现模块顶层打印/联网污染协议流的问题。本插件把这两条规则做成一次离线 AST 审计。

## 核心能力

- **import_safety_probe（tool）**：输入 `sources`（`{模块名: Python 源码文本}`）与可选 `allowed_deps`（已声明三方依赖白名单）；只扫描模块顶层立即执行的表达式（跳过函数体/方法体/lambda 体），检查 `open` / 网络 / 子进程 / `Path.cwd()` / `exec` 等副作用调用，以及未在 `try/except ImportError` 保护内且未列入白名单的三方导入；截断时 `success=false` 并给出 `dropped_count`。返回 `success`、`summary`、`truncated`、`dropped_count`、`errors`、`warnings`。只读入参，不执行被测代码、不写文件、不联网，仅依赖标准库与宿主 openjiuwen 运行时。
- **import-hygiene（skill）**：规定从收集源码到按 `errors[].check` 修复、复检的固定工作流与验收标准。

## 组件协作

```
插件模块源码 ──► import-hygiene skill（指导）
                    │ 调用
                    ▼
        import_safety_probe tool（AST 导入审计）
                    │ 结构化缺陷报告
                    ▼
        移副作用入方法 / 声明并降级依赖 ──► success=true
```

## 目录结构

```
import-safety-probe/
├── manifest.json
├── README.md
├── skills/import-hygiene/SKILL.md
└── tools/import_safety_probe_tool.py   # ImportSafetyProbeTool(Tool)
```

## 验收标准

- `success=true`、`error_count=0`；每个模块 `side_effect_calls == 0`，三方依赖全部声明或 `ImportError` 降级。
- 官方 `scripts/validate.py --only import-safety-probe --require-hot-load` 与 `scripts/catalog.py --check` 均通过。
