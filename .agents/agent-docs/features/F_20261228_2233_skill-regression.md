---
id: F_20261228_2233_skill-regression
title: 技能版本分组回归评测与局部复测
type: F
author: freyalx
author_email: 229619024+freyalx@users.noreply.github.com
modules: [plugins/skill-regression]
files:
  - plugins/skill-regression/manifest.json
  - plugins/skill-regression/tools/evaluation.py
  - plugins/skill-regression/tools/regression_tool.py
  - tests/plugins/skill-regression/test_skill_regression.py
designs: []
design_note: 移植已有 em.Agent 离线评测能力，按当前插件规范提供独立工具。
---

# 技能版本回归评测

团队在调整权限抽取技能时发现，总分可能掩盖关键拒绝被误改成放行。
以冻结的标注和两版记录作为输入，无须执行待测代码。三个入口分别完成失败分流、受影响节点计算与分组对比。
适用边界、判据和输入见 [使用说明](../../../plugins/skill-regression/README.md)。

保留原 MIT 许可。将纯计算与运行时工具分离，避免依赖项目服务或把测试、缓存和训练代码随包发布。
以 0.1.1 区别于团队已提交 Hub 审核的同名 0.1.0，后续发布需协调原有资产，不覆盖旧版本。

基于 bb631c0，Python 3.11 仅 pytest 环境，插件测试 7 项通过、1 项依赖 SDK 跳过。
Python 3.12 + openjiuwen 0.1.22 下，三个工具均经热加载，真实入口测试及仓库质量检查共 101 项通过。
覆盖整体提高但关键项退化、遗漏编号、嵌套布尔值、环与缺失依赖、失败分流。未执行实际线上发布。
