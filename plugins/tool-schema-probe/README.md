# 工具 Schema 体检（tool-schema-probe）

离线校验工具 JSON Schema 与样例入参，找出 union 类型折叠、typed `additionalProperties` 静默丢字段、enum 绕过与非法 Schema 等真实缺陷，覆盖官方 `agent-core#4507` / `#4528` / `#3209` 记录的问题。

## English

Probe tool JSON Schema and sample payloads for union collapse, typed additionalProperties key drops, enum bypass and invalid schemas.

## 为什么需要它

官方 `agent-core#4507` 记录了「`@tool` 将 `int | str | None` 误判为 object，导致合法参数校验失败」；`#4528` 记录了「顶层 `additionalProperties` 为 `{"type":"number"}` 时，通过 JSON Schema 校验的数值字段在 `MCPTool.invoke` 内部被删除」；`#3209` 记录了 enum 绕过路径。本插件把这些契约检查做成一次离线调用。

## 核心能力

- **probe_tool_schema（tool）**：输入 `schema`（JSON Schema 对象或 JSON 字符串）、可选 `samples`（样例入参数组）与 `python_source`（`@tool` 标注的 Python 源码文本）；检测非 object 根、非法类型、禁用产物根参数、`required` 漂移、`enum` 绕过、union 折叠与 typed `additionalProperties` 静默丢字段，以及 PEP 604 union 注解风险；返回 `success`、`stats`、`errors`、`warnings`。纯标准库 + 宿主 openjiuwen，只读入参、不写文件、不联网。
- **tool-schema-contract（skill）**：规定从准备 Schema/样例到按 `errors[].check` 修复、复检的固定工作流与验收标准。

## 组件协作

```
工具 Schema + 样例入参 ──► tool-schema-contract skill（指导）
                              │ 调用
                              ▼
                  probe_tool_schema tool（离线体检）
                              │ 结构化缺陷报告
                              ▼
        修 Schema / 改注解 / 补样例 ──► success=true
```

## 目录结构

```
tool-schema-probe/
├── manifest.json
├── README.md
├── skills/tool-schema-contract/SKILL.md
└── tools/probe_tool_schema_tool.py   # ProbeToolSchemaTool(Tool)
```

## 验收标准

- `success=true`、`error_count=0`，`stats.checked_samples` 与传入样例数一致。
- 官方 `scripts/validate.py --only tool-schema-probe --require-hot-load` 与 `scripts/catalog.py --check` 均通过。
