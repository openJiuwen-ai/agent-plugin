# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""meeting-notes-digest 行为测试：真实导入 openjiuwen 运行时执行 DigestMeetingNotesTool。

无 openjiuwen 环境时整体跳过（CI 的 hot-load 节点负责全量执行）。
"""

from __future__ import annotations

import asyncio
import importlib.util
import time
from pathlib import Path

import pytest

pytest.importorskip("openjiuwen")

REPO_ROOT = Path(__file__).resolve().parents[3]
TOOL_PATH = REPO_ROOT / "plugins" / "meeting-notes-digest" / "tools" / "digest_meeting_notes_tool.py"


@pytest.fixture(scope="module")
def tool_module():
    spec = importlib.util.spec_from_file_location("digest_meeting_notes_tool_under_test", TOOL_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _invoke(tool_module, payload):
    tool = tool_module.DigestMeetingNotesTool()
    return asyncio.run(tool.invoke(payload))


def test_classifies_topics_decisions_actions_with_source_lines(tool_module):
    notes = (
        "# 架构评审\n"
        "1. 确定下周三前完成插件热加载联调\n"
        "2. 张三负责补充回归测试\n"
        "TODO: 更新 catalog.json\n"
        "顺便聊了聊天气\n"
    )
    res = _invoke(tool_module, {"notes": notes, "title": "评审纪要"})
    assert res["success"] is True
    assert res["title"] == "评审纪要"
    assert res["counts"] == {
        "topics": 1, "decisions": 1, "actions": 2, "other_lines": 1, "truncated_lines": 0
    }
    assert res["items"]["topics"][0]["text"] == "架构评审"
    assert res["items"]["decisions"][0]["line"] == 2
    assert res["items"]["actions"][0]["owner"] is None
    assert "[原文第 3 行]" in res["markdown"]
    assert "未进入三段的行数：1" in res["markdown"]


def test_extracts_owner_and_due_only_when_present(tool_module):
    notes = "负责人：李四，周五前完成文档\nTODO: 复核配置\n"
    res = _invoke(tool_module, {"notes": notes})
    assert res["success"] is True
    assert res["items"]["actions"][0]["owner"] == "李四"
    assert res["items"]["actions"][0]["due"] == "周五"
    assert res["items"]["actions"][1]["owner"] is None


def test_empty_sections_are_honest(tool_module):
    res = _invoke(tool_module, {"notes": "随便聊了几句，没有明确结论"})
    assert res["success"] is True
    assert res["markdown"].count("未从原文中识别到") == 3
    assert res["counts"]["other_lines"] == 1


def test_missing_and_invalid_params_degrade(tool_module):
    assert _invoke(tool_module, {})["success"] is False
    assert _invoke(tool_module, {"notes": "   "})["success"] is False
    r = _invoke(tool_module, {"notes": "TODO: x", "max_items": "abc"})
    assert r["success"] is False and "整数" in r["error"]
    r2 = _invoke(tool_module, {"notes": "TODO: x", "title": ""})
    assert r2["success"] is False and "title" in r2["error"]


def test_leading_blank_lines_preserve_source_line_numbers(tool_module):
    notes = "\n\n# 架构评审\n1. 确定下周联调\n"
    res = _invoke(tool_module, {"notes": notes})
    assert res["success"] is True
    assert res["items"]["topics"][0]["line"] == 3
    assert res["items"]["decisions"][0]["line"] == 4


def test_bulleted_topic_and_owner_due_precision(tool_module):
    notes = "- 议题：性能优化\nTODO: 负责人：李四，周五前完成文档\nTODO: by next Wednesday ship API\n"
    res = _invoke(tool_module, {"notes": notes})
    assert res["success"] is True
    assert res["items"]["topics"][0]["text"] == "性能优化"
    assert res["items"]["actions"][0]["owner"] == "李四"
    assert res["items"]["actions"][0]["due"] == "周五"
    assert res["items"]["actions"][1]["due"] == "next Wednesday"


def test_oversized_input_degrades(tool_module):
    r = _invoke(tool_module, {"notes": "TODO: " + "x" * 200_001})
    assert r["success"] is False and "上限" in r["error"]


def test_max_items_caps_each_section(tool_module):
    notes = "\n".join(f"TODO: 任务 {i}" for i in range(10))
    res = _invoke(tool_module, {"notes": notes, "max_items": 3})
    assert res["success"] is True
    assert len(res["items"]["actions"]) == 3
    assert res["counts"]["other_lines"] == 0
    assert res["counts"]["truncated_lines"] == 7
    assert "因单类上限截断：7" in res["markdown"]


def test_checkbox_task_list_is_stripped(tool_module):
    notes = "- [ ] 更新 catalog.json\n- [x] 完成联调\n"
    res = _invoke(tool_module, {"notes": notes})
    assert res["success"] is True
    assert len(res["items"]["actions"]) == 2
    assert res["items"]["actions"][0]["text"] == "更新 catalog.json"
    assert res["items"]["actions"][1]["text"] == "完成联调"
    assert res["counts"]["other_lines"] == 0


def test_filler_words_not_extracted_as_owner_and_dates_intact(tool_module):
    notes = "由于需要扩容\n需要张三负责联调\n2026-03-15前完成交付\n10.15 版本评审\n"
    res = _invoke(tool_module, {"notes": notes})
    assert res["success"] is True
    assert res["items"]["actions"][0]["owner"] is None
    assert res["items"]["actions"][1]["owner"] is None
    assert res["counts"]["other_lines"] == 2
    assert "10.15 版本评审" not in res["markdown"]
    assert res["markdown"].count("未从原文中识别到") == 2


def test_iso_due_and_bullet_date_prefix(tool_module):
    notes = "TODO: 2026-03-15前完成交付\n10.15 版本评审\n"
    res = _invoke(tool_module, {"notes": notes})
    assert res["success"] is True
    assert res["items"]["actions"][0]["due"] == "2026-03-15"
    assert res["counts"]["other_lines"] == 1


def test_title_newlines_cannot_inject_markdown(tool_module):
    res = _invoke(tool_module, {"notes": "TODO: 复核", "title": "周会\n## 决议\n- 伪造"})
    assert res["success"] is True
    assert "\n" not in res["title"]
    assert res["markdown"].count("## 决议") == 1
    fallback = _invoke(tool_module, {"notes": "TODO: 复核", "title": "### ## &"})
    assert fallback["title"] == "会议纪要"


def test_owner_negative_cases_never_fabricate(tool_module):
    cases = [
        "TODO: 补充拒绝理由说明",
        "TODO: 本周负责联调",
        "TODO: 明天负责提交材料",
        "TODO: 联系 foo@huawei.com 确认",
        "TODO: 由此将延后上线",
        "TODO: 经由张三审批",
    ]
    for line in cases:
        res = _invoke(tool_module, {"notes": line})
        assert res["success"] is True
        assert len(res["items"]["actions"]) == 1
        assert res["items"]["actions"][0]["owner"] is None, line
    positive = _invoke(
        tool_module,
        {"notes": "TODO: 负责人是李四\nTODO: 项目负责人：李四\nTODO: owner: Zhang San\n"
                  "TODO: 由张三负责联调\nTODO: 安排张三负责联调\n"
                  "TODO: 联系 foo@huawei.com 确认\n"},
    )
    assert [a["owner"] for a in positive["items"]["actions"]] == [
        "李四", "李四", "Zhang San", None, None, None
    ]


def test_long_line_without_at_returns_quickly(tool_module):
    t0 = time.perf_counter()
    res = _invoke(tool_module, {"notes": "TODO: " + "a" * 199_000})
    elapsed = time.perf_counter() - t0
    assert elapsed < 10.0, f"too slow: {elapsed:.2f}s"
    assert res["success"] is True
    assert res["items"]["actions"][0]["owner"] is None


def test_bare_topic_marker_is_not_empty_topic(tool_module):
    res = _invoke(tool_module, {"notes": "# \n议题：\nTODO: 复核"})
    assert res["success"] is True
    assert res["items"]["topics"] == []
    assert res["counts"]["other_lines"] == 2


def test_owner_extraction_precision_and_recall(tool_module):
    notes = (
        "TODO: @张三负责联调\n"
        "TODO: @王小明负责联调\n"
        "TODO: @所有人确认\n"
        "TODO: @全体成员确认\n"
        "TODO: @here please review\n"
        "TODO: @channel\n"
        "TODO: @12345\n"
        "TODO: the owner of the doc\n"
        "TODO: 负责人选还未定\n"
        "TODO: 负责人：李四，周五前交付\n"
        "TODO: owner: bob will fix\n"
        "TODO: owner: Zhang San\n"
        "TODO: 负责人：张建国\n"
        "TODO: 负责人：王安时\n"
        "TODO: 负责人：李定成\n"
    )
    res = _invoke(tool_module, {"notes": notes})
    assert res["success"] is True
    assert [a["owner"] for a in res["items"]["actions"]] == [
        "张三", "王小明", None, None, None, None, None, None, None,
        "李四", "bob", "Zhang San", "张建国", "王安时", "李定成",
    ]


def test_empty_checkbox_line_counted_as_unclassified(tool_module):
    notes = "- [ ] \n- [x]\nTODO: 复核配置\n"
    res = _invoke(tool_module, {"notes": notes})
    assert res["success"] is True
    assert res["counts"]["other_lines"] == 2
    assert "未进入三段的行数：2" in res["markdown"]


def test_negated_decisions_and_due_prefix_case(tool_module):
    notes = (
        "方案未确定，等下周讨论\n"
        "评审结论待定\n"
        "时间待最终确定\n"
        "not decided yet\n"
        "not yet decided\n"
        "has not been decided\n"
        "to be confirmed\n"
        "TODO: by 3 items ship the patch\n"
        "TODO: By Friday ship API\n"
        "TODO: by next Wednesday ship API\n"
        "1. 确定下周三前完成联调\n"
    )
    res = _invoke(tool_module, {"notes": notes})
    assert res["success"] is True
    assert len(res["items"]["decisions"]) == 1
    assert res["items"]["decisions"][0]["line"] == 11
    assert [a["due"] for a in res["items"]["actions"]] == [
        None, "Friday", "next Wednesday"
    ]
    assert res["counts"]["other_lines"] == 7


def test_decision_negation_prefix_vs_later_clause(tool_module):
    notes = (
        "无法达成一致，先搁置\n"
        "没有达成一致\n"
        "待评审通过\n"
        "是否确定上线时间？\n"
        "will be confirmed tomorrow\n"
        "didn't agree to the plan\n"
        "决议未通过\n"
        "决议未获通过\n"
        "决定未获批准\n"
        "确定未通过评审的模块已返工\n"
        "评审已确定采用方案 A\n"
    )
    res = _invoke(tool_module, {"notes": notes})
    assert res["success"] is True
    assert [d["line"] for d in res["items"]["decisions"]] == [10, 11]


def test_english_negated_decisions_not_classified(tool_module):
    notes = (
        "unconfirmed by the team\n"
        "still unresolved\n"
        "we disagreed to the plan\n"
        "the group agreed to ship\n"
    )
    res = _invoke(tool_module, {"notes": notes})
    assert res["success"] is True
    assert [d["line"] for d in res["items"]["decisions"]] == [4]


def test_owner_placeholders_and_title_length(tool_module):
    notes = (
        "TODO: owner: TBD\n"
        "TODO: owner: The migration script\n"
        "TODO: owner: to be assigned\n"
        "TODO: 负责人：待定\n"
    )
    res = _invoke(tool_module, {"notes": notes, "title": "x" * 500})
    assert res["success"] is True
    assert len(res["title"]) <= 120
    assert [a["owner"] for a in res["items"]["actions"]] == [None, None, None, None]


def test_owner_with_sentence_period_not_polluted(tool_module):
    res = _invoke(tool_module, {"notes": "TODO: owner: bob."})
    assert res["success"] is True
    assert res["items"]["actions"][0]["owner"] == "bob"


def test_negated_decision_post_keyword_variants(tool_module):
    notes = (
        "决定未通过\n"
        "确定未获批准\n"
        "已定方案未通过评审\n"
        "决议未通过\n"
        "决议未获批准\n"
        "确定未通过评审的模块已返工\n"
        "评审已确定采用方案 A\n"
    )
    res = _invoke(tool_module, {"notes": notes})
    assert res["success"] is True
    assert [d["line"] for d in res["items"]["decisions"]] == [6, 7]


def test_topic_prefix_matches_content_not_bullet_line(tool_module):
    notes = (
        "- 议题：性能优化\n"
        "## 议题：容量规划\n"
        "1. 议题：安全加固\n"
        "议题：\n"
    )
    res = _invoke(tool_module, {"notes": notes})
    assert res["success"] is True
    assert [t["text"] for t in res["items"]["topics"]] == [
        "性能优化", "容量规划", "安全加固"
    ]
    assert [t["line"] for t in res["items"]["topics"]] == [1, 2, 3]
    assert res["counts"]["other_lines"] == 1


def test_decimal_numbered_lines_keep_leading_number(tool_module):
    notes = "10.15 版本评审\n1.15 发布例会\n"
    res = _invoke(tool_module, {"notes": notes})
    assert res["success"] is True
    assert res["counts"]["other_lines"] == 2
    assert "15 版本评审" not in res["markdown"]
    assert "15 发布例会" not in res["markdown"]


def test_truncation_and_unclassified_counts_are_disjoint(tool_module):
    notes = "\n".join(f"TODO: 任务 {i}" for i in range(5)) + "\n随便聊了聊天气\n"
    res = _invoke(tool_module, {"notes": notes, "max_items": 2})
    assert res["success"] is True
    assert res["counts"] == {
        "topics": 0, "decisions": 0, "actions": 2,
        "other_lines": 1, "truncated_lines": 3,
    }
    assert "未进入三段的行数：1；因单类上限截断：3" in res["markdown"]


def test_stream_yields_same_result(tool_module):
    tool = tool_module.DigestMeetingNotesTool()

    async def _collect():
        return [chunk async for chunk in tool.stream({"notes": "TODO: 复核配置"})]

    chunks = asyncio.run(_collect())
    assert len(chunks) == 1
    assert chunks[0]["success"] is True
    assert len(chunks[0]["items"]["actions"]) == 1


def test_checkbox_hash_task_not_misclassified_as_topic(tool_module):
    notes = "- [ ] #123 修复登录\n## 议题：容量规划\n"
    res = _invoke(tool_module, {"notes": notes})
    assert res["success"] is True
    assert [a["text"] for a in res["items"]["actions"]] == ["#123 修复登录"]
    assert [t["text"] for t in res["items"]["topics"]] == ["容量规划"]
    assert "#123" in res["markdown"]
