# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""config-encoding-hygiene 行为测试。"""

from __future__ import annotations

import asyncio
import base64
import importlib.util
import json
from pathlib import Path

import pytest

pytest.importorskip("openjiuwen")

REPO_ROOT = Path(__file__).resolve().parents[3]
TOOL_PATH = REPO_ROOT / "plugins" / "config-encoding-hygiene" / "tools" / "check_config_encoding_tool.py"


def _load():
    spec = importlib.util.spec_from_file_location("check_config_encoding_tool_under_test", TOOL_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def tool():
    return _load().CheckConfigEncodingTool()


def _invoke(tool, **kwargs):
    return asyncio.run(tool.invoke(kwargs))


def _checks(result):
    return {item["check"] for item in result["errors"]}


def test_is_real_tool(tool):
    from openjiuwen.core.foundation.tool import Tool

    assert isinstance(tool, Tool)
    assert tool.card.id == "check_config_encoding"


def test_missing_files(tool):
    assert _invoke(tool)["success"] is False
    assert _invoke(tool, files={})["success"] is False


def test_clean_config_passes(tool):
    res = _invoke(tool, files={"manifest.json": '{"id": "ok", "version": "1.0.0"}\n'})
    assert res["success"] is True, res
    assert res["checked_files"] == 1
    assert res["error_count"] == 0


def test_detects_utf8_bom_in_base64(tool):
    raw = b"\xef\xbb\xbf" + '{"id": "ok"}\n'.encode("utf-8")
    res = _invoke(tool, files={"manifest.json": {"base64": base64.b64encode(raw).decode("ascii")}})
    assert res["success"] is False
    assert "utf8_bom" in _checks(res)


def test_detects_gbk_bytes_as_utf8(tool):
    raw = '{"name": "中文配置"}\n'.encode("gbk")
    res = _invoke(tool, files={"cfg.json": {"hex": raw.hex()}})
    assert res["success"] is False
    assert "encoding" in _checks(res)
    assert "GBK" in res["errors"][0]["message"]
    ok = _invoke(tool, files={"cfg.json": {"hex": raw.hex()}}, encoding="gbk")
    assert ok["success"] is True


def test_detects_mixed_line_endings(tool):
    res = _invoke(tool, files={"a.env": "A=1\r\nB=2\n"})
    assert res["success"] is False
    assert "mixed_line_endings" in _checks(res)


def test_detects_unresolved_placeholder_and_allowlist(tool):
    res = _invoke(tool, files={"mcp.json": '{"url": "${API_HOST}"}\n'})
    assert res["success"] is False
    assert "unresolved_placeholder" in _checks(res)
    ok = _invoke(tool, files={"mcp.json": '{"url": "${API_HOST}"}\n'}, allowed_env_vars=["API_HOST"])
    assert ok["success"] is True


def test_detects_dummy_placeholder_as_warning(tool):
    res = _invoke(tool, files={"a.env": 'MODEL_NAME="your-model-name"\n'})
    assert res["success"] is True
    assert res["warnings"][0]["check"] == "dummy_placeholder"


def test_detects_credential_literal_without_crashing_secret_scan(tool):
    dummy = "abcDEF" + "1234567890"
    res = _invoke(tool, files={"a.env": "api_key = '" + dummy + "'\n"})
    assert res["success"] is False
    assert "credential_literal" in _checks(res)


def test_detects_secret_literal(tool):
    aws = "AKIA" + "IOSFODNN7EXAMPLE"
    res = _invoke(tool, files={"a.env": "AWS_ACCESS_KEY_ID=" + aws + "\n"})
    assert res["success"] is False
    assert "secret_literal" in _checks(res)


def test_rejects_unsafe_path(tool):
    res = _invoke(tool, files={"../escape.json": "{}"})
    assert res["success"] is False
    assert "path" in _checks(res)
    assert _invoke(tool, files={"/abs.json": "{}"})["success"] is False
    assert _invoke(tool, files={"C:/evil.json": "{}"})["success"] is False


def test_limits_and_surrogate_degrade(tool):
    many = {f"f{i}.env": "A=1\n" for i in range(201)}
    assert _invoke(tool, files=many)["success"] is False
    assert _invoke(tool, files={"big.json": "x" * 600_000})["success"] is False
    assert _invoke(tool, files={"surrogate.json": "\ud800"})["success"] is False
    assert _invoke(tool, files={"a.json": "{}"}, encoding="utf8")["success"] is True


def test_rejects_invalid_encoding_and_allowed_env_vars(tool):
    assert _invoke(tool, files={"a.json": "{}"}, encoding="utf-16")["success"] is False
    assert _invoke(tool, files={"a.json": "{}"}, allowed_env_vars="HOME")["success"] is False


def test_detects_unquoted_credential_literal(tool):
    dummy = "abcDEF" + "1234567890"
    res = _invoke(tool, files={"a.env": "api_key=" + dummy + "\n"})
    assert res["success"] is False
    assert "credential_literal" in _checks(res)


def test_detects_json_syntax_error(tool):
    res = _invoke(tool, files={"bad.json": '{"a": }\n'})
    assert res["success"] is False
    assert "json_syntax" in _checks(res)


def test_error_contract_on_early_returns(tool):
    for kwargs in ({"files": {}}, {"files": {"a.json": "{}"}, "encoding": "bad"}):
        res = _invoke(tool, **kwargs)
        assert res["success"] is False
        assert "errors" in res and res["errors"]
        assert "warnings" in res and "error_count" in res
    many = {f"f{i}.json": "{}" for i in range(201)}
    res = _invoke(tool, files=many)
    assert res["success"] is False
    assert res["errors"][0]["check"] == "size_limit"


def test_detects_all_common_plaintext_credential_shapes(tool):
    dummy = "abcDEF" + "1234567890"
    for line in (
        "OPENAI_API_KEY=\"" + dummy + "\"",
        "DB_PASSWORD=" + dummy,
        '"client_secret": "' + dummy + '"',
        "api_key=" + dummy,
    ):
        res = _invoke(tool, files={"a.env": line + "\n"})
        assert res["success"] is False, line
        assert {"credential_literal", "secret_literal"} & _checks(res), line


def test_deep_json_and_bom_with_decode_failure(tool):
    res = _invoke(tool, files={"deep.json": "[" * 2000 + "]" * 2000})
    assert res["success"] is False
    assert "json_syntax" in _checks(res)
    raw = b"\xef\xbb\xbf" + '{"name": "中文"}'.encode("gbk")
    res2 = _invoke(tool, files={"bom_gbk.json": {"hex": raw.hex()}})
    assert res2["success"] is False
    assert {"utf8_bom", "encoding"} <= _checks(res2)


def test_credential_in_json_and_padded_base64_and_findings_cap(tool):
    json_cfg = '{"api_key": "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA="}'
    res = _invoke(tool, files={"cfg.json": json_cfg})
    assert "credential_literal" in _checks(res)
    flood = "\n".join("${FILL_ME}" for _ in range(2500))
    res2 = _invoke(tool, files={"flood.env": flood})
    assert len(res2["errors"]) <= 2000


def test_stream_yields_one_result(tool):
    async def _run():
        return [x async for x in tool.stream({"files": {"a.json": "{}"}})]

    out = asyncio.run(_run())
    assert len(out) == 1
    assert out[0]["success"] is True
