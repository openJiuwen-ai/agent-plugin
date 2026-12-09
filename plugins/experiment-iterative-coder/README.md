# 实验代码迭代 · Experiment Iterative Coder

把研究代码任务分成可验证的阶段，结合静态检查和测试反馈逐轮修改，保留每次尝试的结果。

Refine research code in bounded iterations using lint, tests and a log of changes and results.

## 工作流

代码任务 → 分阶段实现 → 检查与测试 → 迭代记录

## 使用

本地安装时，将完整的 `experiment-iterative-coder/` 插件目录复制到 `~/.jiuwenswarm/agent/workspace/plugins/plugin_packages/local/`。启用后可输入：“迭代改进这个数据加载器，每轮运行测试。”

Install and enable the plugin in JiuwenSwarm. Example: “Refine this data loader and run tests at each iteration.”

运行说明见 [SKILL.md](./skills/experiment-iterative-coder/SKILL.md)。

Execute checks in the target project. The reference scoring procedure uses Ruff and pytest.

## 包内容

- [manifest.json](./manifest.json) — 插件信息与技能入口。
- [skills/experiment-iterative-coder/](./skills/experiment-iterative-coder/) — 工作流及配套资源。

Adapted from [EvoScientist/EvoSkills, experiment-iterative-coder 1.0.0](https://github.com/EvoScientist/EvoSkills/tree/3b675e74ec224737fbdb7567bcd3f916418cc805/skills/experiment-iterative-coder). Copyright 2026 EvoScientist. [Apache-2.0](./LICENSE).
