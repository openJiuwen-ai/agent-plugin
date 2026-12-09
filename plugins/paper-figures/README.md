# 科研数据制图 · Paper Figures

根据表格数据和作图要求编写图形规格，通过可复现的脚本生成论文插图，核查坐标轴和输出文件。

Turn tabular data into a figure specification, a reproducible matplotlib script and a checked PNG.

## 工作流

表格和要求 → 作图规格 → Python 脚本与 PNG → 结构核查

## 使用

本地安装时，将完整的 `paper-figures/` 插件目录复制到 `~/.jiuwenswarm/agent/workspace/plugins/plugin_packages/local/`。启用后可输入：“用这个 CSV 绘制带对数坐标的折线图。”

Install and enable the plugin in JiuwenSwarm. Example: “Plot this CSV as a line chart with a logarithmic axis.”

运行说明见 [SKILL.md](./skills/paper-figures/SKILL.md)。

The Python dependencies support rendering. The bundled validator checks the script, specification and output file.

Install the skill dependencies in the Python environment used by the agent. From the plugin directory:

```sh
python -m pip install -r skills/paper-figures/requirements.txt
```

## 包内容

- [manifest.json](./manifest.json) — 插件信息与技能入口。
- [skills/paper-figures/](./skills/paper-figures/) — 工作流及配套资源。

Adapted from [EvoScientist/EvoSkills, paper-figures 0.1.2](https://github.com/EvoScientist/EvoSkills/tree/3b675e74ec224737fbdb7567bcd3f916418cc805/skills/paper-figures). Copyright 2026 EvoScientist. [Apache-2.0](./LICENSE).
