# 科研经验记忆 · Evo-Memory

分别记录科研选题和实验策略，区分方向局限与实现故障，供后续研究查阅已验证的经验。

Track research directions and experimental strategies across cycles, recording why a direction worked or failed.

## 工作流

研究提案与实验记录 → 区分方向问题和实现问题 → 更新项目记忆

## 使用

本地安装时，将完整的 `evo-memory/` 插件目录复制到 `~/.jiuwenswarm/agent/workspace/plugins/plugin_packages/local/`。启用后可输入：“从本轮实验记录中提取下次可复用的策略。”

Install and enable the plugin in JiuwenSwarm. Example: “Extract reusable strategies from this experiment log.”

运行说明见 [SKILL.md](./skills/evo-memory/SKILL.md)。

Keep the memory files in the research workspace and reuse the same workspace across cycles.

## 包内容

- [manifest.json](./manifest.json) — 插件信息与技能入口。
- [skills/evo-memory/](./skills/evo-memory/) — 工作流及配套资源。

Adapted from [EvoScientist/EvoSkills, evo-memory 1.0.1](https://github.com/EvoScientist/EvoSkills/tree/3b675e74ec224737fbdb7567bcd3f916418cc805/skills/evo-memory). Copyright 2026 EvoScientist. [Apache-2.0](./LICENSE).
