# SQL 表结构速查（SQL DDL Guide）

把本地 SQL `CREATE TABLE` 建表语句整理为 Mermaid ER 图与 Markdown 字段字典；纯本地确定性解析，不联网、不写文件、零依赖。

## English

Turn local SQL `CREATE TABLE` statements into a Mermaid `erDiagram` and a Markdown column dictionary. Deterministic, offline and dependency-free.

## 核心能力

- **Mermaid ER 图**：按原文外键声明（列级 `REFERENCES` 与表级 `FOREIGN KEY`）生成实体关系图。
- **字段字典**：逐表列出字段、类型、主键、外键、非空与唯一标记，全部来自 DDL 原文。
- **注释与引号安全**：剥离 `--` / `#` / `/* */` 注释，按引号与括号切分语句和字段，避免误把字符串或注释当成 SQL 结构。
- **输出净化**：Mermaid 标识符与 Markdown 文本均做字符过滤，防止注释/标识符注入图表或表格。
- **诚实降级**：超长输入、参数类型错误返回明确 `error`；忽略的非建表语句与截断数量如实计入页脚。
- **纯本地只读**：纯标准库实现，不连接数据库、不执行 SQL、不写盘、不起子进程。

## 组件

| 组件 | 名称 | 职责 |
| --- | --- | --- |
| Skill | `sql-ddl-guide` | 引导用户提供建表语句，规定按工具真实返回值呈现并说明解析边界 |
| Tool | `SqlDdlGuideTool` (`sql_ddl_guide`) | 确定性解析 CREATE TABLE 并渲染 ER 图与字段字典；无参构造，只读 |

工作流：用户提供 `ddl` → Skill 指导调用 `sql_ddl_guide` → Tool 返回 `markdown` / `counts` / `items` → 呈现图表与字典并说明忽略/截断数量。

## 典型用法

```json
{"ddl": "CREATE TABLE users (id INT PRIMARY KEY, name VARCHAR(64) NOT NULL);\nCREATE TABLE orders (id INT PRIMARY KEY, user_id INT REFERENCES users(id));"}
```

可选参数：`max_tables`（1-50，默认 50）。输入上限 200,000 字符。

## 安全边界

- 仅只读解析文本，不连接数据库、不执行 SQL、不启动子进程、不写任何文件。
- 全部通过 `docs/review-checklist.md` 可执行代码安全项与 `scripts/validate.py` L0/L1 静态校验。

## 开发参考

- 插件包规范见仓库 [docs/plugin-spec.md](../../docs/plugin-spec.md)。
