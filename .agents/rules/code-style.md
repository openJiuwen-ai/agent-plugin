# Code Style Rules（agent-plugin）

依据 `CONTRIBUTING.md` 与 `docs/plugin-spec.md` 整理；新增代码遵守本规则，存量代码不顺手重构。

## 通用

- 保持修改处的现有风格；一次改动只做一件事，不混入无关格式化或重构。
- 不运行仓库未配置的格式化工具或静态检查，也不在任务中临时引入新工具链。

## Python（scripts/ 工具链与插件 tools）

- 遵循 PEP 8，新增公共 API 使用类型注解；工具链脚本保持可直接 `python scripts/<name>.py` 运行。
- 工具链库代码不用 `print()` 输出诊断信息时使用标准 logging 或明确的 stdout 报告格式（与 `catalog.py`、`validate.py` 现有输出风格一致）。
- 仓库无 lint 配置；`pytest`（`pytest.ini`）是既有测试入口。

## 插件内容（plugins/）

- 插件 id = 目录名 = `manifest.id`，kebab-case，发布后不可变；改名走 `renames.json`。
- `skills/<name>/SKILL.md` frontmatter `name` 必须等于技能目录名；正文精简可操作。
- `tools/<name>_tool.py` / `rails/<name>_rail.py` 遵守 `docs/plugin-spec.md` §4/§5。
- `plugins/` 内是用户最终拿到的内容：开发态文件（测试、CI 配置）一律放 `tests/plugins/<name>/`。
- manifest/display 字段使用 `{en, zh}` 双语对象，中文约 40-50 字。
