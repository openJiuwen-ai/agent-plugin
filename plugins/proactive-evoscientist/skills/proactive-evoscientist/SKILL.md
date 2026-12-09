---
name: proactive-evoscientist
description: 用户希望 EvoScientist 对已有科研项目主动跟进、从项目记忆提炼实验经验、审阅或安装 AutoSkills 提案时使用。
---

## 跟进指定会话

1. 确认项目目录和要接收消息的渠道会话。使用已配置消息渠道的 `EvoSci serve --workdir "/path/to/project"`。若已有这个项目的服务，使用现有实例。主动跟进需要可达的 dev server，且 serve 的有效后端为 `langgraph_server`（可用 `gateway_backend_serve` 指定）。
2. 在目标渠道会话输入 `/proactive` 查看状态和安静时段。用户要求开启时输入 `/proactive on`，要求停止时输入 `/proactive off`，再在同一会话用 `/proactive` 核对。若只能访问 JiuwenSwarm，向研究者说明在哪个渠道输入命令，将结果记为“待渠道确认”。
3. 会话有新信息、达到空闲阈值且处于允许时段后，EvoScientist 用一次无工具的判断决定是否值得联系研究者。状态为 on 表示跟进已启用。只有渠道中实际出现消息才能记为已送达。研究者采纳建议后，再据此开展后续实验。[会话命令](https://github.com/EvoScientist/EvoScientist/blob/dbbbe48b66fcb985379c5c99c185c09ec35a525e/EvoScientist/commands/implementation/proactive.py) · [触发条件](https://github.com/EvoScientist/EvoScientist/blob/dbbbe48b66fcb985379c5c99c185c09ec35a525e/EvoScientist/proactive/gate.py)

## 从项目经验提炼技能

1. 用 `EvoSci --workdir "/path/to/project"` 进入对应项目。结合项目记忆、实验记录和结果文件，找出已复现的步骤，标明适用条件和未验证的假设。
2. 输入 `/autoskills status` 查看配置。要查看已有提案，使用 `/autoskills review`。要发起一次待审提炼，使用 `/autoskills mode review` 和 `/autoskills run`。后台任务完成后再次查看提案列表。
3. 用 `/autoskills review <id>` 检查提案内容和适用条件。研究者选定后执行 `/autoskills approve <id> workspace`，记录提案 ID 和实际安装位置。若需周期性提炼，`/autoskills on` 和 `/autoskills off` 分别启停提炼计划。用 `/autoskills status` 核对结果。[AutoSkills 命令](https://github.com/EvoScientist/EvoScientist/blob/dbbbe48b66fcb985379c5c99c185c09ec35a525e/EvoScientist/commands/implementation/autoskills.py)
