---
id: F_20261224_1631_token-insights
title: WorkSwarm Token 消耗看板源码合入与验证
type: F
author: null
author_email: null
author_note: 仓库未提供有效的 Git 用户名与邮箱，作者待确认。
modules:
  - extensions/token-insights
  - tests/plugins/token-insights
files:
  - extensions/token-insights/build.py
  - extensions/token-insights/package/manifest.json
  - extensions/token-insights/package/insights/__init__.py
  - extensions/token-insights/package/insights/extension.py
  - extensions/token-insights/package/insights/transport.py
  - extensions/token-insights/package/insights/usage.py
  - extensions/token-insights/package/assets/app.js
  - extensions/token-insights/package/assets/details.js
  - extensions/token-insights/package/assets/index.html
  - extensions/token-insights/package/assets/style.css
  - extensions/token-insights/package/assets/icon.png
  - tests/plugins/token-insights/test_token_insights.py
designs: []
design_note: 沿用已经在 WorkSwarm 验证的 1.0.0 扩展及其数据口径，本次只收录源码、打包入口和测试。
---

# WorkSwarm Token 消耗看板源码合入与验证

## 实施范围

首次收录 `webui.token-insights`。依据 [Agent 插件规范](../../../docs/plugin-spec.md) 第 1、2 节，`plugins/` 只处理声明了 skill、tool 或 rail 的 Agent 插件。看板使用 V2 桌面扩展清单，宿主从 ZIP 根目录加载清单。因此在 [extensions/token-insights](../../../extensions/token-insights/) 独立打包，保持既有 Hub 目录、发布流程、内置分发和插件规范不变。

构建时只收入十个运行文件，固定归档元数据。测试数据、分类和运行时凭据都不进入 ZIP。沿用现有扩展入口，未修改 1.0.0 运行逻辑。

## 验证记录

2026-12-24 在 Windows、Python 3.13、WorkSwarm 0.2.11.beta1 下核对提交 `47e19aa` 中的运行文件和工作区追加的接口测试。

| 验证范围 | 结果 |
| --- | --- |
| `python extensions/token-insights/build.py` | 两次构建一致。十个文件逐一匹配提交、已安装插件与原始发行包。WorkSwarm 导入预检识别出相同扩展 ID。 |
| `python -m pytest tests/plugins/token-insights` | 12 项通过，覆盖打包、临时账本、WAL、去重、归属、缓存、分类、损坏账本、回环接口的授权与拒绝路径。 |
| 桌面入口和统计 | 真实网关接受侧栏点击，主页面加载完成。沙箱验证业务下钻、筛选、趋势、分页、不同宽度及 CSV 合计。独立 SQL 汇总的输入、输出和调用次数与看板一致，核对时覆盖 81 个会话的 2,324 次调用。 |
| 从新 ZIP 加载临时数据 | 验证无效分类、重开后保留分类、恢复自动分类、隐藏名称、CSV 公式转义、断连保留数据、刷新恢复以及释放扩展后关闭端口。 |
| 仓库检查 | catalog 无漂移，原有四个 Agent 插件 L0/L1 通过。全仓 92 项通过，原有 test_symlink_rejected 在创建链接时遇到 Windows 错误 1314，基线同样失败。 |

## 验证边界

未向 Hub 发布，也未覆盖安装同版本。真实桌面验证使用与构建产物逐文件相同的已安装版本，分类写入使用临时数据。桌面版本、槽位或账本字段变更后需重新检查加载和统计。符号链接用例需要在具备相应权限的环境复测。
