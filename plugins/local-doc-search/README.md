# 离线本地文档检索（Local Doc Search）

在用户指定的本地目录内做纯离线 BM25 检索，返回按相关性排序的文档片段与行号；不联网、不写文件、零三方依赖。

## English

Offline BM25 search over a user-specified local folder, returning ranked snippets with line numbers. No network access, no writes, no third-party dependencies.

## 核心能力

- **纯本地只读**：仅扫描用户显式提供的绝对目录；自动跳过 `.git`、`__pycache__`、`node_modules` 等目录、符号链接以及二进制、超长（>512KB）文件，单次最多扫描 2000 个候选文件。
- **中英文混合检索**：ASCII 词项 + 中文单字/二元组分词，BM25 排序，无需分词器或向量库。
- **可核对的命中**：每条结果给出真实绝对路径、行号、相关性与上下文片段，并报告扫描文件数与命中总数。
- **失败诚实降级**：目录不存在、参数缺失、无可读文本时返回明确 `error` 或 `note`，不臆造结果。

## 组件

| 组件 | 名称 | 职责 |
| --- | --- | --- |
| Skill | `local-doc-search` | 引导用户给出绝对目录与关键词，规定按工具真实返回值呈现结果并核对验收项 |
| Tool | `SearchLocalDocsTool` (`search_local_docs`) | 递归扫描目录、分词、BM25 打分与片段提取；无参构造，只读 |

工作流：用户给出 `doc_dir` + `query` → Skill 指导调用 `search_local_docs` → Tool 返回排序后的 `results` → 按路径/行号/片段呈现。

## 典型用法

```json
{"doc_dir": "C:\\Users\\haoxu\\wiki", "query": "插件热加载", "max_results": 5}
```

可选参数：`max_results`（1-50，默认 10）、`snippet_chars`（60-1000，默认 220）、`suffixes`（扩展名白名单，如 `[".md", ".py"]`）。

## 安全边界

- 仅只读，不调用网络、不启动子进程、不写任何文件。
- `doc_dir` 必须是绝对路径，避免误扫运行目录。
- 全部通过 `docs/review-checklist.md` 可执行代码安全项与 `scripts/validate.py` L0/L1 静态校验。

## 开发参考

- 插件包规范见仓库 [docs/plugin-spec.md](../../docs/plugin-spec.md)。
