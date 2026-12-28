# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""plugin-dependency-graph 行为测试。"""

from __future__ import annotations

import asyncio
import importlib.util
from pathlib import Path

import pytest

pytest.importorskip("openjiuwen")

REPO_ROOT = Path(__file__).resolve().parents[3]
TOOL_PATH = REPO_ROOT / "plugins" / "plugin-dependency-graph" / "tools" / "check_dependency_graph_tool.py"


def _load():
    spec = importlib.util.spec_from_file_location("check_dependency_graph_tool_under_test", TOOL_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def tool():
    return _load().CheckDependencyGraphTool()


def _invoke(tool, **kwargs):
    return asyncio.run(tool.invoke(kwargs))


def _checks(result):
    return {item["check"] for item in result["errors"]}


def test_is_real_tool(tool):
    from openjiuwen.core.foundation.tool import Tool

    assert isinstance(tool, Tool)
    assert tool.card.id == "check_dependency_graph"


def test_missing_plugins(tool):
    assert _invoke(tool)["success"] is False
    assert _invoke(tool, plugins={})["success"] is False


def test_clean_dag_and_topological_order(tool):
    plugins = {
        "base": {"skills": ["lint"]},
        "mid": {"depends_on": ["base"], "tools": ["runner"]},
        "top": {"depends_on": ["mid"], "rails": ["guard"]},
    }
    res = _invoke(tool, plugins=plugins)
    assert res["success"] is True, res
    assert res["cycle_count"] == 0
    assert res["install_order"].index("base") < res["install_order"].index("mid") < res["install_order"].index("top")
    assert res["error_count"] == 0


def test_detects_two_node_cycle(tool):
    plugins = {"a": {"depends_on": ["b"]}, "b": {"depends_on": ["a"]}}
    res = _invoke(tool, plugins=plugins)
    assert res["success"] is False
    assert "dependency.cycle" in _checks(res)
    assert res["cycle_count"] >= 1
    assert res["install_order"] == []


def test_detects_three_node_cycle_and_self_dependency(tool):
    plugins = {
        "a": {"depends_on": ["b"]},
        "b": {"depends_on": ["c"]},
        "c": {"depends_on": ["a", "c"]},
    }
    res = _invoke(tool, plugins=plugins)
    assert res["success"] is False
    assert {"dependency.cycle", "dependency.self", "dependency.unresolvable"} <= _checks(res)


def test_detects_missing_dependency(tool):
    res = _invoke(tool, plugins={"a": {"depends_on": ["ghost"]}})
    assert res["success"] is False
    assert "dependency.missing" in _checks(res)
    assert res["install_order"] == ["a"]


def test_detects_capability_conflict(tool):
    plugins = {
        "p1": {"skills": ["same-skill"], "tools": ["t1"]},
        "p2": {"skills": ["same-skill"], "tools": ["t2"]},
    }
    res = _invoke(tool, plugins=plugins)
    assert res["success"] is True
    assert res["warning_count"] == 1
    assert res["warnings"][0]["check"] == "capability.conflict"
    assert res["warnings"][0]["capability"] == "skills:same-skill"


def test_invalid_types(tool):
    assert _invoke(tool, plugins={"a": 123})["success"] is False
    assert "plugin.meta" in _checks(_invoke(tool, plugins={"a": 123}))
    assert _invoke(tool, plugins={"a": {"depends_on": "b"}})["success"] is False
    assert "depends_on.type" in _checks(_invoke(tool, plugins={"a": {"depends_on": "b"}}))
    assert _invoke(tool, plugins={"a": {"tools": [1]}})["success"] is False


def test_long_cycle_truncation_is_explicit(tool):
    n = 22
    plugins = {f"p{i}": {"depends_on": [f"p{(i + 1) % n}"]} for i in range(n)}
    res = _invoke(tool, plugins=plugins)
    assert res["success"] is False
    assert "dependency.cycle_truncated" in _checks(res)
    assert res["cycle_count"] == 0


def test_limits_degrade_without_crash(tool):
    too_many = {f"p{i}": {} for i in range(501)}
    assert _invoke(tool, plugins=too_many)["success"] is False
    dense = {f"p{i}": {"depends_on": [f"p{j}" for j in range(100) if j != i]} for i in range(100)}
    res = _invoke(tool, plugins=dense)
    assert res["success"] is False
    assert res["cycle_count"] <= 500


def test_stream_yields_one_result(tool):
    async def _run():
        return [x async for x in tool.stream({"plugins": {"a": {}}})]

    out = asyncio.run(_run())
    assert len(out) == 1
    assert out[0]["success"] is True
