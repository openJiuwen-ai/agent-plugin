# 论文技术谱系 · Paper Graph

按技术挑战和方法整理一组论文，核对前后两篇论文的引文和年份，生成带技术谱系图的研究报告。

Trace how research methods developed across papers and export a Markdown report with Mermaid graphs and checked quotations.

## 工作流

研究主题或已有论文集 → 按挑战和方法归类 → 引文与年份核查 → Markdown / Mermaid

## 使用

本地安装时，将完整的 `paper-graph/` 插件目录复制到 `~/.jiuwenswarm/agent/workspace/plugins/plugin_packages/local/`。启用后可输入：“从这批论文梳理长上下文方法的演进，保存到 lineage.md。”

Install and enable the plugin in JiuwenSwarm. Example: “Trace long-context methods across these papers and save the report to lineage.md.”

运行说明见 [SKILL.md](./skills/paper-graph/SKILL.md)。

Live search uses Semantic Scholar (`S2_API_KEY`), with optional DeepXiv fallback. With prepared `parsed_query.json`, `seed.json` and `papers.json`, start at classification. The host model supplies classification and audit judgments.

Install the skill dependencies in the Python environment used by the agent. From the plugin directory:

```sh
python -m pip install -r skills/paper-graph/requirements.txt
```

## 包内容

- [manifest.json](./manifest.json) — 插件信息与技能入口。
- [skills/paper-graph/](./skills/paper-graph/) — 工作流及配套资源。

Adapted from [EvoScientist/EvoSkills, paper-graph 0.1.3](https://github.com/EvoScientist/EvoSkills/tree/3b675e74ec224737fbdb7567bcd3f916418cc805/skills/paper-graph). Copyright 2026 EvoScientist. [Apache-2.0](./LICENSE).
