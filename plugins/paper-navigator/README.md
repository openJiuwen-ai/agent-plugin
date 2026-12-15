# 学术论文检索与筛选 · Paper Navigator

按题名或研究问题检索论文，依据纳入条件逐篇筛选，给出支持引文、论文标识以及尚未覆盖的方向。

Find a known paper or build a shortlist using search criteria, citation traversal and per-paper evidence.

## 工作流

题名、标识或研究问题 → 检索与去重 → 按条件核查 → 论文卡片或候选清单

## 使用

本地安装时，将完整的 `paper-navigator/` 插件目录复制到 `~/.jiuwenswarm/agent/workspace/plugins/plugin_packages/local/`。启用后可输入：“找出对比长上下文检索方法的论文，列出每篇满足条件的证据。”

Install and enable the plugin in JiuwenSwarm. Example: “Find papers comparing long-context retrieval methods and quote evidence for each inclusion criterion.”

运行说明见 [SKILL.md](./skills/paper-navigator/SKILL.md)。

Semantic Scholar search, citation traversal and snippets use `S2_API_KEY`. DeepXiv arXiv search needs `DEEPXIV_API_TOKEN` or `DEEPXIV_TOKEN`. The skill documents optional credentials for individual providers.

Install the skill dependencies in the Python environment used by the agent. From the plugin directory:

```sh
python -m pip install -r skills/paper-navigator/requirements.txt
```

## 包内容

- [manifest.json](./manifest.json) — 插件信息与技能入口。
- [skills/paper-navigator/](./skills/paper-navigator/) — 工作流及配套资源。

Adapted from [EvoScientist/EvoSkills, paper-navigator 3.4.2](https://github.com/EvoScientist/EvoSkills/tree/3b675e74ec224737fbdb7567bcd3f916418cc805/skills/paper-navigator). Copyright 2026 EvoScientist. [Apache-2.0](./LICENSE).
