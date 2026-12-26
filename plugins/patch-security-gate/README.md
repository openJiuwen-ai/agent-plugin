# 安全补丁门禁守卫（Patch Security Gate）

面向漏洞修复与 PR 审查场景的离线补丁安全门禁插件：通过 **Skill + 2 Tools + Rail** 协同，拦截新增漏洞模式、硬编码密钥与测试阉割，并在交付前自动提醒完成门禁复验。

> Offline unified-diff security gate for vulnerability fixes and PR reviews: catches newly introduced CWE patterns, hardcoded secrets, and test tampering with deterministic stdlib tools and a lifecycle Rail.

## 核心能力

1. **补丁安全门禁审计（`audit_patch_diff`）**：离线解析标准 unified diff，区分删除行（`-`）与新增行（`+`），识别新引入的 CWE 风险（命令注入 `CWE-78`、动态执行 `CWE-94`、不安全反序列化 `CWE-502`、禁用 TLS 校验 `CWE-295`、SQL 拼接 `CWE-89`、过宽权限 `CWE-732`）、硬编码密钥（自动脱敏打码）、路径穿越、敏感攻击面改动及范围膨胀，并记录旧风险移除带来的安全正向改进。
2. **测试阉割与目标覆盖核验（`check_test_tampering`）**：专查测试文件中的断言净减少、新增 `skip`/`xfail`、整函数删用例与恒真断言占位符，并可对照 `expected_files` 核验补丁是否真正覆盖目标文件。
3. **生命周期自动守卫（`PatchSecurityRail`）**：通过 `after_tool_call` 与 `before_model_call` 追踪会话中的未审计 diff 与未清零 `BLOCK` 裁决，在模型交付前通过 `PromptSection` 自动注入提醒，并在 `uninit` 时清理，避免跨会话泄漏。
4. **零外部依赖、纯只读**：仅使用 Python 标准库，不发起网络请求、不起子进程、不写本地文件，适合所有 JiuwenSwarm 开发者即装即用。

## 组件协作

```text
用户提交/生成 git diff
        │
        ▼
[PatchSecurityRail] ──(检测到未审计 diff / 未清零 BLOCK)──▶ 注入 PromptSection 提醒
        │
        ▼
[patch-security-gate Skill] 指导闭环工作流
        ├──▶ [AuditPatchDiffTool]       输出 PASS / WARN / BLOCK + CWE 证据
        └──▶ [CheckTestTamperingTool]   核验断言完整性、skip 标记与目标文件覆盖
        │
        ▼
清零 BLOCK 项 ──▶ 输出结构化《补丁安全放行单》
```

## 目录结构

```text
patch-security-gate/
├── manifest.json
├── README.md
├── skills/
│   └── patch-security-gate/
│       └── SKILL.md
├── tools/
│   ├── audit_patch_diff_tool.py
│   └── check_test_tampering_tool.py
└── rails/
    └── patch_security_rail.py
```
