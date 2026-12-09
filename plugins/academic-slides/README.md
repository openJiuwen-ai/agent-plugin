# 学术报告幻灯片 · Academic Slides

从论文或实验结果提炼学术报告的主线，为每页安排论点和图表，制作幻灯片并准备答辩问题。

Turn a manuscript or research results into a timed talk, a PowerPoint deck and a rehearsal plan.

## 工作流

论文与听众 → 报告结构 → 幻灯片 → 排练与问答

## 使用

本地安装时，将完整的 `academic-slides/` 插件目录复制到 `~/.jiuwenswarm/agent/workspace/plugins/plugin_packages/local/`。启用后可输入：“把这篇论文整理成十五分钟的会议报告。”

Install and enable the plugin in JiuwenSwarm. Example: “Turn this paper into a fifteen-minute conference talk.”

运行说明见 [SKILL.md](./skills/academic-slides/SKILL.md)。

Deck creation uses Node.js and PptxGenJS. See the bundled slide-creation guide for rendering and inspection dependencies.

Install the skill dependencies in the Python environment used by the agent. From the plugin directory:

```sh
python -m pip install -r skills/academic-slides/requirements.txt
```

## 包内容

- [manifest.json](./manifest.json) — 插件信息与技能入口。
- [skills/academic-slides/](./skills/academic-slides/) — 工作流及配套资源。

Adapted from [EvoScientist/EvoSkills, academic-slides 1.0.2](https://github.com/EvoScientist/EvoSkills/tree/3b675e74ec224737fbdb7567bcd3f916418cc805/skills/academic-slides). Copyright 2026 EvoScientist. [Apache-2.0](./LICENSE).
