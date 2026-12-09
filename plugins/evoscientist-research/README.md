# EvoScientist 科研智能体

JiuwenSwarm 可以通过本插件将研究任务交给 EvoScientist，并读回实际参与的智能体、验收结果和最终答复。插件面向同一个科研项目的两种工作方式。

| 工作方式 | 用途 | 可核查的结果 |
| --- | --- | --- |
| **DeepResearch 多智能体协作自进化** | 规划、检索、代码、调试、数据分析和写作智能体按任务分工。规划智能体可根据阶段结果反思并修订实验计划。 | 参与记录、引用来源、实验产物、验收结果及仍待验证的问题。 |
| **主动自进化科研智能体 EvoScientist** | 在同一项目中积累记忆，通过 AutoSkills 把可复用的做法提炼为技能提案。在已启用主动跟进的渠道会话中，EvoScientist 可在合适的时机主动联系研究者。 | 项目记忆、待审或已批准的技能，以及实际送达的渠道消息。 |

### 使用

1. 将完整的 `evoscientist-research/` 插件目录复制到 `~/.jiuwenswarm/agent/workspace/plugins/plugin_packages/local/`，在 JiuwenSwarm 中启用。运行环境需要 Python 3.11+，并能通过 `PATH` 找到支持 `--prompt-file` 的 `EvoSci`。本插件对照 EvoScientist 0.4.6 的接口开发。安装后用 `EvoSci onboard` 配置模型。[上游安装指南](https://github.com/EvoScientist/EvoScientist/blob/dbbbe48b66fcb985379c5c99c185c09ec35a525e/docs/guides/install.md)
2. 给出研究问题、项目目录和验收条件。例如，“比较两种长文档检索方法，给出论文来源、可复现实验和仍未验证的结论。” 插件使用已配置的 EvoScientist 执行单次研究，返回一份 JSON 结果。
3. 需要持续跟进时，在同一项目的 EvoScientist 环境中管理记忆和技能提案。主动消息通过启用了相应能力的 `EvoSci serve` 渠道送达。具体命令见[使用流程](./skills/evoscientist-research/SKILL.md)。

### English

This plugin connects JiuwenSwarm to an existing EvoScientist installation. A single research run can delegate work across specialists, revise a plan after experiments, and return the final answer and observed delegation events. Across runs, EvoScientist can distill experience into project memory and AutoSkills proposals. An opted-in messaging conversation can separately receive proactive follow-ups. Model access, search connectors, schedules and channel delivery are managed by EvoScientist.

| File | Purpose |
| --- | --- |
| [manifest.json](./manifest.json) | JiuwenSwarm entry point and example requests |
| [SKILL.md](./skills/evoscientist-research/SKILL.md) | Research and follow-up workflows |
| [run_research.py](./skills/evoscientist-research/scripts/run_research.py) | Invoke the upstream CLI and summarize its event stream |

[Project](https://github.com/EvoScientist/EvoScientist) · [Research specialists](https://github.com/EvoScientist/EvoScientist/tree/dbbbe48b66fcb985379c5c99c185c09ec35a525e/EvoScientist/subagents) · [AutoSkills](https://github.com/EvoScientist/EvoScientist/tree/dbbbe48b66fcb985379c5c99c185c09ec35a525e/EvoScientist/memory/autoskills) · [Proactive follow-ups](https://github.com/EvoScientist/EvoScientist/tree/dbbbe48b66fcb985379c5c99c185c09ec35a525e/EvoScientist/proactive)
