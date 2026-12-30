---
id: F_20261224_1915_officeace-session-prepare
title: OfficeAce 会话准备策略扩展包迁入与验证
type: F
author: zhangfuzhi
author_email: zhangfuzhi2@huawei.com
modules:
  - extensions/officeace-session-prepare
  - tests/plugins/officeace-session-prepare
files:
  - extensions/officeace-session-prepare/.gitattributes
  - extensions/officeace-session-prepare/README.md
  - extensions/officeace-session-prepare/README_EN.md
  - extensions/officeace-session-prepare/build.py
  - extensions/officeace-session-prepare/package/manifest.json
  - extensions/officeace-session-prepare/package/extension.py
  - tests/plugins/officeace-session-prepare/test_officeace_session_prepare.py
designs: []
design_note: 对应 W-42 特性迁移，沿用 extensions/token-insights/ 平铺扩展包结构与打包门禁。
---

# OfficeAce 会话准备策略扩展包迁入与验证

## 实施范围

将 `officeace.session-prepare` 扩展包放在平铺目录 [extensions/officeace-session-prepare](../../../extensions/officeace-session-prepare/)：

- **精简无状态策略**：仅订阅 `request.method`（`{"method": "session.prepare"}`），非 `officeclaw` 渠道直接 `next_handler(event)` 透传，`officeclaw` 渠道返回许可。
- **零宿主私有导入、零本地缓存**：仅使用 Python 标准库，不导入任何 `jiuwenswarm` / `openjiuwen` / `agent_gateway` 私有模块；不在插件内维护会话防抖缓存。
- 许可为 `{"value": {"allow_prepare": True}}`。没有许可时不创建任务，桌面端无需配置白名单。
- 宿主负责参数校验、租户隔离、模式、队列、首聊接管和未消费实例回收。每个渠道应当仅有一个可信决策者。异常处理器可能被跳过，插件不能代替身份鉴权。
- 使用 `build.py`（纯标准库）生成可复现的 `dist/officeace.session-prepare-1.0.0.zip`。

## 决策演进

1. **首轮整改**：移除 `jiuwenswarm.server.runtime.session_prepare_tracker` 私有导入、`ops.store` 死写入及与宿主重复的模式过滤规则；补充 `requires.host`、双语 README 与 AST 导入门禁测试。
2. 删除 30 秒防抖缓存及插件侧回收事件订阅。宿主管理预建实例的使用状态和回收，通用 Agent 空闲回收另行评审。
3. 将成功时的透传改为显式许可。其他渠道继续交给后续处理器。停用插件后不再发出新的许可，已入队任务仍由宿主管理。
4. 包 ID 从 `officeclaw.session-prepare` 改为 `officeace.session-prepare`，与产品名一致。渠道仍匹配 `officeclaw`，因为这是 relay 实际发送的 `channel_id`。只改插件里的渠道值，会让全部预建请求失配。relay 还用该值派生会话号，因此也不随产品改名。
5. 删除 `agent_id` 必填校验和 `target` 回显。宿主按路由身份选择租户，构建不使用 `agent_id`。插件改不了宿主调度的目标，回显后再比对没有作用。

## 早期开发包验证记录（2026-12-25）

在 Windows、Python 3.11.4（复用 `D:\project\jiuwenswarm\.venv`）下完成验证：

| 验证范围 | 结果 |
| --- | --- |
| `scripts/pr_check.py`（精简版全量门禁含单测） | `RESULT: PASS`（结构检查、L0/L1、catalog 一致性、67 文件密钥扫描、97 passed / 4 warnings in 6.85s） |
| 跨仓端到端加载 | 装入 `jiuwenswarm` 真实 `ExtensionManager`，在固定 wheel 与源码 `agent-core` 双环境下验证当时版本的 `officeclaw` 缺 `agent_id` 拒绝、合法请求受理、非 `officeclaw` 渠道交宿主默认拒绝全部通过 |

## 验证边界

未向 Hub 发布。分支 `feat/officeclaw-session-prepare`，真实 relay 链路未验证。
