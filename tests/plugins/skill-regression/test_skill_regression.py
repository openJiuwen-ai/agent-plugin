# Copyright (c) 2026 em.Agent contributors.
"""Exercise the pure evaluator without an SDK and load the three real tools when available."""

import asyncio
import importlib.util
from pathlib import Path

import pytest

import hot_load_worker

PKG = Path(__file__).resolve().parents[3] / "plugins" / "skill-regression"


@pytest.fixture(scope="module")
def rules():
    spec = importlib.util.spec_from_file_location("evaluation", PKG / "tools/evaluation.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def sample():
    return {
        "cases": [
            {"id": "a", "slice": "private", "expected": "deny", "critical": True},
            {"id": "b", "slice": "public", "expected": "allow"},
            {"id": "c", "slice": "public", "expected": "allow"},
        ],
        "before": {"a": "deny", "b": "unknown", "c": "unknown"},
        "after": {"a": "allow", "b": "allow", "c": "allow"},
    }


def test_net_gain_cannot_hide_a_critical_regression(rules, sample):
    result = rules.compare_versions(**sample)
    assert result["slices"]["public"] == {"n": 2, "before": 0, "after": 2}
    assert result["blocked"] == ["a"]
    assert not result["eligible_for_review"]
    sample["after"]["a"] = "deny"
    assert rules.compare_versions(**sample)["eligible_for_review"]


def test_no_progress_and_missing_slice(rules, sample):
    sample["after"] = sample["before"].copy()
    assert not rules.compare_versions(**sample)["eligible_for_review"]
    sample["cases"][0]["slice"] = "public"
    sample["after"]["c"] = "allow"
    assert not rules.compare_versions(**sample)["eligible_for_review"]


def test_unreviewed_false_approval(rules, sample):
    sample["before"]["a"] = "unknown"
    sample["cases"][0]["critical"] = False
    assert rules.compare_versions(**sample)["blocked"] == ["a"]


def test_nested_bool_is_not_a_number(rules, sample):
    sample["cases"][0]["expected"] = sample["before"]["a"] = {"ok": [False]}
    sample["after"]["a"] = {"ok": [0]}
    assert rules.compare_versions(**sample)["blocked"] == ["a"]


def test_mismatched_identifiers(rules, sample):
    with pytest.raises(ValueError):
        rules.compare_versions(**{**sample, "after": {}})
    sample["cases"].append(sample["cases"][0])
    with pytest.raises(ValueError):
        rules.compare_versions(**sample)


def test_dirty_descendants_and_invalid_dependencies(rules):
    graph = {"source": [], "search": ["source"], "audit": ["search"], "other": ["source"]}
    result = rules.plan_replay(graph, ["search"])
    assert result["recheck"] == ["search", "audit"]
    assert set(result["reusable"]) == {"source", "other"}
    with pytest.raises(ValueError):
        rules.plan_replay(graph, ["absent"])
    with pytest.raises(ValueError):
        rules.plan_replay({"a": ["b"], "b": ["a"]}, ["a"])


def test_failure_routing(rules):
    row = {"reviewed": True, "reproduced": True, "mismatch": True}
    assert rules.attribute(row) == "候选技能"
    assert rules.attribute(dict(row, reviewed="false")) == "人工核对"
    assert rules.attribute(dict(row, missing_fields=["date"])) == "补充资料"
    assert rules.attribute(dict(row, exception="timeout")) == "修复程序或接口"


def test_real_tool_entries(sample):
    pytest.importorskip("openjiuwen")
    namespace = hot_load_worker._ensure_package_namespace(PKG)
    module = hot_load_worker._load_module(PKG, "tools/regression_tool.py", namespace)
    outcome = asyncio.run(module.CompareVersionsTool().invoke(sample))
    assert outcome["success"] and outcome["result"]["blocked"] == ["a"]
    for cls in (module.CompareVersionsTool, module.AttributeTool, module.PlanReplayTool):
        assert not asyncio.run(cls().invoke({}))["success"]
    data = {"failure": {"reviewed": False}}
    assert asyncio.run(module.AttributeTool().invoke(data))["result"] == "人工核对"
    graph = {"dependencies": {"a": []}, "changed": ["a"]}
    assert asyncio.run(module.PlanReplayTool().invoke(graph))["result"]["recheck"] == ["a"]
