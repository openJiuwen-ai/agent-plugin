# 发布包预检（publish-pack-preflight）

在 Hub 发布前按调用方提供的文件清单预演 ZIP 体积、单文件压缩比、路径安全与密钥/生成产物排除，避免 CLI 打包成功却被市场校验器拒收。

## English

Preflight ZIP size, compression ratio, path safety and secret-file exclusion from a caller-supplied file manifest before Hub publishing.

## 为什么需要它

官方 `skillhub#346` 记录了「CLI 打包静态应用成功且无警告，市场校验器因单文件压缩比超过 50:1 拒收」；`#355` / `#208` / `#350` 记录了二次打包被旧 ZIP 拦截、生成产物未排除与点文件丢失问题；`docs/plugin-spec.md` §7 规定「zip ≤50MB，密钥类文件在打包与 Hub 侧双重排除」。本插件把这些规则做成一次离线预演。

## 核心能力

- **check_publish_pack（tool）**：输入 `files`（`{相对路径: 文本内容 或 {"base64"/"hex": ...}}`）与可选 `max_zip_bytes` / `max_compression_ratio`；用标准库 `zipfile` + `zlib` 计算预计 ZIP 体积与单文件压缩比，检查路径穿越/深度/重复、黑名单目录与密钥/生成产物文件、文件内容中的私钥/云厂商凭据字面量；返回 `success`、`projected_zip_bytes`、`total_bytes`、`errors`。只读入参、不读写宿主文件系统、不联网，仅依赖标准库与宿主 openjiuwen 运行时。
- **publish-pack-check（skill）**：规定从收集清单到按 `errors[].check` 修复、复检再发布的工作流与验收标准。

## 组件协作

```
待打包文件清单 ──► publish-pack-check skill（指导）
                      │ 调用
                      ▼
          check_publish_pack tool（ZIP 预演 + 合规检查）
                      │ 结构化缺陷报告
                      ▼
        去黑名单/降压缩比/删凭据 ──► success=true ──► scripts/publish.py
```

## 目录结构

```
publish-pack-preflight/
├── manifest.json
├── README.md
├── skills/publish-pack-check/SKILL.md
└── tools/check_publish_pack_tool.py   # CheckPublishPackTool(Tool)
```

## 验收标准

- `success=true`、`error_count=0`、`projected_zip_bytes <= max_zip_bytes`。
- 清单中无路径穿越、无黑名单目录/密钥类文件、无超比压缩文件。
- 官方 `scripts/validate.py --only publish-pack-preflight --require-hot-load` 与 `scripts/catalog.py --check` 均通过。
