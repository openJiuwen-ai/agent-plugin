# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""tool-payload-json-guard 行为测试。"""

from __future__ import annotations

import asyncio
import importlib.util
from pathlib import Path

import pytest

pytest.importorskip("openjiuwen")

REPO_ROOT = Path(__file__).resolve().parents[3]
TOOL_PATH = REPO_ROOT / "plugins" / "tool-payload-json-guard" / "tools" / "check_tool_payload_tool.py"


def _load():
    spec = importlib.util.spec_from_file_location("check_tool_payload_tool_under_test", TOOL_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def tool():
    return _load().CheckToolPayloadTool()


def _invoke(tool, **kwargs):
    return asyncio.run(tool.invoke(kwargs))


def _checks(result):
    return {item["check"] for item in result["errors"]}


def test_is_real_tool(tool):
    from openjiuwen.core.foundation.tool import Tool

    assert isinstance(tool, Tool)
    assert tool.card.id == "check_tool_payload"


def test_missing_payload_and_bad_format(tool):
    assert _invoke(tool)["success"] is False
    assert _invoke(tool, payload="{}", format="xml")["success"] is False
    assert _invoke(tool, payload="{}", schema="bad")["success"] is False


def test_clean_json_payload_passes(tool):
    schema = {"type": "object", "properties": {"files": {"type": "array", "items": {"type": "string"}}}, "required": ["files"]}
    res = _invoke(tool, payload='{"files": ["a.txt", "b.txt"]}', schema=schema)
    assert res["success"] is True, res
    assert res["mode"] == "json"
    assert res["error_count"] == 0


def test_detects_python_set_in_arguments(tool):
    res = _invoke(tool, payload="{'tags': {'a', 'b'}, 'path': 'x.txt'}")
    assert res["success"] is False
    assert res["mode"] == "python"
    assert "payload.set" in _checks(res)


def test_detects_custom_object_and_bytes(tool):
    res = _invoke(tool, payload="MyClass(data=b'abc')")
    assert res["success"] is False
    assert "payload.non_json_literal" in _checks(res)
    assert "payload.non_json_object" in {w["check"] for w in res["warnings"]}


def test_detects_nan_and_infinity(tool):
    assert "payload.non_finite_number" in _checks(_invoke(tool, payload='{"score": NaN}'))
    assert "payload.non_finite_number" in _checks(_invoke(tool, payload='{"score": Infinity}'))
    assert "payload.non_finite_number" in _checks(_invoke(tool, payload="{'score': float('nan')}"))


def test_detects_schema_type_mismatch_and_missing_required(tool):
    schema = {"type": "object", "properties": {"path": {"type": "string"}, "count": {"type": "integer"}}, "required": ["path", "count"]}
    res = _invoke(tool, payload='{"path": ["a.txt"]}', schema=schema)
    assert res["success"] is False
    assert {"payload.schema_type_mismatch", "payload.missing_required"} <= _checks(res)


def test_python_mode_warns_schema_not_checked(tool):
    res = _invoke(tool, payload="{'path': 'a.txt'}", schema={"type": "object"})
    assert res["success"] is True
    assert res["warnings"][0]["check"] == "schema.not_checked"


def test_bounds_and_syntax(tool):
    assert _invoke(tool, payload="x" * 100_001)["success"] is False
    assert _invoke(tool, payload="{broken")["success"] is False
    assert _invoke(tool, payload="{'a': [1, 2", format="python")["success"] is False


def test_schema_partial_array_and_invalid_required_are_honest(tool):
    schema = {"type": "object", "properties": {"items": {"type": "array", "items": {"type": "integer"}}}, "required": "items"}
    payload = '{"items": [' + ", ".join(str(i) for i in range(60)) + "]}"
    res = _invoke(tool, payload=payload, schema=schema)
    assert res["success"] is True
    checks = {w["check"] for w in res["warnings"]}
    assert {"schema.partial_array_check", "schema.invalid_required"} <= checks


def test_truncation_preserves_errors_and_flags_incomplete(tool):
    entries = [f"'k{i}': datetime.now()" for i in range(600)] + ["'boom': {1, 2}"]
    payload = "{" + ", ".join(entries) + "}"
    res = _invoke(tool, payload=payload)
    assert res["success"] is False
    assert res["truncated"] is True
    assert res["total_findings"] >= 600
    assert res["error_count"] == 1
    assert "payload.set" in _checks(res)
    assert "payload.non_json_object" in {w["check"] for w in res["warnings"]}


def test_set_constructor_is_rejected_and_method_name_is_not(tool):
    res = _invoke(tool, payload="{'tags': set(['a', 'b'])}", format="python")
    assert res["success"] is False
    assert "payload.non_json_literal" in _checks(res)
    ok = _invoke(tool, payload="{'cfg': obj.set('a')}", format="python")
    assert ok["success"] is True


def test_invalid_schema_type_is_reported_not_silently_matched(tool):
    for bad_type in ["String", "int", "dict", [], ["string", 1]]:
        res = _invoke(tool, payload='{"path": ["a.txt"]}', schema={"type": bad_type})
        assert "schema.invalid_type" in {w["check"] for w in res["warnings"]}, bad_type


def test_stream_yields_one_result(tool):
    async def _run():
        return [x async for x in tool.stream({"payload": "{}"})]

    out = asyncio.run(_run())
    assert len(out) == 1
    assert out[0]["success"] is True
