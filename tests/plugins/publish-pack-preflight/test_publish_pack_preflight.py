# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""publish-pack-preflight 行为测试。"""

from __future__ import annotations

import asyncio
import base64
import importlib.util
from pathlib import Path

import pytest

pytest.importorskip("openjiuwen")

REPO_ROOT = Path(__file__).resolve().parents[3]
TOOL_PATH = REPO_ROOT / "plugins" / "publish-pack-preflight" / "tools" / "check_publish_pack_tool.py"


def _load():
    spec = importlib.util.spec_from_file_location("check_publish_pack_tool_under_test", TOOL_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def tool():
    return _load().CheckPublishPackTool()


def _invoke(tool, **kwargs):
    return asyncio.run(tool.invoke(kwargs))


def _checks(result):
    return {item["check"] for item in result["errors"]}


def test_is_real_tool(tool):
    from openjiuwen.core.foundation.tool import Tool

    assert isinstance(tool, Tool)
    assert tool.card.id == "check_publish_pack"


def test_missing_files(tool):
    assert _invoke(tool)["success"] is False
    assert _invoke(tool, files={})["success"] is False


def test_clean_manifest_passes(tool):
    res = _invoke(tool, files={
        "manifest.json": '{"id": "demo", "version": "1.0.0"}\n',
        "README.md": "# Demo\n",
        "tools/demo_tool.py": "print('hello')\n",
    })
    assert res["success"] is True, res
    assert res["file_count"] == 3
    assert res["projected_zip_bytes"] > 0
    assert res["projected_zip_bytes"] <= res["max_zip_bytes"]


def test_detects_high_compression_ratio(tool):
    res = _invoke(tool, files={"assets/blank.txt": "A" * 100_000})
    assert res["success"] is False
    assert "compression_ratio" in _checks(res)
    assert any(e["ratio"] > 50 for e in res["errors"])
    small = _invoke(tool, files={"assets/tiny.txt": "A" * 900})
    assert small["success"] is False
    assert "compression_ratio" in _checks(small)


def test_detects_official_pr_check_secret_pattern(tool):
    dummy = "1234567890" + "abcdef1234"
    res = _invoke(tool, files={"README.md": 'api_key = "' + dummy + '"\n'})
    assert res["success"] is False
    assert "secret_content" in _checks(res)


def test_env_templates_allowed_and_surrogate_rejected(tool):
    res = _invoke(tool, files={".env.example": "API_HOST=${API_HOST}\n"})
    assert res["success"] is True
    assert _invoke(tool, files={"a.txt": "\ud800"})["success"] is False
    assert _invoke(tool, files={"a\ud800b.txt": "x"})["success"] is False
    assert _invoke(tool, files={"a.txt": "x"}, max_zip_bytes=0)["success"] is False
    assert _invoke(tool, files={"a.txt": "x"}, max_compression_ratio=0)["success"] is False


def test_case_insensitive_duplicate_and_zip_prefix(tool):
    res = _invoke(tool, files={"a/b.txt": "x", "A/B.txt": "y"})
    assert res["success"] is False
    assert "path.duplicate" in _checks(res)
    clean = _invoke(tool, files={"demo-plugin/README.md": "# Demo\n"}, plugin_id="demo-plugin")
    assert clean["success"] is True
    flat = _invoke(tool, files={"README.md": "# Demo\n"}, plugin_id="demo-plugin")
    assert flat["success"] is True
    assert flat["projected_zip_bytes"] >= clean["projected_zip_bytes"]


def test_detects_zip_budget(tool):
    res = _invoke(tool, files={"blob.bin": {"base64": base64.b64encode(b"\x01\x02\x03" * 1000).decode("ascii")}}, max_zip_bytes=100)
    assert res["success"] is False
    assert "zip_budget" in _checks(res)


def test_detects_path_traversal_and_absolute(tool):
    for bad in ("../escape.json", "/abs.json", "C:/evil.json", "a/../../b.json", "a\x00b.txt"):
        res = _invoke(tool, files={bad: "x"})
        assert res["success"] is False, bad
        assert "path.excluded" in _checks(res), bad


def test_detects_blacklist_dirs_and_secret_files(tool):
    for bad in ("tests/test_a.py", "tools/__pycache__/a.pyc", ".env", "id_rsa", "a.key", "credentials.json"):
        res = _invoke(tool, files={bad: "x"})
        assert res["success"] is False, bad
        assert "path.excluded" in _checks(res), bad


def test_detects_duplicate_paths(tool):
    res = _invoke(tool, files={"a/b.txt": "x", "a\\b.txt": "y"})
    assert res["success"] is False
    assert "path.duplicate" in _checks(res)


def test_detects_secret_content(tool):
    aws = "AKIA" + "IOSFODNN7EXAMPLE"
    res = _invoke(tool, files={"a.env": "AWS_ACCESS_KEY_ID=" + aws + "\n"})
    assert res["success"] is False
    assert "secret_content" in _checks(res)


def test_detects_depth_limit(tool):
    path = "/".join(f"d{i}" for i in range(34)) + "/f.txt"
    res = _invoke(tool, files={path: "x"})
    assert res["success"] is False
    assert "path.excluded" in _checks(res)


def test_hex_and_base64_content(tool):
    res = _invoke(tool, files={
        "a.txt": {"base64": base64.b64encode(b"hello").decode("ascii")},
        "b.txt": {"hex": b"world".hex()},
    })
    assert res["success"] is True
    assert res["file_count"] == 2


def test_invalid_content_shape(tool):
    assert _invoke(tool, files={"a.txt": 123})["success"] is False
    assert _invoke(tool, files={"a.txt": {"base64": "!!!not-b64!!!"}})["success"] is False


def test_stream_yields_one_result(tool):
    async def _run():
        return [x async for x in tool.stream({"files": {"a.txt": "ok"}})]

    out = asyncio.run(_run())
    assert len(out) == 1
    assert out[0]["success"] is True
