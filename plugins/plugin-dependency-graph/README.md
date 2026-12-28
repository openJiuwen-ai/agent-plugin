# 插件依赖图体检（plugin-dependency-graph）

离线解析插件依赖关系，找出循环依赖、自依赖、缺失依赖、同名能力冲突并给出拓扑安装顺序，覆盖官方 `jiuwenswarm#16978` / `#17323` 记录的插件依赖环与冲突检测问题。

## English

Offline dependency graph check for cycles, missing references, capability name conflicts and topological install order.

## 为什么需要它

官方 `jiuwenswarm#16978` 记录了「系统插件冲突检测：循环依赖冲突场景下，选择要处理的插件仅列出一个插件」；`#17323` / `#17322` 是专门的插件依赖环修复 PR。本插件把依赖图检查做成一次离线调用，安装前即可发现环与冲突。

## 核心能力

- **check_dependency_graph（tool）**：输入 `plugins`（`{插件 id: {"depends_on": [...], "skills": [...], "tools": [...], "rails": [...]}}`）；用 Tarjan SCC + 有界 DFS 找出所有循环依赖，检测自依赖、缺失依赖与同名 skill/tool/rail 冲突，并用 Kahn 算法给出拓扑 `install_order`。返回 `success`、`plugin_count`、`cycle_count`、`install_order`、`errors`、`warnings`。只读入参，不写文件、不联网，仅依赖标准库与宿主 openjiuwen 运行时。
- **dependency-graph-check（skill）**：规定从收集依赖映射到按 `errors[].check` 修复、按 `install_order` 安装的固定工作流与验收标准。

## 组件协作

```
插件依赖映射 ──► dependency-graph-check skill（指导）
                    │ 调用
                    ▼
        check_dependency_graph tool（SCC + 拓扑排序）
                    │ 结构化缺陷报告 + install_order
                    ▼
        打断环 / 补依赖 / 确认冲突 ──► success=true ──► 按顺序安装
```

## 目录结构

```
plugin-dependency-graph/
├── manifest.json
├── README.md
├── skills/dependency-graph-check/SKILL.md
└── tools/check_dependency_graph_tool.py   # CheckDependencyGraphTool(Tool)
```

## 验收标准

- `success=true`、`error_count=0`、`cycle_count=0`，`install_order` 覆盖全部插件。
- 官方 `scripts/validate.py --only plugin-dependency-graph --require-hot-load` 与 `scripts/catalog.py --check` 均通过。
