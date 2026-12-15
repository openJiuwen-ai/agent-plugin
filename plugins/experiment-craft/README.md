# 实验诊断与迭代 · Experiment Craft

对比可复现的正常与异常实验，每次检验一个原因，记录条件、结果与下一步验证方法。

Diagnose failing experiments by comparing working and failing runs and testing one hypothesis at a time.

## 工作流

异常结果 → 正常对照 → 单变量验证 → 实验日志

## 使用

本地安装时，将完整的 `experiment-craft/` 插件目录复制到 `~/.jiuwenswarm/agent/workspace/plugins/plugin_packages/local/`。启用后可输入：“帮我查明这次训练为何不收敛。”

Install and enable the plugin in JiuwenSwarm. Example: “Investigate why this training run failed to converge.”

运行说明见 [SKILL.md](./skills/experiment-craft/SKILL.md)。

Start with the project's configurations, logs and known working run. Execute checks in its existing experiment environment.

## 包内容

- [manifest.json](./manifest.json) — 插件信息与技能入口。
- [skills/experiment-craft/](./skills/experiment-craft/) — 工作流及配套资源。

Adapted from [EvoScientist/EvoSkills, experiment-craft 1.0.0](https://github.com/EvoScientist/EvoSkills/tree/3b675e74ec224737fbdb7567bcd3f916418cc805/skills/experiment-craft). Copyright 2026 EvoScientist. [Apache-2.0](./LICENSE).
