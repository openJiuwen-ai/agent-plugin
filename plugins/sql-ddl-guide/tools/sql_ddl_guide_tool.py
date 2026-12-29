# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""SQL 表结构速查工具：把本地 SQL CREATE TABLE 语句整理为 Mermaid ER 图与字段字典。

继承 ``openjiuwen.core.foundation.tool.Tool``，通过 ``ToolCard`` 声明能力。
纯标准库实现：不联网、不写文件、无三方依赖、无运行时对象注入。
"""

from __future__ import annotations

import hashlib
import re
from typing import Any

from openjiuwen.core.foundation.tool import Tool, ToolCard

MAX_DDL_CHARS = 200_000
MAX_TABLES = 50
MAX_COLUMNS_PER_TABLE = 100
MAX_RELATIONSHIPS = 100
MAX_TEXT_CHARS = 80
_IDENT_RE = re.compile(r'`[^`]+`|"[^"]+"|\[[^\]]+\]|[^\W\d][\w$]*', re.UNICODE)
_CREATE_RE = re.compile(
    r"^CREATE\s+(?:TEMP(?:ORARY)?\s+)?TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?",
    re.I,
)
_CONSTRAINT_RE = re.compile(
    r"^(?:CONSTRAINT\s+(?:`[^`]+`|\"[^\"]+\"|\[[^\]]+\]|\S+)\s+)?",
    re.I,
)
# Table-level constraints/indexes require a parenthesized payload, so bare
# columns named key/index/check/unique/fulltext/spatial/exclude are preserved.
_TABLE_CONSTRAINT_RE = re.compile(
    r"^(?:PRIMARY\s+KEY|FOREIGN\s+KEY|UNIQUE|CHECK"
    r"|(?:(?:FULLTEXT|SPATIAL)\s+)?(?:KEY|INDEX))\s*\(",
    re.I,
)
_NAMED_KEY_RE = re.compile(
    r"^(?:UNIQUE\s+(?:KEY|INDEX)|(?:(?:FULLTEXT|SPATIAL)\s+)?(?:KEY|INDEX))"
    r"\s+(?:`[^`]+`|\"[^\"]+\"|\[[^\]]+\]|[^\s(]+)"
    r"(?:\s+USING\s+\w+)?\s+\(",
    re.I,
)
_UNNAMED_USING_KEY_RE = re.compile(
    r"^(?:UNIQUE\s+)?(?:KEY|INDEX)\s+USING\s+\w+\s+\(",
    re.I,
)
_EXCLUDE_RE = re.compile(r"^EXCLUDE\s+USING\s+\w+\s+\(", re.I)
_PRIMARY_ITEM_RE = re.compile(r"^PRIMARY\s+KEY\b", re.I)
_FOREIGN_ITEM_RE = re.compile(r"^FOREIGN\s+KEY\b", re.I)
_UNIQUE_ITEM_RE = re.compile(r"^UNIQUE\b")
_TYPE_WORDS_RE = re.compile(
    r"^(?:national\s+character\s+varying|character\s+varying|double\s+precision|"
    r"timestamp(?:\s*\(\s*\d+\s*\))?\s+with\s+time\s+zone|"
    r"timestamp(?:\s*\(\s*\d+\s*\))?\s+without\s+time\s+zone|"
    r"time(?:\s*\(\s*\d+\s*\))?\s+with\s+time\s+zone|"
    r"time(?:\s*\(\s*\d+\s*\))?\s+without\s+time\s+zone|"
    r"bit\s+varying|[A-Za-z][A-Za-z0-9_]*)"
    r"(?:\s*\([^)]*\))?(?:\s+UNSIGNED)?",
    re.I,
)
_CTRL_RE = re.compile(r"[\x00-\x1f\x7f]")
# Keep parentheses so type precision like VARCHAR(64) is preserved; drop
# Markdown/link delimiters and "://" so identifiers cannot form links or HTML.
_MD_UNSAFE_RE = re.compile(r"[\[\]<>`|#]")
_MERMAID_UNSAFE_RE = re.compile(r"[^A-Za-z0-9_]")
_MERMAID_TYPE_UNSAFE_RE = re.compile(r"[^A-Za-z0-9_()]")


class SqlDdlGuideTool(Tool):
    """把 SQL 建表语句确定性整理为 Mermaid erDiagram 与 Markdown 字段字典。"""

    def __init__(self) -> None:
        super().__init__(
            ToolCard(
                id="sql_ddl_guide",
                name="sql_ddl_guide",
                description=(
                    "SQL 表结构速查工具：当用户给出一段 SQL 建表语句，希望生成 ER 图、"
                    "表关系或字段字典时调用。给定 ddl 文本，纯本地解析 CREATE TABLE 语句，"
                    "返回 Mermaid erDiagram 与带主键/外键/非空标记的 Markdown 字段字典；"
                    "不联网、不写文件、不臆造规范里没有的表、字段或关系。"
                ),
                input_params={
                    "type": "object",
                    "properties": {
                        "ddl": {
                            "type": "string",
                            "description": "SQL CREATE TABLE 建表语句文本",
                        },
                        "max_tables": {
                            "type": "integer",
                            "description": "最多输出表数，默认 50，范围 1-50",
                        },
                    },
                    "required": ["ddl"],
                },
            )
        )

    async def invoke(self, inputs: Any, **kwargs: Any) -> dict[str, Any]:
        ddl = self._get(inputs, "ddl")
        if not isinstance(ddl, str) or not ddl.strip():
            return {"success": False, "error": "缺少必填参数 ddl：请提供 SQL 建表语句"}
        if len(ddl) > MAX_DDL_CHARS:
            return {
                "success": False,
                "error": f"ddl 超过 {MAX_DDL_CHARS} 字符上限，请分段传入",
            }

        raw_max = self._get(inputs, "max_tables")
        try:
            max_tables = MAX_TABLES if raw_max is None else int(raw_max)
        except (TypeError, ValueError, OverflowError):
            return {"success": False, "error": "max_tables 必须是整数"}
        max_tables = max(1, min(MAX_TABLES, max_tables))

        cleaned = self._strip_comments(ddl)
        statements = self._split_statements(cleaned)
        tables: list[dict[str, Any]] = []
        relationships: list[dict[str, str]] = []
        ignored = 0
        truncated_tables = 0
        truncated_columns = 0
        truncated_relationships = 0

        for statement in statements:
            body_match = self._parse_create(statement)
            if body_match is None:
                if statement.strip():
                    ignored += 1
                continue
            if len(tables) >= max_tables:
                truncated_tables += 1
                continue
            table = self._parse_table(body_match[0], body_match[1])
            if table is None:
                ignored += 1
                continue
            if table["truncated_columns"]:
                truncated_columns += 1
            tables.append(table["table"])
            for rel in table["relationships"]:
                if len(relationships) < MAX_RELATIONSHIPS:
                    relationships.append(rel)
                else:
                    truncated_relationships += 1

        tables.sort(key=lambda t: t["name"])
        relationships.sort(key=lambda r: (r["from"], r["to"], r["label"]))
        # Assign the actual Mermaid identifiers before returning items, so
        # items.tables[].mermaid_name matches the rendered erDiagram exactly.
        mermaid: dict[str, str] = {}
        for table in tables:
            table["mermaid_name"] = SqlDdlGuideTool._safe_mermaid(table["name"], 48, mermaid)
            for col in table["columns"]:
                SqlDdlGuideTool._safe_mermaid(col["type"], 32, mermaid, keep_parens=True)
                SqlDdlGuideTool._safe_mermaid(col["name"], 48, mermaid)
        for rel in relationships:
            SqlDdlGuideTool._safe_mermaid(rel["from"], 48, mermaid)
            SqlDdlGuideTool._safe_mermaid(rel["to"], 48, mermaid)
            SqlDdlGuideTool._safe_mermaid(rel["label"], 32, mermaid)
        markdown = self._render(
            tables, relationships, ignored, truncated_tables, truncated_columns,
            truncated_relationships, mermaid,
        )
        return {
            "success": True,
            "counts": {
                "tables": len(tables),
                "columns": sum(len(t["columns"]) for t in tables),
                "relationships": len(relationships),
                "ignored_statements": ignored,
                "truncated_tables": truncated_tables,
                "truncated_columns": truncated_columns,
                "truncated_relationships": truncated_relationships,
            },
            "items": {"tables": tables, "relationships": relationships},
            "markdown": markdown,
        }

    async def stream(self, inputs: Any, **kwargs: Any):
        yield await self.invoke(inputs, **kwargs)

    @staticmethod
    def _get(inputs: Any, key: str) -> Any:
        if isinstance(inputs, dict):
            return inputs.get(key)
        return getattr(inputs, key, None)

    @staticmethod
    def _strip_comments(sql: str) -> str:
        """Blank out SQL comments while preserving newlines and quoted literals."""
        out: list[str] = []
        i = 0
        n = len(sql)
        while i < n:
            ch = sql[i]
            if ch in ("'", '"', "`"):
                quote = ch
                out.append(ch)
                i += 1
                while i < n:
                    c = sql[i]
                    out.append(c)
                    i += 1
                    if c == "\\" and i < n:
                        out.append(sql[i])
                        i += 1
                    elif c == quote:
                        break
                continue
            if ch == "[" :
                out.append(ch)
                i += 1
                while i < n:
                    c = sql[i]
                    out.append(c)
                    i += 1
                    if c == "]":
                        break
                continue
            if sql.startswith("--", i) or sql.startswith("#", i):
                while i < n and sql[i] != "\n":
                    out.append(" ")
                    i += 1
                continue
            if sql.startswith("/*", i):
                out.append("  ")
                i += 2
                while i < n and not sql.startswith("*/", i):
                    out.append("\n" if sql[i] == "\n" else " ")
                    i += 1
                if i < n:
                    out.append("  ")
                    i += 2
                continue
            out.append(ch)
            i += 1
        return "".join(out)

    @staticmethod
    def _split_statements(sql: str) -> list[str]:
        """Split on semicolons outside quotes and parentheses."""
        parts: list[str] = []
        buf: list[str] = []
        depth = 0
        i = 0
        n = len(sql)
        while i < n:
            ch = sql[i]
            if ch in ("'", '"', "`"):
                quote = ch
                buf.append(ch)
                i += 1
                while i < n:
                    c = sql[i]
                    buf.append(c)
                    i += 1
                    if c == "\\" and i < n:
                        buf.append(sql[i])
                        i += 1
                    elif c == quote:
                        break
                continue
            if ch == "[":
                buf.append(ch)
                i += 1
                while i < n:
                    c = sql[i]
                    buf.append(c)
                    i += 1
                    if c == "]":
                        break
                continue
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth = max(0, depth - 1)
            if ch == ";" and depth == 0:
                parts.append("".join(buf))
                buf = []
                i += 1
                continue
            buf.append(ch)
            i += 1
        tail = "".join(buf).strip()
        if tail:
            parts.append(tail)
        return parts

    @staticmethod
    def _unquote(ident: str) -> str:
        ident = ident.strip()
        if len(ident) >= 2 and (
            (ident[0] == "`" and ident[-1] == "`")
            or (ident[0] == '"' and ident[-1] == '"')
            or (ident[0] == "[" and ident[-1] == "]")
        ):
            return ident[1:-1]
        return ident

    @staticmethod
    def _safe_md(value: Any, limit: int = MAX_TEXT_CHARS) -> str:
        if not isinstance(value, str):
            return ""
        text = _CTRL_RE.sub(" ", value).replace("://", " ")
        text = _MD_UNSAFE_RE.sub("", " ".join(text.split()))
        return text[:limit].strip()

    @staticmethod
    def _safe_mermaid(
        value: str, limit: int = 48, taken: dict[str, str] | None = None,
        keep_parens: bool = False,
    ) -> str:
        """Keep readable ASCII names/types exact; disambiguate only collisions/truncations."""
        if taken is not None and value in taken:
            return taken[value]
        cleaner = _MERMAID_TYPE_UNSAFE_RE if keep_parens else _MERMAID_UNSAFE_RE
        cleaned = cleaner.sub("_", value).strip("_")
        key = cleaned[:limit]
        used = set(taken.values()) if taken is not None else set()
        if not key or len(cleaned) > limit or key in used:
            digest = hashlib.sha256(value.encode("utf-8")).hexdigest()[:6]
            stem = key[:max(1, limit - 7)].rstrip("_") or "t"
            text = stem + "_" + digest
        else:
            text = key
        if text[:1].isdigit():
            text = "t_" + text[:limit - 2]
        if taken is not None:
            taken[value] = text
        return text

    @staticmethod
    def _parse_create(statement: str) -> tuple[str, str] | None:
        text = statement.strip()
        match = _CREATE_RE.match(text)
        if match is None:
            return None
        rest = text[match.end():].lstrip()
        ident = _IDENT_RE.match(rest)
        if ident is None:
            return None
        # Support qualified names like public.users or `db`.`users`.
        name_parts = [SqlDdlGuideTool._unquote(ident.group(0))]
        cursor = ident.end()
        rest_len = len(rest)
        while cursor < rest_len:
            dot = re.match(r"\s*\.\s*", rest[cursor:])
            if dot is None:
                break
            next_ident = _IDENT_RE.match(rest, cursor + dot.end())
            if next_ident is None:
                break
            name_parts.append(SqlDdlGuideTool._unquote(next_ident.group(0)))
            cursor = next_ident.end()
        after_name = rest[cursor:].lstrip()
        if not after_name.startswith("("):
            return None
        # Find the matching closing paren of the column list, skipping quoted
        # literals so a ")" inside DEFAULT ')' cannot truncate the table body.
        # depth starts at 1 because after_name[0] is the opening paren.
        depth = 1
        end = -1
        i = 1
        n = len(after_name)
        while i < n:
            ch = after_name[i]
            if ch in ("'", '"', "`"):
                quote = ch
                i += 1
                while i < n:
                    c = after_name[i]
                    i += 1
                    if c == "\\" and i < n:
                        i += 1
                    elif c == quote:
                        break
                continue
            if ch == "[":
                i += 1
                while i < n and after_name[i] != "]":
                    i += 1
                i += 1
                continue
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth == 0:
                    end = i
                    break
            i += 1
        if end < 0:
            return None
        return ".".join(name_parts), after_name[1:end]

    @staticmethod
    def _split_items(body: str) -> list[str]:
        items: list[str] = []
        buf: list[str] = []
        depth = 0
        i = 0
        n = len(body)
        while i < n:
            ch = body[i]
            if ch in ("'", '"', "`"):
                quote = ch
                buf.append(ch)
                i += 1
                while i < n:
                    c = body[i]
                    buf.append(c)
                    i += 1
                    if c == "\\" and i < n:
                        buf.append(body[i])
                        i += 1
                    elif c == quote:
                        break
                continue
            if ch == "[":
                buf.append(ch)
                i += 1
                while i < n:
                    c = body[i]
                    buf.append(c)
                    i += 1
                    if c == "]":
                        break
                continue
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth = max(0, depth - 1)
            if ch == "," and depth == 0:
                items.append("".join(buf).strip())
                buf = []
                i += 1
                continue
            buf.append(ch)
            i += 1
        tail = "".join(buf).strip()
        if tail:
            items.append(tail)
        return items

    @staticmethod
    def _paren_content(text: str) -> str | None:
        """Return the content of the first balanced parenthesized group."""
        start = text.find("(")
        if start < 0:
            return None
        depth = 0
        i = start
        n = len(text)
        while i < n:
            ch = text[i]
            if ch in ("'", '"', "`"):
                quote = ch
                i += 1
                while i < n:
                    c = text[i]
                    i += 1
                    if c == "\\" and i < n:
                        i += 1
                    elif c == quote:
                        break
                continue
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth == 0:
                    return text[start + 1:i]
            i += 1
        return None

    @staticmethod
    def _name_list(paren_text: str) -> list[str]:
        inner = paren_text.strip()
        if inner.startswith("(") and inner.endswith(")"):
            inner = inner[1:-1]
        names: list[str] = []
        for part in SqlDdlGuideTool._split_items(inner):
            text = part.strip()
            if not text:
                continue
            ident = _IDENT_RE.match(text)
            if ident is None:
                continue
            name = SqlDdlGuideTool._unquote(ident.group(0))
            # Strip MySQL index prefix length like email(191) only for bare names.
            if ident.group(0) == name:
                name = re.sub(r"\(\s*\d+\s*\)\s*$", "", name)
            names.append(name)
        return names

    @staticmethod
    def _ref_table(text: str) -> str | None:
        m = re.search(r"\bREFERENCES\s+", text, re.I)
        if m is None:
            return None
        rest = text[m.end():].lstrip()
        ident = _IDENT_RE.match(rest)
        if ident is None:
            return None
        parts = [SqlDdlGuideTool._unquote(ident.group(0))]
        cursor = ident.end()
        dot = re.match(r"\s*\.\s*", rest[cursor:])
        if dot:
            nxt = _IDENT_RE.match(rest[cursor + dot.end():])
            if nxt:
                parts.append(SqlDdlGuideTool._unquote(nxt.group(0)))
        return ".".join(parts)

    @staticmethod
    def _blank_literals(text: str) -> str:
        """Blank out string literals (COMMENT/DEFAULT/ENUM values) so they never
        look like constraints, while preserving double-quoted identifiers inside
        a REFERENCES clause (table name and referenced column list).
        """
        out: list[str] = []
        i = 0
        n = len(text)
        in_refs = False
        last_nonspace = ""
        keywords = (("REFERENCES", True), ("COMMENT", False), ("DEFAULT", False))
        width = max(len(word) for word, _ in keywords)
        while i < n:
            ch = text[i]
            if ch.isalpha():
                window = text[i:i + width].upper()
                for keyword, flag in keywords:
                    if window.startswith(keyword) and (
                        i + len(keyword) == n
                        or not (text[i + len(keyword)].isalnum() or text[i + len(keyword)] == "_")
                    ):
                        in_refs = flag
                        break
            if ch in ("'", '"'):
                is_ref_ident = ch == '"' and (in_refs or last_nonspace.endswith("."))
                if is_ref_ident:
                    out.append(ch)
                    i += 1
                    while i < n:
                        c = text[i]
                        out.append(c)
                        i += 1
                        if c == "\\" and i < n:
                            out.append(text[i])
                            i += 1
                        elif c == ch:
                            break
                    last_nonspace = ch
                    continue
                out.append(" ")
                i += 1
                while i < n:
                    c = text[i]
                    i += 1
                    if c == "\\" and i < n:
                        i += 1
                    elif c == ch:
                        break
                out.append(" ")
                last_nonspace = " "
                continue
            out.append(ch)
            if not ch.isspace():
                last_nonspace = ch.upper()
            i += 1
        return "".join(out)

    @staticmethod
    def _parse_table(table_name: str, body: str) -> dict[str, Any] | None:
        cols: list[dict[str, Any]] = []
        primary: list[str] = []
        unique: list[str] = []
        foreign: dict[str, str] = {}
        relationships: list[dict[str, str]] = []
        truncated_columns = False
        seen: set[str] = set()

        for item in SqlDdlGuideTool._split_items(body):
            item = item.strip()
            if not item:
                continue
            head = _CONSTRAINT_RE.sub("", item, count=1).lstrip()
            upper = head.upper()
            if _PRIMARY_ITEM_RE.match(upper):
                inner = SqlDdlGuideTool._paren_content(head)
                if inner is not None:
                    primary.extend(SqlDdlGuideTool._name_list(inner))
                continue
            if _UNIQUE_ITEM_RE.match(upper):
                inner = SqlDdlGuideTool._paren_content(head)
                if inner is not None:
                    unique.extend(SqlDdlGuideTool._name_list(inner))
                continue
            if _FOREIGN_ITEM_RE.match(upper):
                src_inner = SqlDdlGuideTool._paren_content(head)
                ref = SqlDdlGuideTool._ref_table(head)
                if src_inner is not None and ref:
                    dst_match = re.search(r"\bREFERENCES\s+", head, re.I)
                    dst_inner = (
                        SqlDdlGuideTool._paren_content(head[dst_match.end():])
                        if dst_match else None
                    )
                    src_names = SqlDdlGuideTool._name_list(src_inner)
                    dst_names = SqlDdlGuideTool._name_list(dst_inner) if dst_inner is not None else []
                    for idx, src in enumerate(src_names):
                        foreign[src] = ref
                        relationships.append(
                            {
                                "from": ref,
                                "to": table_name,
                                "label": src,
                                "column": src,
                                "referenced_column": dst_names[idx] if idx < len(dst_names) else None,
                            }
                        )
                continue
            if (_TABLE_CONSTRAINT_RE.match(upper) or _NAMED_KEY_RE.match(upper)
                    or _UNNAMED_USING_KEY_RE.match(upper) or _EXCLUDE_RE.match(upper)):
                continue
            ident = _IDENT_RE.match(head)
            if ident is None:
                continue
            col_name = SqlDdlGuideTool._unquote(ident.group(0))
            rest = head[ident.end():].lstrip()
            type_match = _TYPE_WORDS_RE.match(rest)
            col_type = type_match.group(0).strip() if type_match else ""
            # Only structural SQL text may declare constraints; quoted literals
            # (COMMENT/DEFAULT/ENUM values) must never be scanned as keywords.
            structural = SqlDdlGuideTool._blank_literals(rest)
            col_upper = structural.upper()
            is_pk = bool(re.search(r"\bPRIMARY\s+KEY\b", col_upper))
            if is_pk:
                primary.append(col_name)
            ref = SqlDdlGuideTool._ref_table(structural)
            if len(cols) >= MAX_COLUMNS_PER_TABLE:
                truncated_columns = True
                continue
            if col_name in seen:
                continue
            seen.add(col_name)
            if ref:
                ref_match = re.search(r"\bREFERENCES\s+", structural, re.I)
                ref_inner = (
                    SqlDdlGuideTool._paren_content(structural[ref_match.end():])
                    if ref_match else None
                )
                ref_names = SqlDdlGuideTool._name_list(ref_inner) if ref_inner is not None else []
                relationships.append(
                    {
                        "from": ref,
                        "to": table_name,
                        "label": col_name,
                        "column": col_name,
                        "referenced_column": ref_names[0] if ref_names else None,
                    }
                )
            cols.append(
                {
                    "name": col_name,
                    "type": col_type,
                    "not_null": bool(re.search(r"\bNOT\s+NULL\b", col_upper)) or is_pk,
                    "primary_key": is_pk,
                    "unique": bool(re.search(r"\bUNIQUE\b", col_upper)),
                    "references": ref,
                }
            )
        if not cols:
            return None
        pk_set = set(primary)
        unique_set = set(unique)
        for col in cols:
            if col["name"] in pk_set:
                col["primary_key"] = True
                col["not_null"] = True
            if col["name"] in unique_set:
                col["unique"] = True
            if col["name"] in foreign:
                col["references"] = foreign[col["name"]]
        return {
            "table": {
                "name": table_name,
                "mermaid_name": table_name,                "columns": cols,
                "primary_key": [c for c in primary if c in seen],
            },
            "relationships": relationships,
            "truncated_columns": truncated_columns,
        }

    @staticmethod
    def _render(
        tables: list[dict[str, Any]],
        relationships: list[dict[str, str]],
        ignored: int,
        truncated_tables: int,
        truncated_columns: int,
        truncated_relationships: int = 0,
        mermaid: dict[str, str] | None = None,
    ) -> str:
        mermaid = mermaid or {}
        lines = ["# SQL 表结构速查", ""]
        if not tables:
            lines.append("- （未从 DDL 中识别到 CREATE TABLE 表结构）")
        else:
            lines.append("## Mermaid ER 图")
            lines.append("")
            lines.append("```mermaid")
            lines.append("erDiagram")
            for rel in relationships:
                from_name = mermaid[rel["from"]]
                to_name = mermaid[rel["to"]]
                label = mermaid[rel["label"]]
                lines.append(f"    {from_name} ||--o{{ {to_name} : {label}")
            for table in tables:
                name = table["mermaid_name"]
                lines.append(f"    {name} {{")
                for col in table["columns"][:MAX_COLUMNS_PER_TABLE]:
                    col_type = mermaid[col["type"]]
                    col_name = mermaid[col["name"]]
                    key = "PK" if col["primary_key"] else ("FK" if col["references"] else "")
                    lines.append(f"        {col_type} {col_name} {key}".rstrip())
                lines.append("    }")
            lines.append("```")
            lines.append("")
            lines.append("## 表字段字典")
            lines.append("")
            for table in tables:
                lines.append(f"### {SqlDdlGuideTool._safe_md(table['name'])}")
                lines.append("")
                lines.append("| 字段 | 类型 | 主键 | 外键 | 非空 | 唯一 |")
                lines.append("| --- | --- | --- | --- | --- | --- |")
                for col in table["columns"]:
                    lines.append(
                        f"| {SqlDdlGuideTool._safe_md(col['name'])} "
                        f"| {SqlDdlGuideTool._safe_md(col['type'])} "
                        f"| {'是' if col['primary_key'] else '否'} "
                        f"| {SqlDdlGuideTool._safe_md(col['references']) if col['references'] else '否'} "
                        f"| {'是' if col['not_null'] else '否'} "
                        f"| {'是' if col['unique'] else '否'} |"
                    )
                lines.append("")
        lines.append(
            "> 本速查由本地确定性规则生成，仅包含 DDL 中出现的内容；"
            f"忽略的非建表语句：{ignored}；因上限截断表：{truncated_tables}；"
            f"因单表字段上限截断：{truncated_columns}；"
            f"因关系上限截断：{truncated_relationships}。"
        )
        return "\n".join(lines)
