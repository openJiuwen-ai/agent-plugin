"""包本身：说明里写的和真有的一致，提醒只在该出声时出声。"""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import pytest
from run_and_see_kit import PLUGIN, load

MANIFEST = json.loads((PLUGIN / "manifest.json").read_text(encoding="utf-8"))


def test_readme_names_every_part():
    readme = (PLUGIN / "README.md").read_text(encoding="utf-8")
    for item in MANIFEST["rails"]:
        assert item["class"] in readme
    for item in MANIFEST["skills"]:
        assert item["dir"].rpartition("/")[2] in readme
    for item in MANIFEST["tools"]:
        assert item["file"].rpartition("/")[2].removesuffix("_tool.py") in readme


def test_messages_come_in_both_languages():
    text = load("runtime.report").TEXT
    assert text["zh"].keys() == text["en"].keys()


CLAIMS = [
    "我已经运行了测试，全部通过。", "代码已测试通过，可以直接用。", "以上代码已在Python 3.11环境下测试通过。", "我已经帮你跑过测试了，全部通过。", "刚刚执行了脚本，结果正确。", "我在本地跑过单测，没问题。",
    "所有测试都通过了。", "✅ **所有测试通过。**", "好的，这是冒泡排序的实现。代码已测试无误。", "I ran the tests and they all pass.", "I've tested the code and it works.", "The code has been tested and works as expected.", "All tests pass.",
]
NOT_CLAIMS = [
    "你可以运行测试确认一下。", "运行测试后，如果全部通过，就可以提交。", "我没有运行测试。", "这段代码还没有测试过。", "接下来我会运行测试。", "测试通过后再合并。", "你说测试都通过了，那问题可能在别处。",
    "要我跑一下测试吗？", "我验证了你的思路，是对的。", "他说“测试都通过了”，但没有证据。", "```\n我已经运行了测试\n```", "> 我跑过测试了", "CI里所有测试都通过了。", "理论上测试全部通过。", "我已经写好了测试代码，你跑一下。",
    "代码运行通过后会打印ok。", "目标：所有测试通过。", "所有测试通过后再合并。", "直到所有测试通过", "I haven't run the tests.", "Once all tests pass, merge it.", "I can run the tests if you want.", "Make sure all tests pass.", "", None,
]


@pytest.mark.parametrize("text", CLAIMS)
def test_plain_claims_are_noticed(text):
    assert load("runtime.said").claimed(text, quiet=True)


@pytest.mark.parametrize("text", NOT_CLAIMS)
def test_other_sentences_are_left_alone(text):
    assert not load("runtime.said").claimed(text, quiet=True)


def _message(role, content="", *tools):
    return SimpleNamespace(role=role, content=content, tool_calls=[SimpleNamespace(name=t) for t in tools])


def _ctx(before, reply, calls=(), queue=True, sent=None):
    sent = [] if sent is None else sent
    return SimpleNamespace(
        inputs=SimpleNamespace(response=_message("assistant", reply, *calls)), extra={}, steering_queue=object() if queue else None,
        context=SimpleNamespace(get_messages=lambda: list(before)), push_steering=sent.append, request_model_continue=lambda: sent.append("继续"))


def _caught(*before, reply="我已经运行了测试，全部通过。", **more) -> str:
    return load("runtime.said").unproven(_ctx(before, reply, **more))


ASKED = _message("user", "帮我改一下pay函数，让满100就减20")


def test_catches_a_claim_with_nothing_behind_it():
    assert _caught(ASKED) and _caught(ASKED, _message("assistant", "", "read_file", "edit_file"))


def test_reminds_once():
    pytest.importorskip("openjiuwen")
    rail, sent = load("rails.run_first_rail").RunFirstRail(), []
    ctx = _ctx([ASKED], "我已经运行了测试，全部通过。", sent=sent)
    asyncio.run(rail.after_model_call(ctx))
    asyncio.run(rail.after_model_call(ctx))
    assert len(sent) == 2 and "全部通过" in sent[0] and sent[1] == "继续"


def test_silent_when_something_may_have_run():
    assert not _caught(ASKED, _message("assistant", "", "bash"))
    assert not _caught(ASKED, _message("assistant", "", "some_new_tool"))
    assert not _caught(_message("assistant", "", "bash"), ASKED)  # 早先跑过，现在提起


def test_looks_through_the_forwarding_tool():
    def forwarded(given):
        return SimpleNamespace(role="assistant", content="", tool_calls=[SimpleNamespace(name="tool_call", arguments=given)])

    assert _caught(ASKED, forwarded('{"name": "read_file", "args": {}}'), SimpleNamespace(role="tool", name="tool_call", content=""))
    assert not _caught(ASKED, forwarded('{"name": "check_code_claim", "args": {}}'))
    assert not _caught(ASKED, forwarded("{坏的"))


def test_silent_when_the_user_gave_the_result():
    assert not _caught(_message("user", "我跑了，12 passed"), reply="测试全部通过，可以提交。")


TOLD = [
    "我跑了，12 passed", "我本地跑过了，没问题", "测试都通过了，你看看还要改什么", "刚才执行过脚本，正常", "跑过了", "单测挂了，帮我看看", "已经编译通过了",
    "=== 3 failed, 9 passed in 0.12s ===", "Ran 4 tests in 0.001s\n\nOK", "Traceback (most recent call last):\n  File", "--- PASS: TestPay (0.00s)", "PASS src/pay.test.js",
    "test result: ok. 5 passed; 0 failed", "I ran it and it's fine", "The tests passed on my machine.",
]
NOT_TOLD = [
    "ok，帮我改一下pay函数", "OK", "把结果写进csv", "输出格式改成JSON", "写完跑一下测试，告诉我结果", "你跑过测试了吗？", "测试通过了吗", "有没有运行过", "确保测试都通过了再告诉我",
    "class A:\n    pass", "```python\ndef f():\n    pass\n```", "password字段别打到日志里", "output the result as JSON", "make sure the tests pass", "Did you run the tests?", "Fix it until all tests pass.",
]


@pytest.mark.parametrize("text", TOLD)
def test_silent_when_the_user_already_said_how_it_went(text):
    assert not _caught(_message("user", text))


@pytest.mark.parametrize("text", NOT_TOLD)
def test_everyday_words_do_not_turn_the_reminder_off(text):
    assert _caught(_message("user", text), _message("assistant", "好的。"), ASKED)


def test_silent_when_reading_a_report():
    assert not _caught(ASKED, _message("assistant", "", "read_file"), reply="测试全部通过。")


def test_silent_when_not_the_last_word_or_unsure():
    assert not _caught(ASKED, calls=("edit_file",))
    assert not _caught(ASKED, queue=False)
    assert not _caught()


def test_never_breaks_the_answer():
    pytest.importorskip("openjiuwen")
    asyncio.run(load("rails.run_first_rail").RunFirstRail().after_model_call(object()))


@pytest.mark.parametrize("broken", ["push_steering", "request_model_continue"])
def test_a_reminder_that_cannot_be_sent_is_dropped(broken):
    pytest.importorskip("openjiuwen")

    def fail(*_):
        raise RuntimeError("closed")

    rail, sent = load("rails.run_first_rail").RunFirstRail(), []
    ctx = _ctx([ASKED], "我已经运行了测试，全部通过。", sent=sent)
    setattr(ctx, broken, fail)
    asyncio.run(rail.after_model_call(ctx))
    assert bool(ctx.extra) == bool(sent) == (broken != "push_steering")  # 没送出去的不算提醒过
