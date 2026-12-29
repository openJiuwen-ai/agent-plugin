# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""sql-ddl-guide 行为测试：真实导入 openjiuwen 运行时执行 SqlDdlGuideTool。

无 openjiuwen 环境时整体跳过（CI 的 hot-load 节点负责全量执行）。
"""

from __future__ import annotations

import asyncio
import importlib.util
from pathlib import Path

import pytest

pytest.importorskip("openjiuwen")

REPO_ROOT = Path(__file__).resolve().parents[3]
TOOL_PATH = REPO_ROOT / "plugins" / "sql-ddl-guide" / "tools" / "sql_ddl_guide_tool.py"


@pytest.fixture(scope="module")
def tool_module():
    spec = importlib.util.spec_from_file_location("sql_ddl_guide_tool_under_test", TOOL_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _invoke(tool_module, payload):
    tool = tool_module.SqlDdlGuideTool()
    return asyncio.run(tool.invoke(payload))


def test_parses_tables_columns_and_relationships(tool_module):
    ddl = (
        "-- 用户表\n"
        "CREATE TABLE users (\n"
        "  id INT PRIMARY KEY,\n"
        "  name VARCHAR(64) NOT NULL,\n"
        "  email VARCHAR(128) UNIQUE\n"
        ");\n"
        "/* 订单表 */\n"
        "CREATE TABLE orders (\n"
        "  id INT PRIMARY KEY,\n"
        "  user_id INT NOT NULL REFERENCES users(id),\n"
        "  total DECIMAL(10,2) NOT NULL\n"
        ");\n"
    )
    res = _invoke(tool_module, {"ddl": ddl})
    assert res["success"] is True
    assert res["counts"] == {
        "tables": 2, "columns": 6, "relationships": 1,
        "ignored_statements": 0, "truncated_tables": 0, "truncated_columns": 0,
        "truncated_relationships": 0,
    }
    tables = {t["name"]: t for t in res["items"]["tables"]}
    assert tables["users"]["primary_key"] == ["id"]
    assert tables["users"]["columns"][0]["type"] == "INT"
    assert tables["users"]["columns"][1]["name"] == "name"
    assert tables["users"]["columns"][1]["type"] == "VARCHAR(64)"
    assert tables["users"]["columns"][1]["not_null"] is True
    assert tables["users"]["columns"][2]["unique"] is True
    assert tables["orders"]["columns"][2]["type"] == "DECIMAL(10,2)"
    assert tables["orders"]["columns"][1]["references"] == "users"
    assert res["items"]["relationships"] == [
        {"from": "users", "to": "orders", "label": "user_id",
         "column": "user_id", "referenced_column": "id"}
    ]
    assert "```mermaid" in res["markdown"]
    assert f"{tables['users']['mermaid_name']} ||--o{{ {tables['orders']['mermaid_name']} : " in res["markdown"]
    assert "## 表字段字典" in res["markdown"]


def test_table_level_primary_and_foreign_keys(tool_module):
    ddl = (
        "CREATE TABLE `dept` (`id` INT NOT NULL, `name` VARCHAR(32), PRIMARY KEY (`id`));\n"
        "CREATE TABLE emp (id INT NOT NULL, dept_id INT, PRIMARY KEY (id), "
        "CONSTRAINT fk_dept FOREIGN KEY (dept_id) REFERENCES `dept`(id));\n"
    )
    res = _invoke(tool_module, {"ddl": ddl})
    assert res["success"] is True
    tables = {t["name"]: t for t in res["items"]["tables"]}
    assert tables["dept"]["columns"][0]["primary_key"] is True
    assert tables["dept"]["columns"][0]["not_null"] is True
    assert tables["emp"]["columns"][0]["primary_key"] is True
    assert res["items"]["relationships"] == [
        {"from": "dept", "to": "emp", "label": "dept_id",
         "column": "dept_id", "referenced_column": "id"}
    ]


def test_comments_and_semicolons_in_literals_are_safe(tool_module):
    ddl = (
        "CREATE TABLE t (id INT PRIMARY KEY, note VARCHAR(100) DEFAULT 'a;b -- not comment');\n"
        "INSERT INTO t VALUES (1, 'x');\n"
    )
    res = _invoke(tool_module, {"ddl": ddl})
    assert res["success"] is True
    assert res["counts"]["tables"] == 1
    assert res["counts"]["ignored_statements"] == 1
    assert "a;b" not in res["items"]["tables"][0]["columns"][1]["type"]


def test_invalid_inputs_degrade_honestly(tool_module):
    assert _invoke(tool_module, {})["success"] is False
    assert _invoke(tool_module, {"ddl": "   "})["success"] is False
    assert _invoke(tool_module, {"ddl": "x" * 200_001})["success"] is False
    assert "整数" in _invoke(tool_module, {"ddl": "CREATE TABLE t (id INT);", "max_tables": "abc"})["error"]


def test_max_tables_truncation_and_empty_result(tool_module):
    ddl = "\n".join(f"CREATE TABLE t{i} (id INT PRIMARY KEY);" for i in range(5))
    res = _invoke(tool_module, {"ddl": ddl, "max_tables": 2})
    assert res["success"] is True
    assert res["counts"]["tables"] == 2
    assert res["counts"]["truncated_tables"] == 3
    assert "因上限截断表：3" in res["markdown"]
    empty = _invoke(tool_module, {"ddl": "SELECT 1;"})
    assert empty["success"] is True
    assert "未从 DDL 中识别到 CREATE TABLE 表结构" in empty["markdown"]


def test_markdown_and_mermaid_injection_is_neutralized(tool_module):
    ddl = (
        "CREATE TABLE `t|evil](https://evil.example)` ("
        "`c]<img src=x>` VARCHAR(32), `-- fake` INT);\n"
        "CREATE TABLE normal (id INT PRIMARY KEY);\n"
    )
    res = _invoke(tool_module, {"ddl": ddl})
    assert res["success"] is True
    assert "https://evil.example" not in res["markdown"]
    assert "<img" not in res["markdown"]


def test_quoted_parens_and_keyword_prefix_columns(tool_module):
    ddl = (
        "CREATE TABLE t ("
        "note VARCHAR(20) DEFAULT ')', "
        "checksum INT NOT NULL, keyword VARCHAR(32), unique_id BIGINT, index_time DATETIME, "
        "id INT PRIMARY KEY"
        ");\n"
    )
    res = _invoke(tool_module, {"ddl": ddl})
    assert res["success"] is True
    cols = {c["name"]: c for c in res["items"]["tables"][0]["columns"]}
    assert set(cols) == {"note", "checksum", "keyword", "unique_id", "index_time", "id"}
    assert cols["unique_id"]["type"] == "BIGINT"
    assert cols["id"]["primary_key"] is True
    assert cols["id"]["type"] == "INT"


def test_relationship_truncation_reported(tool_module):
    fks = ", ".join(f"c{i} INT REFERENCES p(id)" for i in range(55))
    ddl = (
        "CREATE TABLE p (id INT PRIMARY KEY);\n"
        f"CREATE TABLE child_a (id INT PRIMARY KEY, {fks});\n"
        f"CREATE TABLE child_b (id INT PRIMARY KEY, {fks});\n"
    )
    res = _invoke(tool_module, {"ddl": ddl})
    assert res["success"] is True
    assert res["counts"]["relationships"] == 100
    assert res["counts"]["truncated_relationships"] == 10
    assert "因关系上限截断：10" in res["markdown"]


def test_literals_never_declare_constraints_or_relations(tool_module):
    ddl = (
        "CREATE TABLE t ("
        "id INT PRIMARY KEY, "
        "email VARCHAR(128) COMMENT 'unique login email', "
        "state ENUM('unique','shared'), "
        "uid INT COMMENT 'primary key of user', "
        "user_id INT COMMENT 'references users.id'"
        ");\n"
    )
    res = _invoke(tool_module, {"ddl": ddl})
    assert res["success"] is True
    cols = {c["name"]: c for c in res["items"]["tables"][0]["columns"]}
    assert cols["email"]["unique"] is False
    assert cols["state"]["unique"] is False
    assert cols["uid"]["primary_key"] is False
    assert cols["user_id"]["references"] is None
    assert res["items"]["relationships"] == []
    assert res["items"]["tables"][0]["primary_key"] == ["id"]


def test_multi_word_types_table_unique_and_quoted_references(tool_module):
    ddl = (
        "CREATE TABLE p (id INT PRIMARY KEY);\n"
        "CREATE TABLE t ("
        "id INT PRIMARY KEY, "
        "name character varying(64), "
        "created timestamp with time zone, "
        "pid INT REFERENCES `p`(id), "
        "code VARCHAR(32), "
        "UNIQUE (code)"
        ");\n"
    )
    res = _invoke(tool_module, {"ddl": ddl})
    assert res["success"] is True
    cols = {c["name"]: c for c in res["items"]["tables"][1]["columns"]}
    assert cols["name"]["type"] == "character varying(64)"
    assert cols["created"]["type"] == "timestamp with time zone"
    assert cols["code"]["unique"] is True
    assert cols["pid"]["references"] == "p"
    assert res["items"]["relationships"] == [
        {"from": "p", "to": "t", "label": "pid",
         "column": "pid", "referenced_column": "id"}
    ]
    assert "| code | VARCHAR(32) | 否 | 否 | 否 | 是 |" in res["markdown"]


def test_double_quoted_literals_non_ascii_ids_and_complex_types(tool_module):
    ddl = (
        "CREATE TABLE `用户表` ("
        "`编号` INT PRIMARY KEY, "
        "`名称` CHARACTER VARYING(64) COMMENT \"唯一 名称\", "
        "`备注` VARCHAR(64) COMMENT \"primary key references users.id unique\", "
        "`创建时间` TIMESTAMP(6) WITH TIME ZONE, "
        "`国家区号` NATIONAL CHARACTER VARYING(16), "
        "`标记` BIT VARYING(8), "
        "`邮箱` VARCHAR(128), "
        "UNIQUE KEY (`邮箱`(191))"
        ");\n"
    )
    res = _invoke(tool_module, {"ddl": ddl})
    assert res["success"] is True
    assert res["counts"]["tables"] == 1
    table = res["items"]["tables"][0]
    cols = {c["name"]: c for c in table["columns"]}
    assert set(cols) == {"编号", "名称", "备注", "创建时间", "国家区号", "标记", "邮箱"}
    assert cols["名称"]["unique"] is False
    assert cols["备注"]["primary_key"] is False
    assert cols["备注"]["unique"] is False
    assert cols["备注"]["references"] is None
    assert cols["创建时间"]["type"] == "TIMESTAMP(6) WITH TIME ZONE"
    assert cols["国家区号"]["type"] == "NATIONAL CHARACTER VARYING(16)"
    assert cols["标记"]["type"] == "BIT VARYING(8)"
    assert cols["邮箱"]["unique"] is True
    assert table["mermaid_name"] != ""
    assert res["items"]["relationships"] == []


def test_dollar_identifiers_and_double_quoted_references(tool_module):
    ddl = (
        'CREATE TABLE "parent$1" ("id$" INT PRIMARY KEY);\n'
        'CREATE TABLE `child$2` (pid INT REFERENCES "parent$1"("id$"), "code$" VARCHAR(16));\n'
    )
    res = _invoke(tool_module, {"ddl": ddl})
    assert res["success"] is True
    assert res["counts"]["tables"] == 2
    tables = {t["name"]: t for t in res["items"]["tables"]}
    assert {c["name"] for c in tables["child$2"]["columns"]} == {"pid", "code$"}
    assert res["items"]["relationships"] == [
        {"from": "parent$1", "to": "child$2", "label": "pid",
         "column": "pid", "referenced_column": "id$"}
    ]


def test_quoted_identifiers_with_spaces_in_table_constraints(tool_module):
    ddl = (
        'CREATE TABLE t ("user name" VARCHAR(64), `order no` INT, '
        'PRIMARY KEY ("user name"), UNIQUE (`order no`));\n'
    )
    res = _invoke(tool_module, {"ddl": ddl})
    assert res["success"] is True
    table = res["items"]["tables"][0]
    cols = {c["name"]: c for c in table["columns"]}
    assert set(cols) == {"user name", "order no"}
    assert cols["user name"]["primary_key"] is True
    assert cols["order no"]["unique"] is True
    assert table["primary_key"] == ["user name"]


def test_multiline_table_constraints_and_foreign_key_backfill(tool_module):
    ddl = (
        "CREATE TABLE dept (id INT);\n"
        "CREATE TABLE emp (\n"
        "  id INT,\n"
        "  dept_id INT,\n"
        "  PRIMARY\n    KEY (id),\n"
        "  CONSTRAINT fk_dept FOREIGN\n    KEY (dept_id)\n"
        "    REFERENCES dept (id)\n"
        ");\n"
    )
    res = _invoke(tool_module, {"ddl": ddl})
    assert res["success"] is True
    tables = {t["name"]: t for t in res["items"]["tables"]}
    cols = {c["name"]: c for c in tables["emp"]["columns"]}
    assert cols["id"]["primary_key"] is True
    assert cols["dept_id"]["references"] == "dept"
    assert tables["emp"]["primary_key"] == ["id"]
    assert res["items"]["relationships"] == [
        {"from": "dept", "to": "emp", "label": "dept_id",
         "column": "dept_id", "referenced_column": "id"}
    ]


def test_keyword_named_columns_and_quoted_constraint_names(tool_module):
    ddl = (
        "CREATE TABLE t ("
        "id INT, "
        "key VARCHAR(32), `index` INT, check_flag BOOLEAN, fulltext TEXT, spatial TEXT, "
        "exclude_id INT, "
        "CONSTRAINT `name with spaces` FOREIGN KEY (id) REFERENCES p(id), "
        "FULLTEXT KEY ft_idx (fulltext), "
        "CHECK (id > 0)"
        ");\n"
    )
    res = _invoke(tool_module, {"ddl": ddl})
    assert res["success"] is True
    cols = {c["name"]: c for c in res["items"]["tables"][0]["columns"]}
    assert set(cols) == {
        "id", "key", "index", "check_flag", "fulltext", "spatial", "exclude_id"
    }
    assert res["items"]["relationships"] == [
        {"from": "p", "to": "t", "label": "id",
         "column": "id", "referenced_column": "id"}
    ]


def test_mermaid_aliases_are_injective_for_similar_names(tool_module):
    ddl = (
        "CREATE TABLE `用户1` (`编号` INT, `列1` INT);\n"
        "CREATE TABLE `用户2` (`编号` INT, `列2` INT);\n"
    )
    res = _invoke(tool_module, {"ddl": ddl})
    assert res["success"] is True
    names = [t["mermaid_name"] for t in res["items"]["tables"]]
    assert len(set(names)) == 2
    cols = [c["name"] for t in res["items"]["tables"] for c in t["columns"]]
    assert "编号" in cols


def test_mermaid_names_readable_and_injective(tool_module):
    long_a = "t_" + "a" * 90
    long_b = "t_" + "a" * 89 + "b"
    ddl = (
        "CREATE TABLE users (id INT PRIMARY KEY, name VARCHAR(64));\n"
        f'CREATE TABLE `{long_a}` (id INT, "my col" INT);\n'
        f'CREATE TABLE `{long_b}` (id INT, "my col" INT);\n'
        "CREATE TABLE t3 (id INT, \"some col\" VARCHAR(32), KEY `idx with spaces` (\"some col\"), "
        "KEY idx_btree USING BTREE (id), INDEX `spaced idx` USING HASH (id), "
        "KEY USING BTREE (id), UNIQUE INDEX USING HASH (\"some col\"));\n"
    )
    res = _invoke(tool_module, {"ddl": ddl})
    assert res["success"] is True
    assert res["counts"]["tables"] == 4
    users_alias = next(t["mermaid_name"] for t in res["items"]["tables"] if t["name"] == "users")
    assert "    users {" in res["markdown"]
    assert f"    {users_alias} {{" in res["markdown"]
    assert "INT id PK" in res["markdown"]
    assert "VARCHAR(64) name" in res["markdown"]
    # Long / colliding names get distinct disambiguated aliases
    import re
    entities = re.findall(r"^    (\w+) \{$", res["markdown"], re.M)
    assert len(set(entities)) == 4
    t3 = next(t for t in res["items"]["tables"] if t["name"] == "t3")
    assert {c["name"] for c in t3["columns"]} == {"id", "some col"}


def test_stream_yields_same_result(tool_module):
    tool = tool_module.SqlDdlGuideTool()

    async def _collect():
        return [chunk async for chunk in tool.stream({"ddl": "CREATE TABLE t (id INT PRIMARY KEY);"})]

    chunks = asyncio.run(_collect())
    assert len(chunks) == 1
    assert chunks[0]["success"] is True
    assert chunks[0]["counts"]["tables"] == 1
