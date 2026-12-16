# SARIF 与 Semgrep 安全报告分析器（sarif-security-analyzer）

面向静态应用安全测试（SAST）工作流的轻量级只读分析插件：离线解析 **SARIF v2.1.0**（CodeQL / Semgrep / Bandit / Trivy 等通用格式）与 **Semgrep JSON** 扫描报告，自动完成跨规则去重、CWE 提取、严重度归一化与修复优先级 Markdown 报告生成。纯 Python 标准库实现，零第三方依赖、不联网、不写文件。

## English

A lightweight, read-only SAST triage plugin for JiuwenSwarm. It parses **SARIF v2.1.0** (CodeQL, Semgrep, Bandit, Trivy, etc.) and **Semgrep JSON** reports completely offline using only the Python standard library—deduplicating findings by `(rule_id, file, start_line)`, extracting CWE tags, normalizing severities, and generating a prioritized Markdown remediation report.

## 核心能力

- **sarif-security-analyzer（skill）**：在用户提供 SARIF / Semgrep 报告文本或文件路径时，引导智能体调用工具完成标准化分诊，并基于真实字段给出修复优先级与复核建议。
- **sarif_analyzer（tool）**：
  - 自动识别 SARIF v2.1.0（`runs[].results[]` + `tool.driver.rules[]` 元数据）与 Semgrep JSON（`results[]`）；
  - 按 `(rule_id, file, start_line)` 稳定去重，返回去重前后计数；
  - 归一化严重度为 `critical` / `high` / `medium` / `low` / `info`，支持 `min_severity` 过滤与 `max_findings` 上限控制；
  - 读取文件时强制校验普通文件与 10MB 体积上限，纯只读、无网络请求、无子进程调用。

## 组件协作

```
用户提供 SARIF/Semgrep 报告 ──► sarif-security-analyzer skill（分诊工作流）
                                      │ 调用
                                      ▼
                               sarif_analyzer tool（离线解析/去重/CWE 聚合）
                                      │ 返回 summary + findings + markdown_report
                                      ▼
                               智能体输出修复优先级清单与复核建议
```

## 目录结构

```
sarif-security-analyzer/
├── manifest.json                         # 插件包清单（双语展示 + 组件声明）
├── README.md                             # 本文件：详情页正文
├── skills/
│   └── sarif-security-analyzer/
│       └── SKILL.md                      # 技能工作流与验收标准
└── tools/
    └── sarif_analyzer_tool.py            # SarifAnalyzerTool(Tool)
```

## 依赖与安全说明

- **运行依赖**：仅依赖 Python 3.10+ 标准库，无需安装外部 CLI 或第三方包。
- **安全边界**：模块 import 期无副作用；不发起网络请求、不起子进程、不写入本地文件系统；文件读取限制为普通文件且不超过 10MB。
