# 论文投稿前自审 · Paper Review

投稿前对照论文主张和实验结果，检查方法、写作与验证过程，按证据列出需要优先修改的问题。

Audit a manuscript's claims, methods, results, writing and experimental protocol before submission.

## 工作流

初稿 → 对抗性阅读 → 五方面自查 → 一致性核查与修订清单

## 使用

本地安装时，将完整的 `paper-review/` 插件目录复制到 `~/.jiuwenswarm/agent/workspace/plugins/plugin_packages/local/`。启用后可输入：“审查这篇论文的主要主张是否有实验支持。”

Install and enable the plugin in JiuwenSwarm. Example: “Audit the experimental support behind this manuscript's claims.”

运行说明见 [SKILL.md](./skills/paper-review/SKILL.md)。

The five-aspect checklist runs sequentially in a standard session. The bundled JavaScript workflow additionally requires a host interpreter with the documented orchestration functions.

## 包内容

- [manifest.json](./manifest.json) — 插件信息与技能入口。
- [skills/paper-review/](./skills/paper-review/) — 工作流及配套资源。

Adapted from [EvoScientist/EvoSkills, paper-review 1.3.1](https://github.com/EvoScientist/EvoSkills/tree/3b675e74ec224737fbdb7567bcd3f916418cc805/skills/paper-review). Copyright 2026 EvoScientist. [Apache-2.0](./LICENSE).
