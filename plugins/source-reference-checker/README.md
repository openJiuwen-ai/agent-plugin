# Source Reference Checker / 原文引用核验器

> **EN**: Pure-stdlib deterministic L1–L3 source reference integrity checker for openJiuwen / JiuwenSwarm.  
> **ZH**: 面向 openJiuwen / JiuwenSwarm 的纯标准库确定性 L1–L3 原文引用完整性核验插件。

## 诚实边界与安全承诺

- `verification_scope`: `"reference_integrity"` — 仅核验引用摘录与声明位置是否与调用方传入文本一致。
- `semantic_support`: `"not_evaluated"` — 不评估摘录是否在语义上支持某条结论，**不宣称“防幻觉”或 `grounded`**。
- `source_authenticity`: `"not_verified"` — 无法认证源文本本身是否真实或未被篡改，调用方与 Agent 不得自行编造 `sources`。
- **零外部依赖 / 零副作用**：100% Python 标准库（兼容 Python 3.10+），无文件读写、无网络请求、无子进程、无模型调用。

## 核心能力

- **10 种显式状态**：`exact`、`normalized_match`、`relocated`、`located`、`ambiguous`、`mismatch`、`out_of_range`、`missing_source`、`location_only`、`unsupported`。
- **代码安全默认配置**：默认仅开启 `normalize_line_endings: true`，默认关闭 `normalize_whitespace: false` 与 `normalize_unicode_nfc: false`，v1 不提供大小写不敏感匹配。仅提供行范围（未提供列号）时，`exact` 表示指定行范围内的唯一原文子串匹配（不保证整行缩进完全一致；需核验整行缩进时应显式传入完整列范围或多行上下文）。
- **坐标双射保证**：显式列号覆盖物理行原始字符（含该行自身 `\r`/`\n`），任意返回的 `matched_location` 原样回填为 `location` 重新核验不会误报 `out_of_range`；未传列号时 `declared_location` 不虚构列号。
- **漂移重定位与首次定位分离**：有声明位置但在他处唯一命中报 `relocated`（附 `line_delta`）；未提供位置但在全源唯一命中报 `located`（`line_delta: null`）。
- **歧义与越界诚实处理**：重复摘录（含重叠子串）报 `ambiguous` 并返回截断候选列表（扫描预算截断时 `candidate_count_capped: true`）；`out_of_range` 保留主状态且 `matched_location: null`，可选附带独立 `suggestion` 修复线索。
- **6 项正交指标**：每项均显式输出 `{numerator, denominator, value, definition}`，分母为 0 时 `value: null`；`source_coverage_rate` 独立按 `source_id` 存在性统计。

## 组件协作

```text
Agent / 调用方（显式传入 sources 与 references）
   │
   ├─► Skill: source-reference-check（约束来源可信性与汇报边界）
   └─► Tool:  VerifySourceReferencesTool (verify_source_references)
                 └─► reference_engine.py（纯标准库核验引擎 + 索引缓存 + 扫描预算）
```

## 默认资源硬上限（调用方仅可收紧，不可放宽）

| 约束项 | 上限 |
| --- | --- |
| `sources` 数量 | 50 |
| `references` 数量 | 200 |
| 单源字符数 | 250,000 |
| 源总字符数 | 1,000,000 |
| 单摘录字符数 | 10,000 |
| 摘录总字符数 | 100,000 |
| 返回候选数 | 10（扫描早停上限 50） |
| 单次请求总扫描字符预算 | 20,000,000（耗尽时严禁返回假唯一 `located`/`relocated`） |

## 目录结构

```text
source-reference-checker/
├── manifest.json
├── README.md
├── tools/
│   ├── reference_engine.py
│   └── verify_source_references_tool.py
└── skills/
    └── source-reference-check/
        ├── SKILL.md
        └── references/
            └── status-and-metrics.md
```

## 快速示例（纯标准库离线调用）

在 `plugins/source-reference-checker/tools` 目录下运行（或将该目录加入 `PYTHONPATH`）：

```python
from reference_engine import verify_source_references

report = verify_source_references(
    sources=[{"id": "app.py", "text": "def f():\n    return 1\n", "format": "code"}],
    references=[
        {
            "ref_id": "R1",
            "source_id": "app.py",
            "quote": "return 1",
            "location": {"start_line": 2, "end_line": 2},
        }
    ],
)
assert report["results"][0]["status"] == "exact"
assert report["semantic_support"] == "not_evaluated"
```

## 依赖说明

- 核心引擎 `tools/reference_engine.py`：**零第三方依赖**（仅 Python 标准库，可脱离 SDK 单独导入）。
- Tool 适配器 `tools/verify_source_references_tool.py`：依赖宿主环境提供的 `openjiuwen.core.foundation.tool`（`Tool`、`ToolCard`），通过包内相对导入 `from .reference_engine import verify_source_references` 避免与其他插件同名模块冲突。
