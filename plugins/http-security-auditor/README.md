# HTTP 安全报文与 JWT 审计器（http-security-auditor）

面向 Web 安全排查与代码评审的离线审计插件：解析原始 **HTTP 请求/响应报文** 与 **JWT 令牌**，自动检测安全响应头缺失（HSTS / CSP / X-Frame-Options / X-Content-Type-Options）、`Set-Cookie` 缺少 `HttpOnly` / `Secure` / `SameSite`、危险 CORS 组合（`Access-Control-Allow-Origin: *` + `Access-Control-Allow-Credentials: true`）、以及 JWT `alg=none` / 缺签名 / 缺 `exp` / 敏感明文字段等常见风险。纯 Python 标准库实现，不联网、不写文件、自动脱敏敏感请求头与 `Set-Cookie` 令牌值。

## English

An offline HTTP & JWT security auditing plugin for JiuwenSwarm. Using only the Python standard library, it inspects raw HTTP requests/responses and JWT tokens for missing security headers, insecure `Set-Cookie` flags, dangerous CORS combinations, server version disclosure, and weak JWT claims—while masking sensitive credentials in its output.

## 核心能力

- **http-security-auditor（skill）**：指导智能体在收到原始 HTTP 报文或 JWT 时调用 `http_security_auditor`，基于真实检测项输出按严重度排序的修复清单。
- **http_security_auditor（tool）**：
  - 支持原始 HTTP 响应头审计（安全响应头、Cookie 属性、CORS 配置、Server/X-Powered-By 指纹暴露）；
  - 支持原始 HTTP 请求审计（URL 查询串敏感凭据、Basic Auth 明文凭据提示、Authorization/Cookie 自动脱敏）；
  - 支持 JWT Header/Payload 离线解码审计（检测 `alg=none`、缺少签名段、缺失 `exp` 声明与明文敏感字段，不回显签名段）；
  - 纯离线只读分析，零第三方依赖、不发起网络请求、不写入文件系统。

## 组件协作

```
用户粘贴原始 HTTP 报文 / JWT ──► http-security-auditor skill（审计工作流）
                                       │ 调用
                                       ▼
                                http_security_auditor tool（离线解析/脱敏/规则检测）
                                       │ 返回 score + findings + jwt_audit + markdown_report
                                       ▼
                                智能体输出修复建议与配置示例
```

## 目录结构

```
http-security-auditor/
├── manifest.json                         # 插件包清单（双语展示 + 组件声明）
├── README.md                             # 本文件：详情页正文
├── skills/
│   └── http-security-auditor/
│       └── SKILL.md                      # 技能工作流与验收标准
└── tools/
    └── http_security_auditor_tool.py     # HttpSecurityAuditorTool(Tool)
```

## 依赖与安全说明

- **运行依赖**：仅依赖 Python 3.10+ 标准库，无需外部工具或三方包。
- **安全边界**：模块 import 期无副作用；不联网、不起子进程、不写文件；输出中的 `Authorization`、`Cookie`、`X-Api-Key` 与 JWT 签名段默认脱敏处理。
