# Token 消耗看板

这是 WorkSwarm 桌面端扩展 `webui.token-insights`，版本为 1.0.0。已在 WorkSwarm 0.2.11.beta1 验证。启用后，左侧的 **Token** 按钮会在工作台内打开看板。在 **扩展 → 我的扩展 → 插件** 中可以管理「Token 消耗看板」。

## 打包与安装

在仓库根目录执行以下命令。打包只用 Python 标准库，建议使用 Python 3.11 或更高版本。

```sh
python extensions/token-insights/build.py
```

在 WorkSwarm 扩展页选择本地导入，选中 `dist/webui.token-insights-1.0.0.zip`。同版本已启用时可直接打开。修改分发内容后先递增 `package/manifest.json` 中的 `package.version` 再构建。

`package/` 保存分发源码。插件使用 WorkSwarm V2 的 `application.menu` 与 `application.menu.main` 两个位置。ZIP 根目录包含 `manifest.json`、`assets/`、`insights/`。仓库的 `plugins/` 和 Hub 目录生成工具只处理具备 skill、tool 或 rail 的 Agent 插件，因此此处使用独立构建入口。新增分发文件时请同步更新 `build.py` 和打包测试。

## 查看用量

- 在「业务汇总」查看各业务的用量和占比。点击一行可以查看对应会话。在会话详情中可以更改分类或恢复自动归类。自动分类按定时任务、团队协作、代码开发、日常对话的顺序匹配，未匹配的会话归入其他业务。
- 按日期、业务、模型、智能体筛选，用搜索框定位会话或项目。页面可见时每分钟刷新，打开详情时暂停。CSV 导出覆盖当前筛选的所有页。
- 眼睛按钮可隐藏页面和 CSV 中的会话标题与项目名，业务名和模型名仍会保留。

## 数据口径

扩展只读当前用户目录下 `.jiuwenswarm/agent/sessions/` 中的会话用量账本。输入与输出相加得到 Token 总量，缓存读取已计入输入。缓存命中率仅使用有可靠缓存数据的输入量。用量不代表结算金额。

扩展按请求 ID 匹配历史和日志中的 `context.usage` 事件，以补充本地日期、模型与缓存信息。没有时间戳的记录计入「全部」，可单独查看，按日期筛选时排除。已删除或缺少用量记录的会话无法回溯。

插件在 WorkSwarm 进程内按需开启一个带随机访问凭据的本机回环接口。看板接收用量汇总和会话元信息，不发送模型请求。自定义分类单独写入 `.jiuwenswarm/extension/token-insights/categories.json`，不会修改会话账本。

## 回归检查

安装 pytest 后在仓库根目录运行以下命令。用例使用临时 SQLite 数据库和临时回环端口，不读取用户会话。

```sh
python -m pytest tests/plugins/token-insights
```

桌面验收时，检查「我的扩展」中看板为已生效，左栏仅有一个 Token 按钮。确认总量等于输入与输出之和。点击业务汇总行，检查下钻前后的该业务总量一致。切换日期并导出 CSV，按「总 Token」列求和，应与相同筛选下的总量相符。
