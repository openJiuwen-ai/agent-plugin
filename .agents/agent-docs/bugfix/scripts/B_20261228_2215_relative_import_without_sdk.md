---
id: B_20261228_2215_relative_import_without_sdk
title: 在未安装 SDK 时验证插件包内相对导入
type: B
author: freyalx
author_email: 229619024+freyalx@users.noreply.github.com
modules: [scripts]
files: [tests/scripts/test_hot_load_worker.py]
designs: []
design_note: 仅补齐现有测试的前置条件，保留加载协议和真实模块查找。
---

# 插件相对导入测试的环境隔离

在 bb631c0 上用 Python 3.11 和 pytest 单独执行
`pytest tests/scripts/test_hot_load_worker.py::test_relative_import_within_package`，
导入真实的 `.helper` 时找不到 `openjiuwen`，此前全套检查有 1 项失败。

生产入口 `run()` 先导入 SDK。测试直接调用加载器，绕过了这一步。
用例仅在根包尚未加载时提供一个临时包根，离开作用域恢复模块缓存。
仍从临时目录加载真实文件并断言结果为 43。SDK 探测、产品代码和公开契约均未修改。

在 Python 3.11 的仅 pytest 环境运行 `python scripts/pr_check.py`，75 项通过、2 项跳过。
在 Python 3.12 和 openjiuwen 0.1.22 环境下同一命令通过 93 项，
`python scripts/validate.py --require-hot-load` 通过 4 个插件。加载器命名空间变化时重验两种环境。
