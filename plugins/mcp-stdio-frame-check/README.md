# MCP stdio 帧体检（mcp-stdio-frame-check）

对捕获的 MCP stdio 协议输出做离线体检，定位业务日志混入协议流、Windows 中文编码失败、畸形 JSON-RPC 帧、`tools/list` 分页遗漏、重复工具名与非法 `inputSchema`。

## English

Offline validator for captured MCP stdio JSON-RPC frames: contaminating log lines, encoding faults, malformed frames, pagination gaps and duplicate tool names.

## 为什么需要它

官方 `agent-core#4443` 指出「未将协议输出流与诊断日志/标准输出隔离，非 JSON-RPC 文本会直接混入协议流，导致 MCP 客户端解析 JSON-RPC 失败并断开连接」；`#4392` 与 `jiuwenswarm#16400` 记录了 Windows 下 stdio 子进程默认 GBK 输出导致 `UnicodeDecodeError`；`#4521` 记录了 `MCP list_tools` 忽略 `nextCursor` 导致后续页工具无法被发现。本插件把这几类真实问题收敛为一次离线体检，不启动子进程、不写文件、不联网。

## 核心能力

- **check_mcp_stdio_frames（tool）**：输入 `capture`（捕获的 stdout 文本或 base64/hex 字节串）、可选 `encoding` 与 `expected_tool_names`；逐行解析 newline-delimited JSON-RPC 2.0，返回 `success`、`errors`（含 `check` 类别与行号）、`stats`、`discovered_tools`、`next_cursors`、`unresolved_cursors`、`warnings`。仅依赖标准库与宿主 openjiuwen 运行时。
- **mcp-stdio-hygiene（skill）**：规定从捕获、调用工具到按错误类别修复的固定流程与验收标准。

## 组件协作

```
MCP 子进程 stdout 捕获 ──► mcp-stdio-hygiene skill（指导）
                              │ 调用
                              ▼
                  check_mcp_stdio_frames tool（离线解析）
                              │ 结构化缺陷报告
                              ▼
        按 check 修 stderr 隔离 / 编码 / 分页 ──► 重新捕获复检
```

## 目录结构

```
mcp-stdio-frame-check/
├── manifest.json
├── README.md
├── skills/mcp-stdio-hygiene/SKILL.md
└── tools/check_mcp_stdio_frames_tool.py   # CheckMcpStdioFramesTool(Tool)
```

## 验收标准

- 协议流每行都是合法 JSON-RPC 2.0 帧，无任何非协议日志行。
- 指定编码解码无 `UnicodeDecodeError`，`tools/list` 工具名唯一、`inputSchema` 为 object Schema。
- `unresolved_cursors` 为空且 `expected_tool_names` 全部出现在 `discovered_tools` 中。
- 官方 `scripts/validate.py --only mcp-stdio-frame-check --require-hot-load` 与 `scripts/catalog.py --check` 均通过。
