---
name: import-hygiene
description: 插件导入卫生审计。当用户编写或审查 Agent 插件的 tools/ 与 rails/ Python 模块、遇到依赖缺失导致装载崩溃、或怀疑模块顶层存在网络/文件写入/子进程副作用时使用本技能。
---

# 导入卫生审计

## 目标

在插件进入官方 L0/L1 校验或人工审查前，用离线 AST 找出 import 期副作用与未声明三方依赖；所有结论必须来自 `import_safety_probe` 工具的真实返回值。

- 核心目标：落实官方 `docs/review-checklist.md` 第 1 条「import 期无副作用」与第 4 条「依赖声明 + 依赖缺失优雅降级」。
- 关键成功条件：`success=true` 才允许提交 PR；`errors` 逐条修复，`warnings` 逐条确认。

## 工作流

1. 收集待检模块源码映射 `sources`（`{"tools/xxx_tool.py": "源码文本", ...}`）与 `allowed_deps`（已在 README / PR 描述中声明的三方依赖根模块名）。
2. 调用 `import_safety_probe`。
3. 按 `errors` 修复：
   - `import.side_effect`：把 `open` / 网络请求 / `subprocess` / `Path.cwd()` 等移入 `__init__` / `init()` / `invoke()`，模块顶层只保留 import、常量与纯计算。
   - `import.unguarded_third_party`：在 PR 描述与 README 声明该依赖，并用 `try: import ... except ImportError:` 包裹，在 `invoke()` 中返回 `{"success": False, "error": "缺少依赖 ..."}`。
4. 修复后重跑工具，直到 `success=true`。

## 验收标准

- `success=true`、`error_count=0`；`summary` 中每个模块的 `side_effect_calls == 0`、`third_party` 全部在 `allowed_deps` 或 `try/except ImportError` 保护内。
