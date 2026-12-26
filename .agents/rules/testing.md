# Testing Rules（agent-plugin）

依据 `pytest.ini`、`CONTRIBUTING.md` 与 `scripts/validate.py` 整理。

## 测试入口

| 范围 | 入口 | 说明 |
|---|---|---|
| 全仓测试 | `pytest` | 工具链单测 + 各插件行为测试（`pytest.ini` 配置 testpaths） |
| 单插件定向 | `pytest tests/plugins/<name>/` | 插件行为测试按 `tests/plugins/<name>/test_*.py` 组织 |
| 插件规范校验 | `python scripts/validate.py --only <name>` | L0 规范 / L1 静态 / L2 热加载；L2 需 jiuwenswarm 运行环境 |
| 目录清单 | `python scripts/catalog.py` | 生成 `catalog/catalog.json` 并同步 README 表格，PR 前必跑 |

- 插件行为测试不随包分发，一律放 `tests/plugins/<name>/`，不进 `plugins/`。
- L2 热加载缺 jiuwenswarm 运行环境时结果为 PARTIAL，如实说明，不写成已通过。

## PR 门禁对应关系

本地等价物（`.github/workflows/pr-quality.yml` 的本地对应）：

```bash
python scripts/validate.py --only <name>   # 规范三层校验
python scripts/catalog.py                  # catalog 与 README 表格同步
pytest                                     # 工具链与插件测试
```

## 证据口径

- 优先定向运行与改动相关的用例。
- 记录真实命令、结果与未执行项；L2 热加载依赖真实 jiuwenswarm 环境时说明前提，缺前提不写成已通过。
- 新增插件必须带行为测试再提 PR；工具链脚本改动同步 `tests/` 下对应单测。
