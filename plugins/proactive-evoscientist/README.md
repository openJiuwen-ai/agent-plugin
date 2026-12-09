# EvoScientist 主动研究

这项技能帮助研究者在同一项目中持续跟进实验。EvoScientist 可以在已启用的渠道会话中主动提出下一步，也可以通过 AutoSkills 将多次实验中可复用的做法整理为技能提案。[上游项目](https://github.com/EvoScientist/EvoScientist)

## 使用

1. 在 JiuwenSwarm 启用 `proactive-evoscientist`。准备已配置模型的 EvoScientist 环境和项目目录。以下命令已对照上游 0.4.6。[安装指南](https://github.com/EvoScientist/EvoScientist/blob/dbbbe48b66fcb985379c5c99c185c09ec35a525e/docs/guides/install.md)
2. **跟进实验。** 在已有消息渠道配置、并使用 `langgraph_server` 后端的环境运行 `EvoSci serve --workdir "/path/to/project"`。在目标渠道会话输入 `/proactive on`，再输入 `/proactive` 核对状态。达到空闲时长、有新会话信息且处于允许时段时，EvoScientist 会判断是否值得发送消息。
3. **积累项目经验。** 在 `EvoSci --workdir "/path/to/project"` 会话中查看 AutoSkills 状态，选择审阅模式后触发一次提炼。查看提案的适用条件和文件内容，再将选定的技能安装到项目。[操作步骤](./skills/proactive-evoscientist/SKILL.md)

## English

EvoScientist can follow up in an opted-in channel conversation and distill reusable procedures from project experience. The skill guides both workflows through the upstream commands. The channel's status and the project's proposal records show what actually happened.

| 文件 | 用途 |
| --- | --- |
| [manifest.json](./manifest.json) | 插件入口和双语示例 |
| [SKILL.md](./skills/proactive-evoscientist/SKILL.md) | 会话跟进、记忆复用和项目技能审阅 |
