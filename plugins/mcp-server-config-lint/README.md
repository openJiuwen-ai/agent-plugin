# MCP 服务配置预检（mcp-server-config-lint）

离线预检 MCP 服务配置，找出 `mcp.servers` 为 null、重复服务名、非法传输类型、缺失 command/URL、非法 `allowed_tools` 与明文凭据，覆盖官方 `jiuwenswarm#14076` / `agent-core#3602` 记录的问题。

## English

Offline MCP config preflight for null servers, duplicate names, invalid transports, missing command/URL and plaintext credentials.

## 为什么需要它

官方 `jiuwenswarm#14076` 记录了「手动维护 YAML 删掉最后一条服务后只留下 `servers:`，PyYAML 读为 `None`，`get_mcp_servers()` 抛 `TypeError: 'NoneType' object is not iterable`」；`agent-core#3602` 记录了 `allowed_tools` 公开配置字段需求。本插件把 MCP 配置校验做成一次离线调用，不启动 MCP 子进程。

## 核心能力

- **lint_mcp_server_config（tool）**：输入 `config`（JSON 对象/JSON 字符串/受限 YAML 文本）；检查 `mcp.servers` 为 null 或非法类型、重复服务名、传输类型白名单、`stdio` 的 `command` 与非 stdio 的 `url`/`server_path`、`allowed_tools` 字符串数组、`env` 对象与明文凭据；截断时优先保留 error 并强制 `success=false`。返回 `success`、`server_count`、`truncated`、`total_findings`、`errors`、`warnings`。只读入参，不写文件、不联网，仅依赖标准库与宿主 openjiuwen 运行时。
- **mcp-config-doctor（skill）**：规定从传入配置到按 `errors[].check` 修复、复检的固定工作流与验收标准。

## 组件协作

```
MCP config.yaml / JSON ──► mcp-config-doctor skill（指导）
                              │ 调用
                              ▼
            lint_mcp_server_config tool（结构 + 凭据预检）
                              │ 结构化缺陷报告
                              ▼
        改 servers: [] / 去重 / 换环境变量 ──► success=true
```

## 目录结构

```
mcp-server-config-lint/
├── manifest.json
├── README.md
├── skills/mcp-config-doctor/SKILL.md
└── tools/lint_mcp_server_config_tool.py   # LintMcpServerConfigTool(Tool)
```

## 验收标准

- `success=true`、`error_count=0`，`server_count` 与预期一致，无明文凭据与非法传输类型。
- 官方 `scripts/validate.py --only mcp-server-config-lint --require-hot-load` 与 `scripts/catalog.py --check` 均通过。
