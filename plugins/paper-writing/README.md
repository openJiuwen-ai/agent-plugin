# 学术论文写作 · Paper Writing

根据已有研究材料逐节起草论文，组织方法、实验和相关工作，结合 LaTeX 模板核查论点与证据。

Draft a research paper section by section from verified results using a structured writing process and LaTeX assets.

## 工作流

研究材料 → 分节草稿 → 主张与证据核对 → 论文初稿

## 使用

本地安装时，将完整的 `paper-writing/` 插件目录复制到 `~/.jiuwenswarm/agent/workspace/plugins/plugin_packages/local/`。启用后可输入：“根据这些实验结果起草论文的实验章节。”

Install and enable the plugin in JiuwenSwarm. Example: “Draft the experiments section from these results.”

运行说明见 [SKILL.md](./skills/paper-writing/SKILL.md)。

The package includes LaTeX manuscript and table templates. Use the venue's own class and submission rules when applicable.

## 包内容

- [manifest.json](./manifest.json) — 插件信息与技能入口。
- [skills/paper-writing/](./skills/paper-writing/) — 工作流及配套资源。

Adapted from [EvoScientist/EvoSkills, paper-writing 1.0.2](https://github.com/EvoScientist/EvoSkills/tree/3b675e74ec224737fbdb7567bcd3f916418cc805/skills/paper-writing). Copyright 2026 EvoScientist. [Apache-2.0](./LICENSE).
