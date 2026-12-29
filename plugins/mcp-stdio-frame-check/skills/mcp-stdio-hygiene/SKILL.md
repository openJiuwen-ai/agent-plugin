---
name: mcp-stdio-hygiene
description: MCP stdio 协议输出流体检。当用户排查 MCP 服务连接失败、JSON-RPC 解析错误、Windows 中文乱码 / UnicodeDecodeError、工具列表不全或重复工具名时使用本技能。
---

# MCP stdio 协议流体检

## 目标

根据捕获的 MCP stdio 输出定位协议污染与编码问题，所有结论必须来自 `check_mcp_stdio_frames` 工具的真实返回值。

- 核心目标：区分「业务日志进了 stdout」与「协议帧本身畸形」，并核对 `tools/list` 分页是否完整。
- 关键成功条件：`success=true` 才视为协议流干净；`errors[].check` 指明缺陷类别与行号。

## 工作流

1. 通过外部手段捕获 MCP 子进程的 stdout（本工具不启动子进程、不写文件、不联网）；如为原始字节，把捕获内容按 base64 或 hex 编码传入 `capture`，并设置 `encoding`（`utf-8` / `utf-8-sig` / `gbk` / `latin-1`）。
2. 调用 `check_mcp_stdio_frames`，可选传 `expected_tool_names` 核对分页完整性。
3. 按 `errors` 修复：
   - `frame.contamination`：诊断日志必须改走 stderr；禁止 `print()` 到 stdout，stdout 只允许输出 newline-delimited JSON-RPC 帧。
   - `encoding`：Windows 下设置 `PYTHONUTF8=1`、`PYTHONIOENCODING=utf-8`，或统一用 `utf-8` 编码输出。
   - `pagination.next_cursor` / `pagination.missing_tools`：继续以 `cursor` 请求后续 `tools/list` 页，直到无 `nextCursor`。
   - `tools.duplicate` / `tools.inputSchema`：修正重复工具名与 object 类型 `inputSchema`。
4. 修复后重新捕获并重跑体检，直到 `success=true`。

## 验收标准

- 协议流每行都是合法 JSON-RPC 2.0 帧，无非协议日志混入。
- 解码无 `UnicodeDecodeError`，`tools/list` 工具名唯一且 `inputSchema` 合法。
- `unresolved_cursors` 为空且 `expected_tool_names` 全部出现在 `discovered_tools` 中。
