---
name: dependency-graph-check
description: 插件依赖图体检。当用户准备批量安装系统插件或扩展包、遇到循环依赖冲突（jiuwenswarm#16978 / #17323）、缺失依赖或同名能力冲突时使用本技能。
---

# 插件依赖图体检

## 目标

安装前离线解析插件依赖关系，找出循环依赖、自依赖、缺失依赖、同名能力冲突并给出拓扑安装顺序；所有结论必须来自 `check_dependency_graph` 工具的真实返回值。

- 核心目标：提前拦下 `jiuwenswarm#16978`（循环依赖冲突场景下选择要处理的插件仅列出一个插件）与 `#17323` 所修复的插件依赖环问题。
- 关键成功条件：`success=true` 才允许批量安装；`install_order` 给出安全安装顺序。

## 工作流

1. 收集待安装插件集合，构造 `plugins` 映射：`{"插件 id": {"depends_on": ["依赖 id"], "skills": [...], "tools": [...], "rails": [...]}}`。能力字段可选，仅用于同名冲突检测。
2. 调用 `check_dependency_graph`。
3. 按 `errors` 修复：移除 `dependency.self` 自依赖、补齐 `dependency.missing` 缺失依赖、打断 `dependency.cycle` 循环依赖；对 `capability.conflict` 同名 skill/tool/rail 逐条确认是否可接受。
4. 修复后重跑工具，直到 `success=true`，并按 `install_order` 顺序安装。

## 验收标准

- `success=true`、`error_count=0`、`cycle_count=0`，`install_order` 覆盖全部插件。
- `capability.conflict` 警告逐条确认无功能性冲突。
