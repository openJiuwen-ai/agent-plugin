# JiuwenSwarm Agent Plugin

[![License](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](./LICENSE)

JiuwenSwarm（九问蜂群）**官方 plugin 插件包集合仓**：对应 Hub 市场资产类型
`agent-plugin`，为智能体提供**技能（skill）/ 工具（tool）/ 生命周期钩子（rail）**
三类能力扩展的一站式内容源。

- Hub 在线安装：扩展中心 → 搜索 / 安装本仓发布的插件
- 产品内置：旗舰插件随 jiuwenswarm `built_in` 目录分发
- 开发者直装：把 `plugins/<name>/` 拷贝到 `~/.jiuwenswarm/agent/workspace/plugins/plugin_packages/local/`

> English overview: [README_EN.md](./README_EN.md)

## 插件目录

<!-- catalog:begin -->
| 插件 | 版本 | 分类 | 能力组成 | 简介 |
| --- | --- | --- | --- | --- |
| [academic-slides](./plugins/academic-slides) | 1.0.2 | Design | 1 skill | 从论文或实验结果提炼学术报告的主线，为每页安排论点和图表，制作幻灯片并准备答辩问题。 |
| [evo-memory](./plugins/evo-memory) | 1.0.1 | Engineering | 1 skill | 分别记录科研选题和实验策略，区分方向局限与实现故障，供后续研究查阅已验证的经验。 |
| [evomath-tao](./plugins/evomath-tao) | 1.0.0 | Engineering | 1 skill | 对数学命题尝试证明或寻找反例，核查关键步骤和隐含假设，分别记录已证结论与仍待解决的问题。 |
| [example-plugin](./plugins/example-plugin) | 1.0.0 | Engineering | 1 skill + 1 tool + 1 rail | 官方参考插件：用 skill 指导、tool 执行、rail 监听三类组件演示插件包的标准写法。 |
| [experiment-craft](./plugins/experiment-craft) | 1.0.0 | Engineering | 1 skill | 对比可复现的正常与异常实验，每次检验一个原因，记录条件、结果与下一步验证方法。 |
| [experiment-iterative-coder](./plugins/experiment-iterative-coder) | 1.0.0 | Engineering | 1 skill | 把研究代码任务分成可验证的阶段，结合静态检查和测试反馈逐轮修改，保留每次尝试的结果。 |
| [experiment-pipeline](./plugins/experiment-pipeline) | 1.0.0 | Engineering | 1 skill | 从复现基线开始，依次完成调参、方法验证与消融实验，为每一阶段记录预算、结果和通过条件。 |
| [nano-banana](./plugins/nano-banana) | 1.0.2 | Design | 1 skill | 从逐页提纲生成幻灯片图像，在本地预览中收集修改意见，按页重绘并导出 PowerPoint。 |
| [paper-figures](./plugins/paper-figures) | 0.1.2 | Design | 1 skill | 根据表格数据和作图要求编写图形规格，通过可复现的脚本生成论文插图，核查坐标轴和输出文件。 |
| [paper-graph](./plugins/paper-graph) | 0.1.3 | Engineering | 1 skill | 按技术挑战和方法整理一组论文，核对前后两篇论文的引文和年份，生成带技术谱系图的研究报告。 |
| [paper-navigator](./plugins/paper-navigator) | 3.4.2 | Engineering | 1 skill | 按题名或研究问题检索论文，依据纳入条件逐篇筛选，给出支持引文、论文标识以及尚未覆盖的方向。 |
| [paper-planning](./plugins/paper-planning) | 1.0.0 | Engineering | 1 skill | 围绕论文的核心主张安排叙事、实验和图表，把缺失证据及投稿前的工作写进可执行的计划。 |
| [paper-rebuttal](./plugins/paper-rebuttal) | 1.1.0 | Engineering | 1 skill | 把审稿意见拆成可回应的问题，优先处理影响录用的质疑，为每条回复配上证据和具体修改。 |
| [paper-review](./plugins/paper-review) | 1.3.1 | Engineering | 1 skill | 投稿前对照论文主张和实验结果，检查方法、写作与验证过程，按证据列出需要优先修改的问题。 |
| [paper-writing](./plugins/paper-writing) | 1.0.2 | Engineering | 1 skill | 根据已有研究材料逐节起草论文，组织方法、实验和相关工作，结合 LaTeX 模板核查论点与证据。 |
| [research-ideation](./plugins/research-ideation) | 2.1.2 | Engineering | 1 skill | 以文献和既有经验为依据，从多个角度迭代三个研究方向，比较新颖性与可行性并形成研究提案。 |
| [research-survey](./plugins/research-survey) | 1.0.0 | Engineering | 1 skill | 将已收集的文献按研究问题和方法分类，逐节比较证据、差异与局限，形成可追溯引用的综述。 |
| [web-to-markdown](./plugins/web-to-markdown) | 1.0.0 | Engineering | 1 skill + 1 tool | 把网页正文抓取并转换为结构化 Markdown 笔记，支持保存与二次编辑，适合知识整理与收藏归档。 |
<!-- catalog:end -->

> 上表由 `python scripts/catalog.py` 生成，请勿手改。

## 仓库结构

```
agent-plugin/
├── plugins/                  # 插件包实体（扁平一层，一包一目录；内容 = 用户拿到的内容）
├── templates/plugin-template/   # 脚手架模板（scripts/init.py 消费）
├── scripts/                  # 工具链：init / validate / catalog / build / publish / sync_builtin
├── catalog/catalog.json      # 生成物：插件目录清单（lockfile 式）
├── docs/                     # 插件包规范、发布流程、仓库设计文档
└── tests/                    # 工具链单测 + 各插件行为测试（不随包分发）
```

## 快速开始（开发一个插件）

```bash
# 1. 生成骨架（可选预置组件）
python scripts/init.py my-plugin --skill usage-guide --tool counter

# 2. 填充 manifest.json / README.md / 组件内容，消灭全部 [TODO]
#    规范见 docs/plugin-spec.md

# 3. 三层校验（L0 规范 / L1 静态 / L2 热加载，L2 需 jiuwenswarm 运行环境）
python scripts/validate.py --only my-plugin

# 4. 更新目录清单并提交 PR（PR 质量门禁见 .github/workflows/pr-quality.yml）
python scripts/catalog.py
```

完整贡献流程与安全审查要求见 [CONTRIBUTING.md](./CONTRIBUTING.md)。

## 文档

- [插件包规范（manifest / skill / tool / rail）](./docs/plugin-spec.md) — 权威来源
- [Hub 发布流程](./docs/hub-publish.md)
- [PR 安全审查清单](./docs/review-checklist.md)
- [仓库结构设计](./docs/design/repo-structure-design.md)

## 许可证

[Apache-2.0](./LICENSE) © Huawei Technologies Co., Ltd.
