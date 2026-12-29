# 热加载预演（hot-load-rehearsal）

插件提交 PR 前的热加载预演与规范体检工具。复现 JiuwenSwarm 官方 canonical 热加载链，两次加载检测绑定残留，并补上官方 L0/L1 门禁未覆盖的契约检查，让插件作者在本地就能发现会被 CI 或 reviewer 拦下的问题。

## English

Hot-load rehearsal and contract pre-check for JiuwenSwarm plugin packages. Reproduces the official canonical hot-load chain twice to catch import failures and binding residue, plus static checks that the official L0/L1 gate does not automate.

## 为什么需要它

官方 `agent-plugin` 仓的 PR 质量门禁运行 L0/L1 校验、catalog 一致性、密钥扫描与单元测试，但 L2 热加载作业由仓库变量 `ENABLE_HOT_LOAD` 控制且默认未启用（`.github/workflows/pr-quality.yml`、`scripts/pr_check.py` 明确注明「L2 热加载不在本门禁内」）。因此以下三类真实缺陷会直接流到人工评审：

- 导入路径、继承链、无参构造错误，以及重复加载后的 `Tool already bound` 残留（`agent-core#3673`）。
- `ToolCard` 动态构造、Schema 细节、`required` 引用未声明参数——官方 L1 只做字面量浅检（`scripts/validate.py` `_check_tool_card`）。
- `Rail` 实现零个钩子、`add_section` 未在 `uninit` 中 `remove_section`、import 期副作用——官方 `docs/review-checklist.md` 第 1、5 条目前仅靠人工复核。

本插件把这些检查做成一次可复现的本地调用，`success=false` 即视为不应提 PR。

## 核心能力

- **hot_load_rehearse（tool）**：输入 `plugin_dir`（可选 `catalog_path`），在隔离子进程中按官方 `openjiuwen.extensions.harness.<pkg>` 命名空间连续加载两次，返回 `success`、`errors`、`warnings`、`hot_load` 明细。仅依赖标准库与宿主 openjiuwen 运行时，不写文件、不联网（子进程以 `-B` 启动且 `sys.dont_write_bytecode=True`）；子进程仅透传白名单环境变量（`PATH`、`PYTHONPATH`、`HOME`、`SYSTEMROOT`、`USERPROFILE`、`TEMP`、`TMP`、`APPDATA`、`LOCALAPPDATA`、`PATHEXT`）并强制 UTF-8（`PYTHONUTF8=1`、`PYTHONIOENCODING=utf-8`），不会把宿主其余环境变量传给被检查插件，请只检查可信来源的包。
- **hot-load-drill（skill）**：给出从调用工具、按 `errors[].check` 修复到运行官方 `scripts/pr_check.py` 的固定工作流与验收标准。

## 组件协作

```
插件作者 ──► hot-load-drill skill（工作流指导）
                  │ 调用
                  ▼
        hot_load_rehearse tool（只读检查 + 两次热加载预演）
                  │ 结构化缺陷报告
                  ▼
        修复 errors ──► success=true ──► 官方 pr_check.py ──► 提 PR
```

## 目录结构

```
hot-load-rehearsal/
├── manifest.json                       # 插件包清单
├── README.md                           # 本文件
├── skills/
│   └── hot-load-drill/
│       └── SKILL.md                    # 预演流程与验收标准
└── tools/
    └── hot_load_rehearse_tool.py       # HotLoadRehearseTool(Tool)
```

## 验收标准

- 工具返回 `success=true`、`error_count=0`、`hot_load.ok=true`，且两次加载无绑定残留。
- 官方 `python scripts/pr_check.py` 与 `python scripts/catalog.py --check` 通过；具备 openjiuwen 环境时 `python scripts/validate.py --require-hot-load` 通过。
