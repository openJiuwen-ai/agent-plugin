---
name: sql-ddl-guide
description: 把本地 SQL CREATE TABLE 建表语句整理为 Mermaid ER 图与字段字典。当用户要求「画 ER 图」「整理表结构」「分析建表语句」时使用本技能，调用 sql_ddl_guide 工具。
---

# SQL 表结构速查

## 目标

把用户给出的 SQL 建表语句整理为 Mermaid `erDiagram` 与 Markdown 字段字典，并如实报告主键、外键、非空、唯一约束和未分类语句数。

- 核心目标：所有表、字段与关系必须来自 `sql_ddl_guide` 的真实返回值，禁止臆造规范里没有的表、字段或外键关系。
- 关键成功条件：输出包含 Mermaid ER 图与表字段字典；如实报告忽略语句与截断数量。

## 工作流

1. 从用户消息中获取原始 `ddl`（CREATE TABLE 语句）；若为空，向用户索取建表语句，不要自行编写示例 DDL 充当结果。
2. 可选设置 `max_tables`（1-50，默认 50）。
3. 调用 `sql_ddl_guide` 工具，必填 `ddl`。
4. 检查返回值：
   - `success=false`：向用户说明 `error`（如超长、参数类型错误），停止，不要编造结果。
   - `success=true`：直接以 `markdown` 字段作为速查正文呈现；如 `counts.ignored_statements` 或截断计数大于 0，如实说明哪些语句被忽略或截断。
5. 明确告知用户这是本地确定性解析结果，不连接数据库、不执行 SQL；外键关系按表名字面匹配，不等同于数据库实际约束校验结果。

## 验收标准

- ER 图与字段字典中的表名、字段名、类型都能在原文 DDL 对应位置找到依据。
- Mermaid 标识符与 Markdown 文本均经过净化，不把 DDL 注释或字符串变成可执行标记。
- 无建表语句时如实显示「未从 DDL 中识别到 CREATE TABLE 表结构」，不填占位内容。
