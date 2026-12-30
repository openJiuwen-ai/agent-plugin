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
