# 论文审稿意见回复 · Paper Rebuttal

把审稿意见拆成可回应的问题，优先处理影响录用的质疑，为每条回复配上证据和具体修改。

Prioritize reviewer concerns and draft a response with evidence, concessions and concrete revisions.

## 工作流

审稿意见 → 优先级 → 证据与修订 → 回复稿

## 使用

本地安装时，将完整的 `paper-rebuttal/` 插件目录复制到 `~/.jiuwenswarm/agent/workspace/plugins/plugin_packages/local/`。启用后可输入：“根据三位审稿人的意见起草逐条回复。”

Install and enable the plugin in JiuwenSwarm. Example: “Draft a point-by-point response to the three reviewers.”

运行说明见 [SKILL.md](./skills/paper-rebuttal/SKILL.md)。

Supply the reviews and manuscript, plus the venue's response limits if available.

## 包内容

- [manifest.json](./manifest.json) — 插件信息与技能入口。
- [skills/paper-rebuttal/](./skills/paper-rebuttal/) — 工作流及配套资源。

Adapted from [EvoScientist/EvoSkills, paper-rebuttal 1.1.0](https://github.com/EvoScientist/EvoSkills/tree/3b675e74ec224737fbdb7567bcd3f916418cc805/skills/paper-rebuttal). Copyright 2026 EvoScientist. [Apache-2.0](./LICENSE).
