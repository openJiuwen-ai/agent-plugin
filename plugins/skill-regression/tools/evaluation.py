# Copyright (c) 2026 em.Agent contributors. See ../LICENSE.
"""Evaluate recorded outcomes without executing candidate skills."""

import json
from collections import defaultdict
from graphlib import CycleError, TopologicalSorter


def _canonical(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False)


def plan_replay(dependencies: dict, changed: list[str]) -> dict:
    """Describe an invalidation only. Do not execute arbitrary caller-supplied steps."""
    if (
        not isinstance(dependencies, dict)
        or not dependencies
        or not isinstance(changed, list)
        or any(
            not isinstance(k, str)
            or not k
            or not isinstance(v, list)
            or any(not isinstance(dep, str) or dep not in dependencies for dep in v)
            for k, v in dependencies.items()
        )
        or any(
            not isinstance(node, str) or node not in dependencies for node in changed
        )
    ):
        raise ValueError("请提供完整的节点、依赖和变动节点")
    try:
        order = list(TopologicalSorter(dependencies).static_order())
    except CycleError as exc:
        raise ValueError("任务之间存在循环依赖") from exc
    dirty = set(changed)
    for node in order:
        if dirty.intersection(dependencies[node]):
            dirty.add(node)
    return {
        "recheck": [n for n in order if n in dirty],
        "reusable": [n for n in order if n not in dirty],
    }


def attribute(failure: dict) -> str:
    """Only reproducible parsing defects qualify for a skill change."""
    if not isinstance(failure, dict) or not failure:
        raise ValueError("请提供待核查的失败记录")
    if failure.get("missing_fields"):
        return "补充资料"
    if failure.get("exception") or failure.get("invalid_input"):
        return "修复程序或接口"
    if (
        failure.get("reviewed") is True
        and failure.get("reproduced") is True
        and failure.get("mismatch") is True
    ):
        return "候选技能"
    return "人工核对"


def _evaluate(cases, baseline, candidate):
    """Protect every slice and each safety case, independently from aggregate gains."""
    slices = defaultdict(lambda: {"n": 0, "before": 0, "after": 0})
    categories = defaultdict(lambda: {"n": 0, "before": 0, "after": 0})
    severity = defaultdict(lambda: {"n": 0, "before": 0, "after": 0})
    regressions = []
    seen = set()
    for case in cases:
        if (
            not isinstance(case.get("id"), str)
            or not case["id"].strip()
            or case["id"] in seen
            or not isinstance(case.get("slice"), str)
            or not case["slice"].strip()
            or type(case.get("critical", False)) is not bool
            or "expected" not in case
        ):
            raise ValueError("请为验收用例提供唯一编号和切片")
        seen.add(case["id"])
        before = baseline(case["input"])
        after = candidate(case["input"])
        # Compare serialized JSON including nested types (False and 0 differ).
        expected = _canonical(case["expected"])
        was_correct = _canonical(before) == expected
        is_correct = _canonical(after) == expected
        for group in (
            slices[case["slice"]],
            categories[case.get("rule_type", str(case["expected"]))],
            severity["critical" if case.get("critical") else "normal"],
        ):
            group["n"] += 1
            group["before"] += was_correct
            group["after"] += is_correct
        if not is_correct and (
            case.get("critical") or after == "allow" or was_correct
        ):
            regressions.append(case["id"])
    improved = any(row["after"] > row["before"] for row in slices.values())
    passed = (
        len(slices) >= 2
        and improved
        and not regressions
        and all(row["after"] >= row["before"] for row in slices.values())
    )
    return {
        "slices": dict(slices),
        "rule_types": dict(categories),
        "severity": dict(severity),
        "blocked": regressions,
        "eligible_for_review": passed,
    }


def compare_versions(cases: list[dict], before: dict, after: dict) -> dict:
    """Compare supplied results by immutable case ID. Never execute candidate code."""
    if (
        not isinstance(cases, list)
        or not cases
        or not isinstance(before, dict)
        or not isinstance(after, dict)
    ):
        raise ValueError("请提供验收用例和两版结果")
    if not all(isinstance(c, dict) and isinstance(c.get("id"), str) for c in cases):
        raise ValueError("每个用例都需要字符串编号")
    ids = {case["id"] for case in cases}
    if before.keys() != ids or after.keys() != ids:
        raise ValueError("两版结果必须覆盖同一组用例编号")
    return _evaluate(
        [dict(c, input=c["id"]) for c in cases], before.__getitem__, after.__getitem__
    )
