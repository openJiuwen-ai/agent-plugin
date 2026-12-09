# 科研选题与提案 · Research Ideation

以文献和既有经验为依据，从多个角度迭代三个研究方向，比较新颖性与可行性并形成研究提案。

Ground candidate ideas in the literature, compare three refined directions and expand the selected idea into a proposal.

## 工作流

文献与已有经验 → 三条候选方向 → 比较排序 → 研究提案

## 使用

本地安装时，将完整的 `research-ideation/` 插件目录复制到 `~/.jiuwenswarm/agent/workspace/plugins/plugin_packages/local/`。启用后可输入：“基于这些论文提出三个可验证的研究方向。”

Install and enable the plugin in JiuwenSwarm. Example: “Use these papers to propose three testable directions.”

运行说明见 [SKILL.md](./skills/research-ideation/SKILL.md)。

Use paper-navigator for literature discovery and evo-memory for persistent experience when those plugins are available.

## 包内容

- [manifest.json](./manifest.json) — 插件信息与技能入口。
- [skills/research-ideation/](./skills/research-ideation/) — 工作流及配套资源。

Adapted from [EvoScientist/EvoSkills, research-ideation 2.1.2](https://github.com/EvoScientist/EvoSkills/tree/3b675e74ec224737fbdb7567bcd3f916418cc805/skills/research-ideation). Copyright 2026 EvoScientist. [Apache-2.0](./LICENSE).
