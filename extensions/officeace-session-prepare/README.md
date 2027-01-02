# OfficeAce 会话准备策略

`officeace.session-prepare` 1.0.0 是 AgentServer 的渠道策略扩展，用于在首聊前按需准备会话。扩展只依赖 Python 标准库，不持有会话实例。

## 启用条件

1. 部署支持 `session.prepare` 的宿主。仅满足清单中的最低宿主版本不能保证支持。
2. 安装并启用本包。桌面版无需编辑宿主配置或源码。
3. 调用方在首聊前发送 `session.prepare`。扩展只判断渠道，身份鉴权仍由可信入口和宿主负责。

## 事件约定

本包在 USER 层订阅 `request.method`，匹配 `{"method": "session.prepare"}`。OfficeAce relay 使用的渠道标识是 `officeclaw`，它是协议值，不随产品名变化。其他渠道调用 `next_handler(event)` 交给后续策略，该渠道直接返回以下决策。

```python
return {"value": {"allow_prepare": True}}
```

每个渠道应由一个受信策略负责决策。未命中策略、处理器不可用或超时时，宿主返回 `accepted=false` 和 `status="disabled"`。普通聊天可独立进行。参数校验、排队、首聊接管和未使用实例回收都由宿主负责。

## 停用与更新

停用或卸载本包后，它不再为新请求发出许可。已入队的任务仍由宿主管理。

如曾安装开发样包（包括旧包 ID `officeclaw.session-prepare`），请先卸载旧样包，再安装当前 ZIP。

## 打包

在仓库根目录执行（仅依赖 Python 标准库）：

```sh
python extensions/officeace-session-prepare/build.py
```

输出产物为 `dist/officeace.session-prepare-1.0.0.zip`，ZIP 根目录包含 `manifest.json` 和 `extension.py`。

## 离线测试

```sh
python -m pytest tests/plugins/officeace-session-prepare
```
