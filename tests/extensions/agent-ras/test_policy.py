import asyncio
import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

ROOT = Path(__file__).resolve().parents[3] / "extensions" / "agent-ras" / "package"
spec = importlib.util.spec_from_file_location(
    "ras_policy", ROOT / "policy.py", submodule_search_locations=[str(ROOT)]
)
policy = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = policy
spec.loader.exec_module(policy)


def test_literal_maps_raw_offset():
    raw = "header    words\n" + "repeating a long clause!" * 200
    hit = policy.literal(raw, 500)
    assert (
        hit["start"]
        == 500 + len(raw) - len("repeating a long clause!") * hit["repetition_count"]
    )


def test_semantic_and_scan_are_independent():
    d = NS(
        checkpoint_state=None,
        last_background_result=None,
        streaming=True,
        final=False,
        in_flight=False,
    )
    window = NS(end=30000, start=10000, text=" " * 20000)
    state, at, payload = policy.plan(d, window)
    assert at == 32048 and payload["check_type"] == "semantic"
    d.checkpoint_state = state
    d.last_background_result = {
        "job_id": "first",
        "state": {"evaluated_end": 30000, "progress_exempt_count": 1},
    }
    window.end = 32048
    state, at, payload = policy.plan(d, window)
    assert at == 34096 and state["progress_exempt_count"] == 1 and payload is None
    d.final = True
    window.end = 40000
    assert policy.plan(d, window)[2] is None


@pytest.mark.parametrize(
    "bad",
    [
        "bad",
        "[]",
        '{"abnormal":true,"primary_fault":"semantic_deadlock","confidence":1}',
        '{"abnormal":true,"primary_fault":"text_degradation","confidence":0.5}',
    ],
)
def test_invalid_verdict_never_stops(bad):
    assert policy.verdict(bad) is None


@pytest.mark.parametrize(
    "size,reasons,budgets,accepted",
    [
        (20000, ["stop"], [2048], True),
        (10000, ["length"], [2048], False),
        (4096, ["stop"], [512], True),
        (4096, ["length", "stop"], [512, 2048], True),
        (4096, ["length", "length"], [512, 2048], False),
    ],
)
def test_reasoning_budget_and_truncated_verdict(size, reasons, budgets, accepted):
    calls = []

    async def invoke(**kwargs):
        calls.append(kwargs["max_tokens"])
        return {
            "finish_reason": reasons[len(calls) - 1],
            "content": '{"abnormal":true,"primary_fault":"text_degradation","confidence":1}',
        }

    ops = NS(model=NS(invoke=invoke))
    name = "semantic" if size > policy.WINDOW else "review"
    result = asyncio.run(policy.judge(ops, name, "文" * size))
    assert calls == budgets
    assert bool(result) is accepted


def test_final_scan_requires_fresh_clause_evidence():
    clause = "本次逐项校验会将每个仓库的实际收货数与调拨明细进行核对。"
    old = "".join(f"{clause}第{i}号仓库入库量为{i * 3}件。" for i in range(120))
    d = NS(
        checkpoint_state={"next_literal": len(old) + policy.STEP},
        last_background_result={
            "job_id": "a",
            "state": {"evaluated_end": len(old), "reviewed_clauses": len(old)},
        },
        in_flight=False,
        final=True,
        streaming=True,
    )
    for suffix, expected in [("已完成全部核对。", False), (clause, True)]:
        text = old + suffix
        window = NS(start=0, end=len(text), text=text)
        assert bool(policy.plan(d, window)[2]) is expected


def test_prescan_routes_old_repeat_to_review():
    excerpt = "重复检测的示例片段，必须处理。" * 12 + "".join(
        chr(0x4E00 + i) for i in range(9800)
    )
    data = NS(
        checkpoint_state={"next_literal": 40240, "evaluated_end": 30000},
        last_background_result=None,
        in_flight=False,
        final=False,
        streaming=True,
    )
    window = NS(start=30000, end=30000 + len(excerpt), text=excerpt)
    window.text += "abc" * (max(0, 40000 - window.end) // 3 + 1)
    window.end = window.start + len(window.text)
    _, at, payload = policy.plan(data, window)
    assert payload["check_type"] == "review"
    assert payload["start"] == 30000 and payload["evidence"]["start"] < 30200
    assert at == 40240


def test_matching_keeps_digits_and_non_repeating_tail():
    text = "。".join(f"写入目标第{i}项的字段{i}和编号{i}。" for i in range(500))
    assert policy.literal(text, 0) is None


def test_package_loads_from_clean_zip(tmp_path):
    import runpy
    import zipfile
    import json

    build = runpy.run_path(str(ROOT.parent / "build.py"))["build"]
    with zipfile.ZipFile(build(tmp_path / "bundle.zip")) as archive:
        assert set(archive.namelist()) == {
            "manifest.json",
            "extension.py",
            "literal.py",
            "policy.py",
            "prompts/semantic.md",
            "prompts/review.md",
        }
        manifest = json.loads(archive.read("manifest.json"))
        assert manifest["package"]["id"] == "agent-ras"
        archive.extractall(tmp_path / "installed")
    spec = importlib.util.spec_from_file_location(
        "ras_test_zip",
        tmp_path / "installed" / "extension.py",
        submodule_search_locations=[str(tmp_path / "installed")],
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    seen = []
    module.create_extension().register(
        NS(register_event_handler=lambda *args: seen.append(args))
    )
    assert len(seen) == 1 and seen[0][0] == "model.output.checkpoint"
    assert seen[0][2]["start_chars"] == 30000
    window = NS(end=10, text="0123456789")
    assert not module.still_repeating(
        window, NS(start=0, end=20, text="0123456789有新的结论，任务完成")
    )
    pattern = "".join(chr(0x4E00 + i) for i in range(100))
    old = NS(end=30000, text="前" * 19900 + pattern)
    for delta, expected in [
        (pattern * 7, True),
        ("已经得出结论。" + pattern * 7, False),
        (pattern * 7 + "新的进展", False),
    ]:
        latest = NS(
            start=10000 + len(delta), end=30000 + len(delta),
            text=(old.text + delta)[-20000:],
        )
        assert module.still_repeating(old, latest) is expected
