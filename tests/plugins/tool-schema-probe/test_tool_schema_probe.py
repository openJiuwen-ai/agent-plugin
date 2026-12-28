# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""tool-schema-probe 行为测试。"""

from __future__ import annotations

import asyncio
import importlib.util
import json
from pathlib import Path

import pytest

pytest.importorskip("openjiuwen")

REPO_ROOT = Path(__file__).resolve().parents[3]
TOOL_PATH = REPO_ROOT / "plugins" / "tool-schema-probe" / "tools" / "probe_tool_schema_tool.py"


def _load():
    spec = importlib.util.spec_from_file_location("probe_tool_schema_tool_under_test", TOOL_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def tool():
    return _load().ProbeToolSchemaTool()


def _invoke(tool, **kwargs):
    return asyncio.run(tool.invoke(kwargs))


def _checks(result):
    return {item["check"] for item in result["errors"]}


def _good_schema():
    return {
        "type": "object",
        "properties": {
            "name": {"type": "string", "description": "名称"},
            "count": {"type": "integer", "enum": [1, 2, 3]},
        },
        "required": ["name"],
    }


def test_is_real_tool(tool):
    from openjiuwen.core.foundation.tool import Tool

    assert isinstance(tool, Tool)
    assert tool.card.id == "probe_tool_schema"


def test_missing_schema(tool):
    assert _invoke(tool)["success"] is False


def test_clean_schema_and_samples_pass(tool):
    res = _invoke(tool, schema=_good_schema(), samples=[{"name": "a", "count": 2}])
    assert res["success"] is True, res
    assert res["stats"]["checked_samples"] == 1
    assert res["error_count"] == 0


def test_detects_non_object_root(tool):
    res = _invoke(tool, schema={"type": "string"})
    assert res["success"] is False
    assert "schema.root" in _checks(res)


def test_detects_invalid_type_and_required_drift(tool):
    schema = {"type": "object", "properties": {"a": {"type": "unknown"}}, "required": ["ghost"]}
    res = _invoke(tool, schema=schema)
    assert res["success"] is False
    assert {"schema.type", "schema.required"} <= _checks(res)


def test_detects_typed_additional_properties_drop(tool):
    schema = {"type": "object", "properties": {"ok": {"type": "number"}}, "additionalProperties": {"type": "number"}}
    res = _invoke(tool, schema=schema, samples=[{"ok": 1, "extra": "text"}])
    assert res["success"] is False
    assert "payload.additionalProperties_drop" in _checks(res)
    assert "schema.additionalProperties" in {w["check"] for w in res["warnings"]}


def test_detects_enum_and_type_mismatch(tool):
    res = _invoke(tool, schema=_good_schema(), samples=[{"name": 123, "count": 99}])
    assert res["success"] is False
    assert {"payload.type_mismatch", "payload.enum_mismatch"} <= _checks(res)


def test_detects_missing_required_sample(tool):
    res = _invoke(tool, schema=_good_schema(), samples=[{}])
    assert res["success"] is False
    assert "payload.missing_required" in _checks(res)


def test_detects_union_type_and_pep604_annotation(tool):
    schema = {"type": "object", "properties": {"x": {"type": ["integer", "string"]}}}
    source = "from openjiuwen.core.foundation.tool import tool\n@tool\ndef f(x: int | str | None = None):\n    return x\n"
    res = _invoke(tool, schema=schema, python_source=source)
    assert res["success"] is True
    assert "python_source.union_annotation" in {w["check"] for w in res["warnings"]}
    assert "schema.union_type" in {w["check"] for w in res["warnings"]}


def test_detects_forbidden_property(tool):
    schema = {"type": "object", "properties": {"artifact_root": {"type": "string"}}}
    res = _invoke(tool, schema=schema)
    assert res["success"] is False
    assert "schema.forbidden" in _checks(res)


def test_json_string_schema_and_bad_inputs(tool):
    res = _invoke(tool, schema=json.dumps(_good_schema()), samples=[{"name": "ok"}])
    assert res["success"] is True
    assert _invoke(tool, schema="[broken")["success"] is False
    assert _invoke(tool, schema=_good_schema(), samples="not-list")["success"] is False
    assert _invoke(tool, schema=_good_schema(), python_source=123)["success"] is False


def test_detects_enum_type_bypass_and_items_schema(tool):
    schema = {
        "type": "object",
        "properties": {
            "flag": {"type": "integer", "enum": [0, 1]},
            "rows": {"type": "array", "items": {"type": "object", "properties": {"artifact_root": {"type": "string"}}}},
        },
    }
    res = _invoke(tool, schema=schema, samples=[{"flag": True, "rows": [{"artifact_root": "/tmp"}]}, {"flag": 2, "rows": []}])
    assert res["success"] is False
    assert {"payload.type_mismatch", "payload.enum_mismatch", "schema.forbidden"} <= _checks(res)


def test_detects_additional_properties_false_and_optional_annotation(tool):
    schema = {"type": "object", "properties": {"a": {"type": "string"}}, "additionalProperties": False}
    res = _invoke(tool, schema=schema, samples=[{"a": "ok", "b": 1}])
    assert res["success"] is False
    assert "payload.additionalProperties_forbidden" in _checks(res)
    source = "from typing import Optional\n@tool\ndef f(x: Optional[str] = None):\n    return x\n"
    res2 = _invoke(tool, schema=schema, python_source=source)
    # SKILL.md recommends Optional[T] as the safe fix for `int | str | None`,
    # so it must not keep emitting python_source.union_annotation.
    assert "python_source.union_annotation" not in {w["check"] for w in res2["warnings"]}
    unsafe = "@tool\ndef f(x: int | str | None = None):\n    return x\n"
    res3 = _invoke(tool, schema=schema, python_source=unsafe)
    assert "python_source.union_annotation" in {w["check"] for w in res3["warnings"]}


def test_toolcard_accepts_dict_schema_and_string_additional_properties(tool):
    from openjiuwen.core.common.utils.schema_utils import SchemaUtils

    card = tool.card
    formatted = SchemaUtils.format_with_schema({"schema": _good_schema()}, card.input_params)
    assert formatted["schema"] == _good_schema()
    formatted_str = SchemaUtils.format_with_schema({"schema": "{\"type\": \"object\"}"}, card.input_params)
    assert formatted_str["schema"] == '{"type": "object"}'
    schema = {"type": "object", "properties": {"ok": {"type": "number"}}, "additionalProperties": {"type": "string"}}
    res = _invoke(tool, schema=schema, samples=[{"ok": 1, "extra": "text"}])
    assert res["success"] is False
    assert "payload.additionalProperties_drop" in _checks(res)
    assert "schema.additionalProperties" in {w["check"] for w in res["warnings"]}


def test_union_sample_mismatch_and_optional_union_annotation(tool):
    schema = {"type": "object", "properties": {"x": {"type": ["integer", "string"]}}}
    res = _invoke(tool, schema=schema, samples=[{"x": [1, 2, 3]}])
    assert res["success"] is False
    assert "payload.type_mismatch" in _checks(res)
    source = "from typing import Optional, Union\n@tool\ndef f(x: Optional[Union[int, str]] = None):\n    return x\n"
    res2 = _invoke(tool, schema=schema, python_source=source)
    assert "python_source.union_annotation" in {w["check"] for w in res2["warnings"]}


def test_stream_yields_one_result(tool):
    async def _run():
        return [x async for x in tool.stream({"schema": _good_schema()})]

    out = asyncio.run(_run())
    assert len(out) == 1
    assert out[0]["success"] is True
