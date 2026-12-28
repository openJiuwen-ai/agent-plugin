---
name: mcp-config-doctor
description: MCP 服务配置预检。当用户手动维护 config.yaml 的 mcp.servers、遇到 get_mcp_servers() 报 NoneType 不可迭代、重复服务名、非法传输类型或明文凭据时使用本技能。
---

# MCP 服务配置预检

## 目标

在 MCP 配置被 `get_mcp_servers()` 读取或启动子进程前，离线找出结构错误与凭据风险；所有结论必须来自 `lint_mcp_server_config` 工具的真实返回值。

- 核心目标：拦下 `jiuwenswarm#14076`（`mcp:\n  servers:` 留空被 PyYAML 读为 None，导致 `get_mcp_servers()` 抛 TypeError）与 `agent-core#3602`（`allowed_tools` 配置校验）。
- 关键成功条件：`success=true` 才允许保存配置或启动 MCP 服务。

## 工作流

1. 传入 `config`（JSON 对象、JSON 字符串或受限 YAML 文本）。
2. 调用 `lint_mcp_server_config`。
3. 按 `errors[].check` 修复：`mcp.servers_null` 改为 `servers: []`；`mcp.duplicate_name` 去重；`mcp.invalid_transport` 改为 `stdio` / `streamable-http` / `sse` / `http` / `websocket`；`mcp.missing_command` / `mcp.missing_url` 补齐；`mcp.invalid_allowed_tools` 改为字符串数组；`mcp.plaintext_secret` 改用 `${VAR}` 环境变量引用。
4. 修复后重跑工具，直到 `success=true`。

## 验收标准

- `success=true`、`error_count=0`，`server_count` 与预期服务数一致，无明文凭据与非法传输类型。
