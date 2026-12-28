---
name: encoding-hygiene
description: 配置文件编码与占位符预检。当用户准备发布或安装 Agent 插件、MCP 配置、manifest.json、.env 文件，或遇到 Windows UTF-8 BOM / UnicodeDecodeError / 占位符未替换导致的装载失败时使用本技能。
---

# 配置编码与占位符预检

## 目标

在配置文件进入官方装载器或 Hub 打包前，用一次调用把编码与占位符缺陷全部找出来，所有结论必须来自 `check_config_encoding` 工具的真实返回值。

- 核心目标：避免 `Unexpected UTF-8 BOM`、GBK 乱码、混合换行与未替换 `${VAR}` 造成的装载失败或凭据泄露。
- 关键成功条件：`success=true` 才允许发布或提交；`success=false` 时按 `errors[].check` 与 `errors[].file` 逐条修复。

## 工作流

1. 收集待检配置文件映射 `files`：`{"相对路径": "文本内容"}`；若是字节流，可用 `{"base64": "..."}` 或 `{"hex": "..."}` 形式传入。
2. 调用 `check_config_encoding`，可选传入 `allowed_env_vars`（允许保留的 `${VAR}` 变量名白名单，如 `["HOME"]`）与 `encoding`（默认 `utf-8`）。
3. 按 `errors` 修复：
   - `utf8_bom`：另存为无 BOM UTF-8（`utf-8-sig` 读取后以 `utf-8` 写回）。
   - `encoding`：按 GBK/CP936 可解码时先转码为 UTF-8，并设 `PYTHONUTF8=1` / `PYTHONIOENCODING=utf-8`。
   - `mixed_line_endings`：统一为 LF。
   - `unresolved_placeholder`：替换真实值或加入 `allowed_env_vars` 白名单（由运行时注入）。
   - `credential_literal` / `secret_literal`：改用环境变量或凭据管理，不把明文写进配置。
   - `json_syntax`：修复 JSON 语法错误（BOM 去掉后常会连带解决）。
4. 修复后重新调用工具，直到 `success=true`。

## 验收标准

- `success=true`、`error_count=0`，`warnings` 逐条确认。
- `manifest.json` 与 MCP 配置文件均无 BOM、无非法 UTF-8 字节、无混合换行、无明文凭据。
