# 工具载荷 JSON 守卫（tool-payload-json-guard）

离线体检工具调用参数与返回载荷的 JSON 可序列化性，找出 `set`、`bytes`、NaN/Infinity、自定义对象与 Schema 类型漂移，覆盖官方 `jiuwenswarm#16035` / `#16581` 记录的问题。

## English

Check tool call payloads for JSON-serializability and schema drift, flagging sets, bytes, NaN/Inf and custom objects.

## 为什么需要它

官方 `jiuwenswarm#16035` 记录了「订阅 `tool.call` 事件，只把 input 的 arguments 改写为一个 JSON 序列化不了的 Python set 对象」；`#16581` 记录了「`send_file_to_user` 参数 schema 只允许 string，与工具描述不一致」。本插件把载荷体检做成一次离线调用，不执行被测代码。

## 核心能力

- **check_tool_payload（tool）**：输入 `payload`（Python 表达式或 JSON 字符串）、可选 `format`（auto/python/json）与 `schema`（工具 `input_params`）；JSON 模式用严格解析器拒绝 NaN/Infinity 并按 Schema 递归校验类型与必填项，Python 表达式模式用 AST 检测 `set` / `bytes` / NaN / 自定义构造器（不执行代码）；返回 `success`、`mode`、`errors`、`warnings`。只读入参，不写文件、不联网，仅依赖标准库与宿主 openjiuwen 运行时。
- **tool-payload-hygiene（skill）**：规定从取得载荷到按 `errors[].check` 修复、复检的固定工作流与验收标准。

## 组件协作

```
工具调用载荷 ──► tool-payload-hygiene skill（指导）
                    │ 调用
                    ▼
        check_tool_payload tool（AST / 严格 JSON + Schema）
                    │ 结构化缺陷报告
                    ▼
        去 set/bytes/NaN / 改参数 ──► success=true
```

## 目录结构

```
tool-payload-json-guard/
├── manifest.json
├── README.md
├── skills/tool-payload-hygiene/SKILL.md
└── tools/check_tool_payload_tool.py   # CheckToolPayloadTool(Tool)
```

## 验收标准

- `success=true`、`error_count=0`，载荷中无 set/bytes/NaN/Infinity/自定义对象且符合 Schema。
- 官方 `scripts/validate.py --only tool-payload-json-guard --require-hot-load` 与 `scripts/catalog.py --check` 均通过。
