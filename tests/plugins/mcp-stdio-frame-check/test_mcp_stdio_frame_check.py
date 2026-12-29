# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""mcp-stdio-frame-check 行为测试。"""

from __future__ import annotations

import asyncio
import base64
import importlib.util
import json
from pathlib import Path

import pytest

pytest.importorskip("openjiuwen")

REPO_ROOT = Path(__file__).resolve().parents[3]
TOOL_PATH = REPO_ROOT / "plugins" / "mcp-stdio-frame-check" / "tools" / "check_mcp_stdio_frames_tool.py"


def _load():
    spec = importlib.util.spec_from_file_location("check_mcp_stdio_frames_tool_under_test", TOOL_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def tool():
    return _load().CheckMcpStdioFramesTool()


def _invoke(tool, **kwargs):
    return asyncio.run(tool.invoke(kwargs))


def _frame(obj):
    return json.dumps(obj, ensure_ascii=False)


def _tools_result(tools, cursor=None):
    res = {"jsonrpc": "2.0", "id": 1, "result": {"tools": tools}}
    if cursor:
        res["result"]["nextCursor"] = cursor
    return _frame(res)


def _tool_def(name, schema=None):
    return {
        "name": name,
        "description": name,
        "inputSchema": schema or {"type": "object", "properties": {}},
    }


def _checks(result):
    return {item["check"] for item in result["errors"]}


def test_is_real_tool(tool):
    from openjiuwen.core.foundation.tool import Tool

    assert isinstance(tool, Tool)
    assert tool.card.id == "check_mcp_stdio_frames"


def test_missing_capture(tool):
    assert _invoke(tool)["success"] is False


def test_invalid_expected_tool_names(tool):
    capture = _frame({"jsonrpc": "2.0", "id": 1, "result": {}})
    res = _invoke(tool, capture=capture, expected_tool_names="bad")
    assert res["success"] is False
    assert res["errors"][0]["check"] == "capture.param"


def test_clean_capture_passes(tool):
    capture = "\n".join([
        _frame({"jsonrpc": "2.0", "id": 1, "method": "initialize"}),
        _tools_result([_tool_def("alpha"), _tool_def("beta")]),
    ])
    res = _invoke(tool, capture=capture, expected_tool_names=["alpha", "beta"])
    assert res["success"] is True, res
    assert res["stats"]["parsed_frames"] == 2
    assert res["discovered_tools"] == ["alpha", "beta"]
    assert res["next_cursors"] == []
    assert res["unresolved_cursors"] == []
    assert res["stats"]["contaminated_lines"] == 0


def test_detects_log_contamination(tool):
    capture = "\n".join([
        "2026-12-28 INFO starting mcp server",
        _frame({"jsonrpc": "2.0", "id": 1, "result": {}}),
    ])
    res = _invoke(tool, capture=capture)
    assert res["success"] is False
    assert "frame.contamination" in _checks(res)
    assert res["errors"][0]["line"] == 1
    assert res["stats"]["contaminated_lines"] == 1


def test_detects_malformed_line(tool):
    capture = _frame({"jsonrpc": "2.0", "id": 1, "result": {}}) + "\n{broken json\n"
    res = _invoke(tool, capture=capture)
    assert res["success"] is False
    assert "frame.malformed" in _checks(res)


def test_detects_missing_jsonrpc_version(tool):
    res = _invoke(tool, capture=_frame({"id": 1, "result": {}}))
    assert res["success"] is False
    assert "frame.jsonrpc" in _checks(res)


def test_detects_duplicate_tool_names(tool):
    capture = _tools_result([_tool_def("alpha"), _tool_def("alpha")])
    res = _invoke(tool, capture=capture)
    assert res["success"] is False
    assert "tools.duplicate" in _checks(res)


def test_detects_invalid_input_schema(tool):
    capture = _tools_result([_tool_def("alpha", schema={"type": "string"})])
    res = _invoke(tool, capture=capture)
    assert res["success"] is False
    assert "tools.inputSchema" in _checks(res)


def test_detects_next_cursor_and_missing_expected_tools(tool):
    capture = _tools_result([_tool_def("alpha")], cursor="page-2")
    res = _invoke(tool, capture=capture, expected_tool_names=["alpha", "beta"])
    assert res["success"] is False
    checks = _checks(res)
    assert "pagination.next_cursor" in checks
    assert "pagination.missing_tools" in checks
    assert res["next_cursors"] == ["page-2"]


def test_base64_utf8_bytes_capture(tool):
    raw = (_tools_result([_tool_def("中文工具")]) + "\n").encode("utf-8")
    res = _invoke(tool, capture=base64.b64encode(raw).decode("ascii"), encoding="utf-8")
    assert res["success"] is True, res
    assert res["discovered_tools"] == ["中文工具"]


def test_detects_gbk_bytes_decoded_as_utf8(tool):
    raw = (_tools_result([_tool_def("中文工具")]) + "\n").encode("gbk")
    res = _invoke(tool, capture=base64.b64encode(raw).decode("ascii"), encoding="utf-8")
    assert res["success"] is False
    assert res["check"] == "encoding"
    ok = _invoke(tool, capture=base64.b64encode(raw).decode("ascii"), encoding="gbk")
    assert ok["success"] is True


def test_batch_frames(tool):
    capture = _frame([
        {"jsonrpc": "2.0", "id": 1, "result": {}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
    ])
    res = _invoke(tool, capture=capture)
    assert res["success"] is True
    assert res["stats"]["parsed_frames"] == 1
    assert res["stats"]["lines"] == 1


def test_multipage_complete_capture_passes(tool):
    capture = "\n".join([
        _tools_result([_tool_def("alpha")], cursor="page-2"),
        _frame({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {"cursor": "page-2"}}),
        _tools_result([_tool_def("beta")]),
    ])
    res = _invoke(tool, capture=capture, expected_tool_names=["alpha", "beta"])
    assert res["success"] is True, res
    assert res["unresolved_cursors"] == []
    assert res["discovered_tools"] == ["alpha", "beta"]


def test_cursor_followup_request_without_result_page_is_not_false_positive(tool):
    capture = "\n".join([
        _tools_result([_tool_def("alpha")], cursor="page-2"),
        _frame({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {"cursor": "page-2"}}),
    ])
    res = _invoke(tool, capture=capture)
    assert res["success"] is True, res
    assert res["unresolved_cursors"] == []


def test_plain_text_hex_like_word_is_not_misdecoded(tool):
    res = _invoke(tool, capture="DEAD", format="text")
    assert res["success"] is False
    assert res["decoded_as"] == "text"
    assert res["errors"][0]["check"] == "frame.malformed"


def test_hex_format_capture(tool):
    raw = (_tools_result([_tool_def("alpha")]) + "\n").encode("utf-8")
    res = _invoke(tool, capture=raw.hex(), encoding="utf-8", format="hex")
    assert res["success"] is True, res
    assert res["decoded_as"] == "hex"


def test_base64_capture_with_contaminated_first_line_is_decoded(tool):
    raw = ("INFO boot starting\n" + _tools_result([_tool_def("alpha")]) + "\n").encode("utf-8")
    res = _invoke(tool, capture=base64.b64encode(raw).decode("ascii"))
    assert res["decoded_as"] == "base64"
    assert res["errors"][0]["check"] == "frame.contamination"


def test_unicode_line_separator_inside_frame(tool):
    capture = _frame({"jsonrpc": "2.0", "id": 1, "result": {"note": "a b"}})
    res = _invoke(tool, capture=capture)
    assert res["success"] is True, res
    assert res["stats"]["lines"] == 1


def test_jsonrpc_error_response_is_warning(tool):
    capture = _frame({"jsonrpc": "2.0", "id": 1, "error": {"code": -32601, "message": "Method not found"}})
    res = _invoke(tool, capture=capture)
    assert res["success"] is True
    assert res["warnings"][0]["check"] == "frame.error_response"


def test_bom_prefixed_capture_is_not_malformed(tool):
    capture = "﻿" + _frame({"jsonrpc": "2.0", "id": 1, "result": {}})
    res = _invoke(tool, capture=capture)
    assert res["success"] is True, res
    assert res["stats"]["parsed_frames"] == 1
    assert res["stats"]["malformed_frames"] == 0


def test_empty_capture_is_rejected(tool):
    for capture in ("", "   \n\t "):
        res = _invoke(tool, capture=capture)
        assert res["success"] is False
        assert res["errors"][0]["check"] == "capture.missing"


def test_empty_capture_is_rejected(tool):
    for capture in ("", "   \n\t ", "﻿", "﻿\n"):
        res = _invoke(tool, capture=capture)
        assert res["success"] is False
        assert res["errors"][0]["check"] == "capture.missing"


def test_decode_capture_strips_leading_bom(tool):
    mod = _load()
    frame = _frame({"jsonrpc": "2.0", "id": 1, "result": {}})
    decoded, err, decoded_as = mod._decode_capture("﻿" + frame, "utf-8", "auto")
    assert err is None
    assert decoded_as == "text"
    assert decoded == frame
    assert not decoded.startswith("﻿")


def test_stream_yields_one_result(tool):
    async def _run():
        return [x async for x in tool.stream({"capture": _frame({"jsonrpc": "2.0", "id": 1, "result": {}})})]

    out = asyncio.run(_run())
    assert len(out) == 1
    assert out[0]["success"] is True
