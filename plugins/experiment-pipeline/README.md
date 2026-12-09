# 科研实验流程 · Experiment Pipeline

从复现基线开始，依次完成调参、方法验证与消融实验，为每一阶段记录预算、结果和通过条件。

Move from baseline reproduction through tuning, method validation and ablation with explicit stage criteria.

## 工作流

基线复现 → 超参数调整 → 提案验证 → 消融实验

## 使用

本地安装时，将完整的 `experiment-pipeline/` 插件目录复制到 `~/.jiuwenswarm/agent/workspace/plugins/plugin_packages/local/`。启用后可输入：“把这份方案落实为从基线到消融的实验。”

Install and enable the plugin in JiuwenSwarm. Example: “Run this proposal from baseline reproduction to ablation.”

运行说明见 [SKILL.md](./skills/experiment-pipeline/SKILL.md)。

Use the project's datasets, execution environment and evaluation metrics. Handoffs to other EvoSkills are documented in the workflow.

## 包内容

- [manifest.json](./manifest.json) — 插件信息与技能入口。
- [skills/experiment-pipeline/](./skills/experiment-pipeline/) — 工作流及配套资源。

Adapted from [EvoScientist/EvoSkills, experiment-pipeline 1.0.0](https://github.com/EvoScientist/EvoSkills/tree/3b675e74ec224737fbdb7567bcd3f916418cc805/skills/experiment-pipeline). Copyright 2026 EvoScientist. [Apache-2.0](./LICENSE).
