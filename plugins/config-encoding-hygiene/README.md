# 配置编码体检（config-encoding-hygiene）

对 Agent 插件、MCP 配置、`manifest.json`、`.env` 等文件做编码与占位符预检，找出 UTF-8 BOM、GBK 乱码、混合换行、未替换占位符与凭据形态字面量，避免 Windows 下装载失败或明文凭据泄露。

## English

Preflight UTF-8 BOM, GBK decode failures, mixed line endings, unresolved placeholders and credential literals in Agent/MCP config files.

## 为什么需要它

官方 `agent-core#4394` 与 `skillhub#400` / `#404` 记录了 `load_manifest` / `load_mcp_config` 拒绝带 UTF-8 BOM 的 JSON（Windows 编辑器默认写入）；`jiuwenswarm#5689` 记录了 `.env` 示例占位符流入真实配置的问题。本插件把这几类编码与占位符缺陷做成一次离线预检。

## 核心能力

- **check_config_encoding（tool）**：输入 `files`（`{相对路径: 文本内容 或 {"base64"/"hex": ...}}`）、可选 `allowed_env_vars` 与 `encoding`；检查 UTF-8 BOM、非法 UTF-8（并提示 GBK 可解码）、混合换行、未替换 `${VAR}` / `{{VAR}}`、示例占位符、凭据形态字面量、私钥/云厂商 key 与 JSON 语法。只读入参、不读宿主机文件与环境变量、不写文件、不联网，仅依赖标准库与宿主 openjiuwen 运行时。
- **encoding-hygiene（skill）**：规定从收集文件到按 `errors[].check` 修复、复检的固定流程与验收标准。

## 组件协作

```
配置文件集合 ──► encoding-hygiene skill（指导）
                    │ 调用
                    ▼
        check_config_encoding tool（离线预检）
                    │ 结构化缺陷报告
                    ▼
        去 BOM / 转 UTF-8 / 统一 LF / 换环境变量 ──► 复检 success=true
```

## 目录结构

```
config-encoding-hygiene/
├── manifest.json
├── README.md
├── skills/encoding-hygiene/SKILL.md
└── tools/check_config_encoding_tool.py   # CheckConfigEncodingTool(Tool)
```

## 验收标准

- `success=true`、`error_count=0`；`manifest.json` 与 MCP 配置无 BOM、无非法 UTF-8、无混合换行、无明文凭据。
- 官方 `scripts/validate.py --only config-encoding-hygiene --require-hot-load` 与 `scripts/catalog.py --check` 均通过。
