---
name: publish-pack-check
description: 发布包打包预检。当用户准备把 Skill/Plugin/MCP 资产发布到 Hub、遇到包被市场拒收（压缩比过高、超 50MB、含密钥文件或生成产物）时使用本技能。
---

# 发布包打包预检

## 目标

在真正打包与上传前，用调用方提供的文件清单预演 ZIP 体积与合规检查；所有结论必须来自 `check_publish_pack` 工具的真实返回值。

- 核心目标：提前拦下单文件压缩比 >50:1、ZIP >50MB、路径穿越、黑名单目录/生成产物与密钥类文件。
- 关键成功条件：`success=true` 才允许执行官方 `scripts/publish.py` 或 Hub 上传。

## 工作流

1. 收集待打包文件清单 `files`：`{"相对路径": "文本内容"}`；二进制内容用 `{"base64": "..."}` 或 `{"hex": "..."}`。
2. 调用 `check_publish_pack`，按需设置 `max_zip_bytes`（默认 50MB）与 `max_compression_ratio`（默认 50）。
3. 按 `errors[].check` 修复：
   - `compression_ratio`：移除大段重复填充、压缩后的二进制资产或改用外部引用。
   - `zip_budget`：压缩静态资源、剔除未使用素材或拆包。
   - `path.excluded` / `path.duplicate`：移出 `__pycache__`、`.env`、`tests`、`.pyc`、密钥文件，并统一路径分隔符。
   - `secret_content`：移除私钥/云厂商凭据字面量，改用环境变量。
4. 修复后重跑工具，直到 `success=true`，再执行官方 `scripts/catalog.py --check` 与 `scripts/publish.py`。

## 验收标准

- `success=true`、`error_count=0`、`projected_zip_bytes <= max_zip_bytes`。
- 清单中无黑名单目录、无 `.env` / `.pyc` / 密钥类文件、无路径穿越或重复路径。
