# 科研文献综述 · Research Survey

将已收集的文献按研究问题和方法分类，逐节比较证据、差异与局限，形成可追溯引用的综述。

Organize a collection of papers into a field-specific taxonomy and a cited survey with method comparisons.

## 工作流

论文集 → 分类框架 → 分节综合与比较 → 带引用的综述

## 使用

本地安装时，将完整的 `research-survey/` 插件目录复制到 `~/.jiuwenswarm/agent/workspace/plugins/plugin_packages/local/`。启用后可输入：“用这批论文写一份检索增强生成综述。”

Install and enable the plugin in JiuwenSwarm. Example: “Write a survey of retrieval-augmented generation using this paper collection.”

运行说明见 [SKILL.md](./skills/research-survey/SKILL.md)。

Supply a paper collection or use paper-navigator to assemble one before starting the synthesis.

## 包内容

- [manifest.json](./manifest.json) — 插件信息与技能入口。
- [skills/research-survey/](./skills/research-survey/) — 工作流及配套资源。

Adapted from [EvoScientist/EvoSkills, research-survey 1.0.0](https://github.com/EvoScientist/EvoSkills/tree/3b675e74ec224737fbdb7567bcd3f916418cc805/skills/research-survey). Copyright 2026 EvoScientist. [Apache-2.0](./LICENSE).
