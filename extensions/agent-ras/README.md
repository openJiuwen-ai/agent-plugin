# Agent RAS

V2 后端包检查单次模型调用中的长推理和正文。要求 Core 支持 `model.output.checkpoint` 且 Swarm 支持输出订阅与 `ops.model.invoke`。无需另外安装旧 Rail。运行时代码仅使用 Python 标准库和宿主提供的 Ops。

## 安装与启用

1. 在插件仓执行 `python extensions/agent-ras/build.py`，通过 V2 包管理安装 `dist/agent-ras-1.0.0.zip`。
2. 在测试 Worker 启动前设置下列环境变量。把示例会话换成实际授权的会话 ID。两张允许列表默认都为空，支持逗号分隔。
3. 验证观测结果后，将 `JIUWEN_RAS_MODE` 改为 `enforce` 并重启 Worker。停用包可立即撤销订阅。清空允许列表并重启可恢复默认配置。

```powershell
$env:JIUWEN_OUTPUT_CHECKPOINT_PACKAGES = 'agent-ras'
$env:JIUWEN_OUTPUT_CHECKPOINT_SESSIONS = 'session-for-testing'
$env:JIUWEN_RAS_MODE = 'observe'
```

观测模式可能发起语义初判并产生费用，不暂存或停止输出。执行模式在字面命中或语义疑似时暂存该通道，独立复核。判定使用本次授权模型，可能向该模型提交最多 20,000 字符的输出节选。未确认或超时则补发。连续两次纠偏仍无结果时报告恢复失败。已开启结构化流式事件的调用由 Core 沿用原路径。

## 测试

在插件仓运行 `python -m pytest tests/extensions/agent-ras`。三仓联调需要把 `JIUWEN_RAS_TEST_PACKAGE` 指向解压后的目录，并在 Swarm 仓运行 `python -m pytest --asyncio-mode=auto tests/unit_tests/extensions_v2/test_ras_end_to_end.py`。联调用模拟响应，不访问真实模型。
