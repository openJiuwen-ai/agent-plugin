# EvoScientist DeepResearch 多智能体协作自进化

把研究问题和验收条件交给 EvoScientist。规划智能体拆分任务，研究、编码、调试、分析和写作角色按需参与。实验失败或证据不足时，团队可用阶段结果修订计划，再按同一份验收清单检查结论。[上游科研角色](https://github.com/EvoScientist/EvoScientist/tree/dbbbe48b66fcb985379c5c99c185c09ec35a525e/EvoScientist/subagents)

## 使用

1. 在 JiuwenSwarm 启用 `evoscientist-research`，确保 `PATH` 上有支持 `--prompt-file` 的 `EvoSci`。插件面向 Python 3.11+，已对照 EvoScientist 0.4.6。可用 `EvoSci onboard` 配置模型。[上游安装指南](https://github.com/EvoScientist/EvoScientist/blob/dbbbe48b66fcb985379c5c99c185c09ec35a525e/docs/guides/install.md)
2. 给出项目目录、研究任务书和可选的验收清单。例如，比较两种长文档检索方法，要求在同一数据划分上运行基线，为结论附上来源，并列出结果发生变化的条件。
3. 插件从事件流返回实际参与的角色、最终答复和验收状态。遇到待确认的操作或未通过的验收项时，先查看相应记录，再继续实验。[技能与命令示例](./skills/evoscientist-research/SKILL.md)

## English

The research team can delegate literature search and experiments to specialists, revise its plan in response to results, and grade its report against an optional rubric. The adapter returns the roles observed in the upstream event stream along with the response, pending decisions, and any rubric verdict.

| 文件 | 用途 |
| --- | --- |
| [manifest.json](./manifest.json) | 插件入口、双语展示信息和示例请求 |
| [SKILL.md](./skills/evoscientist-research/SKILL.md) | 准备任务、运行团队和检查证据 |
| [run_research.py](./skills/evoscientist-research/scripts/run_research.py) | 调用上游 CLI 并整理事件流 |
