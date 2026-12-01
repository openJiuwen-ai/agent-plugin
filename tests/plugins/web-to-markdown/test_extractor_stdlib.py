# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""stdlib-only tests for _MarkdownExtractor (no openjiuwen runtime)."""

from __future__ import annotations

from html.parser import HTMLParser
from pathlib import Path
import re

REPO_ROOT = Path(__file__).resolve().parents[3]
TOOL_PATH = REPO_ROOT / "plugins" / "web-to-markdown" / "tools" / "web_to_markdown_tool.py"


def _extractor_class():
    src = TOOL_PATH.read_text(encoding="utf-8")
    start = src.index("def _escape_md_link_text")
    end = src.index("class WebToMarkdownTool")
    ns = {"HTMLParser": HTMLParser, "re": re}
    exec(src[start:end], ns)
    return ns["_MarkdownExtractor"]


def convert(html: str) -> str:
    extractor = _extractor_class()()
    extractor.feed(html)
    return extractor.result()


def test_ordered_list_keeps_numbers():
    out = convert("<ol><li>第一项</li><li>第二项</li><li>第三项</li></ol>")
    assert "1. 第一项" in out
    assert "2. 第二项" in out
    assert "3. 第三项" in out
    assert "- 第一项" not in out


def test_unordered_list_still_uses_dash():
    out = convert("<ul><li>第一项</li><li>第二项</li></ul>")
    assert "- 第一项" in out
    assert "- 第二项" in out


def test_nested_list_keeps_indent():
    out = convert("<ul><li>A<ul><li>B1</li><li>B2</li></ul></li></ul>")
    assert "- A" in out
    assert "  - B1" in out
    assert "  - B2" in out


def test_ordered_list_honors_start():
    out = convert('<ol start="3"><li>C</li><li>D</li></ol>')
    assert "3. C" in out
    assert "4. D" in out


def test_image_inside_anchor_stays_one_link():
    html = '<div><a href="https://example.com/post"><img src="https://example.com/c.png" alt="封面"></a></div>'
    out = convert(html)
    assert "[![封面](https://example.com/c.png)](https://example.com/post)" in out
    assert "\n\n](" not in out


def test_text_and_image_inside_anchor_stay_one_link():
    out = convert('<a href="/x"><span>标题<img src="/i.png" alt="i"></span></a>')
    assert "![i](/i.png)" in out
    assert out.endswith("](/x)") or "](/x)" in out
    assert "\n\n](" not in out


def test_plain_text_link_unchanged():
    out = convert('<a href="https://example.com/p">文章标题</a>')
    assert "[文章标题](https://example.com/p)" in out


def test_href_parenthesis_is_escaped():
    out = convert('<a href="/a(b)c">x</a>')
    assert "[x](/a(b\\)c)" in out


def test_alt_bracket_is_escaped():
    out = convert('<img src="/a.png" alt="图]括号">')
    assert "![图\\]括号](/a.png)" in out


def test_table_becomes_pipe_markdown():
    html = (
        "<table><thead><tr><th>云服务</th><th>计费模式</th></tr></thead>"
        "<tbody><tr><td>ECS</td><td>按需</td></tr>"
        "<tr><td>OBS</td><td>包年包月</td></tr></tbody></table>"
    )
    out = convert(html)
    assert "| 云服务 | 计费模式 |" in out
    assert "| --- | --- |" in out
    assert "| ECS | 按需 |" in out
    assert "| OBS | 包年包月 |" in out
    assert "云服务计费模式ECS" not in out


def test_indented_table_still_becomes_pipe_markdown():
    html = (
        "<table>\n"
        "  <thead>\n"
        "    <tr>\n"
        "      <th>云服务</th>\n"
        "      <th>计费模式</th>\n"
        "    </tr>\n"
        "  </thead>\n"
        "  <tbody>\n"
        "    <tr>\n"
        "      <td>ECS</td>\n"
        "      <td>按需</td>\n"
        "    </tr>\n"
        "  </tbody>\n"
        "</table>"
    )
    out = convert(html)
    assert "| 云服务 | 计费模式 |" in out
    assert "| --- | --- |" in out
    assert "| ECS | 按需 |" in out


def test_table_with_omitted_end_tags_becomes_pipe_markdown():
    out = convert("<table><tr><th>云服务<th>计费模式<tr><td>ECS<td>按需</table>")
    assert "| 云服务 | 计费模式 |" in out
    assert "| --- | --- |" in out
    assert "| ECS | 按需 |" in out


def test_image_inside_table_cell_stays_on_the_row():
    html = (
        "<table><tr><th>A</th><th>B</th></tr>"
        "<tr><td><img src=\"/i.png\" alt=\"i\"></td><td>x</td></tr></table>"
    )
    out = convert(html)
    assert "| A | B |" in out
    assert "| ![i](/i.png) | x |" in out
    assert "\n\n![i](/i.png)\n\n" not in out


def test_image_inside_name_anchor_stays_one_link():
    out = convert('<a name="s"><img src="/i.png" alt="i"></a>')
    assert "[![i](/i.png)]" in out
    assert "\n\n](" not in out
    assert "\n\n]" not in out
