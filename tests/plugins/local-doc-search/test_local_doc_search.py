# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""local-doc-search 行为测试：真实导入 openjiuwen 运行时执行 SearchLocalDocsTool。

无 openjiuwen 环境时整体跳过（CI 的 hot-load 节点负责全量执行）。
"""

from __future__ import annotations

import asyncio
import importlib.util
from pathlib import Path

import pytest

pytest.importorskip("openjiuwen")

REPO_ROOT = Path(__file__).resolve().parents[3]
TOOL_PATH = REPO_ROOT / "plugins" / "local-doc-search" / "tools" / "search_local_docs_tool.py"


@pytest.fixture(scope="module")
def tool_module():
    spec = importlib.util.spec_from_file_location("search_local_docs_tool_under_test", TOOL_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def corpus(tmp_path):
    (tmp_path / "guide.md").write_text(
        "# 部署指南\n第一步：配置插件热加载\n第二步：重启服务\n", encoding="utf-8"
    )
    (tmp_path / "config.py").write_text(
        "request_timeout = 30\nmax_request_concurrency = 10000\n", encoding="utf-8"
    )
    ignored = tmp_path / ".git"
    ignored.mkdir()
    (ignored / "secret.md").write_text("插件热加载 绝不命中", encoding="utf-8")
    binary = tmp_path / "blob.md"
    binary.write_bytes(b"\x00\x01\x02plugin hot load")
    return tmp_path


def _invoke(tool_module, payload):
    tool = tool_module.SearchLocalDocsTool()
    return asyncio.run(tool.invoke(payload))


def test_ranks_chinese_query_and_excludes_ignored_dirs(tool_module, corpus):
    res = _invoke(tool_module, {"doc_dir": str(corpus), "query": "插件热加载"})
    assert res["success"] is True
    assert res["scanned_files"] == 2
    assert res["total_matches"] == 1
    assert Path(res["results"][0]["path"]).name == "guide.md"
    assert res["results"][0]["line"] == 2
    assert "配置插件热加载" in res["results"][0]["snippet"]
    assert res["results"][0]["score"] > 0


def test_ranks_ascii_query_and_line_number(tool_module, corpus):
    res = _invoke(tool_module, {"doc_dir": str(corpus), "query": "request_timeout"})
    assert res["success"] is True
    assert len(res["results"]) == 1
    assert Path(res["results"][0]["path"]).name == "config.py"
    assert res["results"][0]["line"] == 1
    assert "request_timeout = 30" in res["results"][0]["snippet"]


def test_suffix_filter_and_max_results(tool_module, corpus):
    res = _invoke(
        tool_module,
        {"doc_dir": str(corpus), "query": "配置", "suffixes": [".py"], "max_results": 1},
    )
    assert res["success"] is True
    assert res["scanned_files"] == 1
    assert res["results"] == []


def test_missing_params_degrade(tool_module, corpus):
    r1 = _invoke(tool_module, {"query": "x"})
    assert r1["success"] is False and "doc_dir" in r1["error"]
    r2 = _invoke(tool_module, {"doc_dir": str(corpus)})
    assert r2["success"] is False and "query" in r2["error"]


def test_relative_and_missing_dir_degrade(tool_module, corpus):
    r1 = _invoke(tool_module, {"doc_dir": "relative/path", "query": "x"})
    assert r1["success"] is False and "绝对路径" in r1["error"]
    r2 = _invoke(tool_module, {"doc_dir": str(corpus / "nope"), "query": "x"})
    assert r2["success"] is False and "不存在" in r2["error"]


def test_empty_corpus_reports_note(tool_module, tmp_path):
    res = _invoke(tool_module, {"doc_dir": str(tmp_path), "query": "hello"})
    assert res["success"] is True
    assert res["results"] == []
    assert res["note"]


def test_invalid_numeric_and_suffix_params_degrade(tool_module, corpus):
    r1 = _invoke(tool_module, {"doc_dir": str(corpus), "query": "x", "max_results": "abc"})
    assert r1["success"] is False and "整数" in r1["error"]
    r2 = _invoke(tool_module, {"doc_dir": str(corpus), "query": "x", "suffixes": ".md"})
    assert r2["success"] is False and "suffixes" in r2["error"]
    r3 = _invoke(tool_module, {"doc_dir": str(corpus), "query": "x", "suffixes": [".md", 3]})
    assert r3["success"] is False and "suffixes" in r3["error"]


def test_stream_yields_same_result(tool_module, corpus):
    tool = tool_module.SearchLocalDocsTool()

    async def _collect():
        return [chunk async for chunk in tool.stream(
            {"doc_dir": str(corpus), "query": "request_timeout"}
        )]

    chunks = asyncio.run(_collect())
    assert len(chunks) == 1
    assert chunks[0]["success"] is True
    assert chunks[0]["results"][0]["line"] == 1
