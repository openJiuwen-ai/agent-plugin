# SwarmRSI 科研智能体群

SwarmRSI 的智能体共享假设、候选程序和实验反馈。它们根据反馈选择修改假设或修复程序，也可以将一个假设移到另一份程序上验证，或组合不同程序中互补的部分。JiuwenSwarm 通过本插件的技能调用上游 CLI，并用报告工具核对每次实验的结果。[SwarmRSI 项目](https://github.com/EvoScientist/SwarmRSI)

Run SwarmRSI scientific agent swarms from JiuwenSwarm and compare the evidence from their runs. The skill uses the upstream CLI for experiments. A read-only tool uses the upstream report API to verify local results.

## 使用

1. 在运行实验的 Python 3.11 或 3.12 环境安装 SwarmRSI。运行候选程序需要 Linux、`bubblewrap`、对应的科学计算环境和基准数据。模型端点和凭据来源由实验配置指定。[上游安装与基准准备](https://github.com/EvoScientist/SwarmRSI/blob/3deb793eee1c2b7c1b844e4e32d395aaebc41fb8/README.md#install)
2. 提供上游运行配置（JSON 或 TOML）。例如，用“检查这份 SwarmRSI 配置”做预检，用“按这份配置运行实验”启动搜索。上游的 MLE-Bench 准备脚本可从已准备好的竞赛数据生成运行配置。[MLE-Bench 准备说明](https://github.com/EvoScientist/SwarmRSI/blob/3deb793eee1c2b7c1b844e4e32d395aaebc41fb8/benchmarks/mlebench/README.md)
3. 比较结果时提供每次运行自己的目录。工具返回每次的状态、证据类型、已记录的分数，以及整组运行中新程序超过参考分数的次数。报告也保留尚未完成的行。

报告工具依赖 JiuwenSwarm 所用 Python 环境中的 `swarmrsi`。若实验与九问使用不同的环境，可在九问环境安装同一版本以读取报告，或在实验环境使用技能中的 `report` 命令。验证本插件时使用的上游版本可用以下命令安装。

```bash
python -m pip install 'swarmrsi @ git+https://github.com/EvoScientist/SwarmRSI.git@3deb793eee1c2b7c1b844e4e32d395aaebc41fb8'
```

## 插件组成

```text
manifest.json
skills/swarmrsi/SKILL.md        实验配置 → CLI 预检 → 搜索 → 状态
tools/swarmrsi_report_tool.py   本地运行目录 → 上游证据核验 → 实验报告
```

报告工具按需加载 SwarmRSI，只读本地记录，无需模型凭据。返回的 `report` 保留上游字段，包括 `rows`、`denominator` 和 `new_program_wins`。[报告实现与计分规则](https://github.com/EvoScientist/SwarmRSI/blob/3deb793eee1c2b7c1b844e4e32d395aaebc41fb8/src/swarmrsi/run_report.py)
