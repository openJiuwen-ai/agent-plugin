# 数学证明与核查 · EvoMath Tao

对数学命题尝试证明或寻找反例，核查关键步骤和隐含假设，分别记录已证结论与仍待解决的问题。

Develop a proof or counterexample, check its assumptions and report precisely which claims remain open.

## 工作流

命题 → 候选证明或反例 → 逐步核查 → 结论

## 使用

本地安装时，将完整的 `evomath-tao/` 插件目录复制到 `~/.jiuwenswarm/agent/workspace/plugins/plugin_packages/local/`。启用后可输入：“给出这个命题的严格证明，必要时寻找反例。”

Install and enable the plugin in JiuwenSwarm. Example: “Prove this claim rigorously or find a counterexample.”

运行说明见 [SKILL.md](./skills/evomath-tao/SKILL.md)。

Python 3 runs the bundled workspace and phase validators. Verification can use independent reviewers when the host supports them.

## 包内容

- [manifest.json](./manifest.json) — 插件信息与技能入口。
- [skills/evomath-tao/](./skills/evomath-tao/) — 工作流及配套资源。

Adapted from [EvoScientist/EvoSkills, evomath-tao 1.0.0](https://github.com/EvoScientist/EvoSkills/tree/3b675e74ec224737fbdb7567bcd3f916418cc805/skills/evomath-tao). Copyright 2026 EvoScientist. [Apache-2.0](./LICENSE).
