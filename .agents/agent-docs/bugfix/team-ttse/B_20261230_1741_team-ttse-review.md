---
id: B_20261230_1741_team-ttse-review
title: Team TTSE 主体绑定、并发归纳与重复投递回归
type: B
author: xinyang_bali
author_email: 835397263@qq.com
modules:
  - extensions/team-ttse
  - extensions/token-insights
  - tests/plugins/team-ttse
files:
  - extensions/team-ttse/package/extension.py
  - extensions/team-ttse/package/manifest.json
  - extensions/team-ttse/package/README.md
  - extensions/team-ttse/package/README_EN.md
  - extensions/team-ttse/build.py
  - extensions/token-insights/build.py
  - extensions/build_extension.py
  - tests/plugins/team-ttse/test_team_ttse.py
designs: []
design_note: 依据 agent-plugin !47 的检视意见修复现有实现，沿用原有 V2 事件、资源授权及 Core 回执契约。
---

# Team TTSE 1.0.1 修复记录

## 现象与影响

[!47 的六条检视意见](https://gitcode.com/openJiuwen/agent-plugin/pull/47/discuss) 涉及 [1.0.0 版本](../../features/F_20261230_1622_team-ttse.md)。原实现按 Python 对象地址查询绑定。若宿主返回新的包装对象，原工具仍可用，指引却会缺失。两条并行归纳路径共享一个模块，存在模型状态互相影响的风险。轨迹中空的 `function` 可能中断后续成员的处理。完成任务移出内存后，重复事件还会重复读取轨迹、构造模块。这些风险来自检视和模拟输入，未观察到生产经验串写。

## 关联设计与当前契约

沿用 `team.completed`、`ops.team.trajectory()` 与宿主授予的模型和存储能力。Core 的 `induce_once` 已在执行模型前检查经验库的主体回执，插件继续使用原有回执键，保持历史回执兼容。无需单独维护第二份持久化账本。

## 根因与修复决策

- 绑定键包含授权工作区、模式、团队、会话、角色及成员名。弱引用跟踪能力和附件管理器，发布指引和查询前核对当前工具卡。替换绑定时撤销旧工具，清理时保留其他来源的工具。
- 队长与成员各申请归纳模块和模型客户端。成员顺序处理，两路收尾后共用一次维护判断。单侧初始化失败仍处理另一侧。过滤畸形消息和调用，不改写宿主快照。
- 读取中、归纳中及最近成功的 512 轮分别防重。一次归纳失败后允许重投，已成功的主体由 Core 持久化回执保护。
- 两个系统扩展复用文件白名单、清单校验与确定性 ZIP 写入，统一输出到 `dist/{id}-{version}.zip`。绝对路径仍可包含符号链接，保留解析目标校验。Token Insights 沿用原始文件字节。

## 回归证据与适用范围

在 Windows、Python 3.13.12 上从 `abbea6c` 构建修复版。执行 `python -m pytest tests/plugins/team-ttse tests/plugins/token-insights`，24 项通过。覆盖包装对象变化、绑定失败、工具卡 ID 重写、双语指引、目录、查询、释放、重复投递、角色隔离、异常消息和链接重定向。Token Insights ZIP 与原脚本产物逐字节一致。

使用 JiuwenSwarm `cedc2f8e2a` 和 Agent Core `eff9dabbe` 的隔离数据目录安装 `team-ttse-1.0.1.zip`，确认 6 个事件处理器，禁用、启用、重载、卸载均成功。使用真实 DeepAgent 和工具注册 Ops，模拟宿主每次返回新包装对象。队长和两个成员各得到一份目录、角色指引及独立工具，查询均命中预置的 CSV 分隔符 TIP，关闭后清理完成。

在真实 Core 存储层替换归纳模型调用，向同一插件实例及新实例重投同一轮。首次归纳三个主体，观察到两个不同的模型客户端。重投后累计执行次数和持久化回执数均保持为三。

## 防错模式与资料同步

离线测试从 ZIP 加载插件，覆盖注册到提示词注入及工具撤销的完整路径。已同步包内中英文安装说明与去重语义。原 1.0.0 记录保留其版本和产物路径。

## 遗留与后续

隔离验证未调用线上模型，未更换生产插件。若调整宿主授权、工具卡生命周期或 Core 回执协议，需重新验证绑定、撤销和重复投递。
