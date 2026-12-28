# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""Offline plugin dependency graph analyzer.

Pure stdlib; no file reads/writes, no network access, no subprocess, no secrets.
All dependency data comes from caller-supplied inputs.
"""

from __future__ import annotations

from collections import defaultdict, deque
from typing import Any

from openjiuwen.core.foundation.tool import Tool, ToolCard

MAX_PLUGINS = 500
MAX_DEPENDENCIES = 10_000
MAX_FINDINGS = 500
MAX_CYCLE_DEPTH = 20
MAX_ENUM_STEPS = 200_000
CAPABILITY_KINDS = ("skills", "tools", "rails")


def _find_cycles(graph: dict[str, list[str]]) -> tuple[list[list[str]], bool]:
    """Return (elementary cycles, truncated) via Tarjan SCC + globally bounded DFS."""
    index_counter = [0]
    stacks: list[str] = []
    on_stack: set[str] = set()
    indices: dict[str, int] = {}
    lowlink: dict[str, int] = {}
    sccs: list[list[str]] = []

    def strongconnect(v: str) -> None:
        indices[v] = lowlink[v] = index_counter[0]
        index_counter[0] += 1
        stacks.append(v)
        on_stack.add(v)
        for w in graph.get(v, []):
            if w not in graph:
                continue
            if w not in indices:
                strongconnect(w)
                lowlink[v] = min(lowlink[v], lowlink[w])
            elif w in on_stack:
                lowlink[v] = min(lowlink[v], indices[w])
        if lowlink[v] == indices[v]:
            comp: list[str] = []
            while True:
                w = stacks.pop()
                on_stack.discard(w)
                comp.append(w)
                if w == v:
                    break
            sccs.append(comp)

    for node in graph:
        if node not in indices:
            strongconnect(node)

    cycles: list[list[str]] = []
    seen: set[tuple[str, ...]] = set()
    truncated = False
    steps = 0
    for comp in sccs:
        if len(comp) == 1 and comp[0] not in graph.get(comp[0], []):
            continue
        comp_set = set(comp)
        for start in sorted(comp):
            if steps >= MAX_ENUM_STEPS:
                truncated = True
                break
            stack: list[tuple[str, list[str]]] = [(start, [start])]
            while stack:
                if steps >= MAX_ENUM_STEPS:
                    truncated = True
                    break
                steps += 1
                cur, path = stack.pop()
                for nxt in graph.get(cur, []):
                    if nxt not in comp_set:
                        continue
                    if nxt == start:
                        canonical = tuple(sorted(path))
                        if canonical not in seen:
                            seen.add(canonical)
                            if len(cycles) < MAX_FINDINGS:
                                cycles.append(path + [start])
                            else:
                                truncated = True
                    elif nxt not in path:
                        if len(path) >= MAX_CYCLE_DEPTH:
                            # 到达深度上限说明存在更长的环未枚举，显式标记截断
                            truncated = True
                        else:
                            stack.append((nxt, path + [nxt]))
            if truncated and steps >= MAX_ENUM_STEPS:
                break
        if truncated and steps >= MAX_ENUM_STEPS:
            break
    cycles.sort(key=len)
    return cycles, truncated


class CheckDependencyGraphTool(Tool):
    """离线分析插件依赖图。"""

    def __init__(self) -> None:
        super().__init__(
            ToolCard(
                id="check_dependency_graph",
                name="check_dependency_graph",
                description=(
                    "插件依赖图体检工具：传入 plugins（{插件 id: {'depends_on': [...], 'skills': [...], "
                    "'tools': [...], 'rails': [...]}}），检测循环依赖、自依赖、缺失依赖、"
                    "同名能力冲突，并返回拓扑安装顺序 install_order。"
                    "只读入参、不写文件、不联网。"
                ),
                input_params={
                    "type": "object",
                    "properties": {
                        "plugins": {
                            "type": "object",
                            "description": "插件 id 到依赖与能力声明的映射",
                        },
                    },
                    "required": ["plugins"],
                },
            )
        )

    async def invoke(self, inputs: Any, **kwargs: Any) -> dict[str, Any]:
        try:
            return await self._run_check(inputs)
        except (ValueError, TypeError, RecursionError) as exc:
            return {"success": False, "error": f"依赖图体检失败: {exc}"}

    async def _run_check(self, inputs: Any) -> dict[str, Any]:
        plugins = inputs.get("plugins") if isinstance(inputs, dict) else getattr(inputs, "plugins", None)
        if not isinstance(plugins, dict) or not plugins:
            return {"success": False, "error": "缺少必填参数 plugins（非空对象）"}
        if len(plugins) > MAX_PLUGINS:
            return {"success": False, "error": f"插件数超过 {MAX_PLUGINS} 上限"}

        findings: list[dict[str, Any]] = []
        graph: dict[str, list[str]] = {}
        providers: dict[tuple[str, str], list[str]] = defaultdict(list)
        dep_count = 0
        for pid, meta in plugins.items():
            if not isinstance(pid, str) or not pid.strip():
                findings.append({"severity": "error", "check": "plugin.id", "message": "插件 id 必须是非空字符串"})
                continue
            if not isinstance(meta, dict):
                findings.append({"severity": "error", "check": "plugin.meta", "plugin": pid, "message": "插件条目必须是对象"})
                continue
            deps: list[str] = []
            raw_deps = meta.get("depends_on", meta.get("dependencies", []))
            if raw_deps is None:
                raw_deps = []
            if not isinstance(raw_deps, list) or not all(isinstance(d, str) for d in raw_deps):
                findings.append({"severity": "error", "check": "depends_on.type", "plugin": pid, "message": "depends_on 必须是字符串数组"})
            else:
                deps = sorted(set(raw_deps))
                for dep in deps:
                    dep_count += 1
                    if dep_count > MAX_DEPENDENCIES:
                        return {"success": False, "error": f"依赖总数超过 {MAX_DEPENDENCIES} 上限"}
                    if dep == pid:
                        findings.append({"severity": "error", "check": "dependency.self", "plugin": pid, "message": f"插件 {pid!r} 自依赖"})
                    elif dep not in plugins:
                        findings.append({"severity": "error", "check": "dependency.missing", "plugin": pid, "message": f"依赖 {dep!r} 未在 plugins 中声明"})
            graph[pid] = deps
            for kind in CAPABILITY_KINDS:
                caps = meta.get(kind, [])
                if caps is None:
                    caps = []
                if not isinstance(caps, list) or not all(isinstance(c, str) for c in caps):
                    findings.append({"severity": "error", "check": "capability.type", "plugin": pid, "message": f"{kind} 必须是字符串数组"})
                    continue
                for cap in caps:
                    providers[(kind, cap)].append(pid)

        cycles, cycles_truncated = _find_cycles(graph)
        for cycle in cycles:
            findings.append({"severity": "error", "check": "dependency.cycle", "message": "检测到循环依赖: " + " -> ".join(cycle)})
        if cycles_truncated:
            findings.append({
                "severity": "error",
                "check": "dependency.cycle_truncated",
                "message": "循环枚举达到搜索上限，仅列举部分环；请拆分依赖图后重试",
            })
        for (kind, cap), owners in providers.items():
            unique = sorted(set(owners))
            if len(unique) > 1:
                findings.append({
                    "severity": "warning",
                    "check": "capability.conflict",
                    "capability": f"{kind}:{cap}",
                    "message": f"能力 {kind}:{cap} 由多个插件提供，可能冲突: {unique}",
                })

        indegree = {pid: 0 for pid in graph}
        dependents: dict[str, list[str]] = defaultdict(list)
        for pid, deps in graph.items():
            for dep in deps:
                if dep in graph and dep != pid:
                    indegree[pid] += 1
                    dependents[dep].append(pid)
        queue = deque(sorted(pid for pid, deg in indegree.items() if deg == 0))
        install_order: list[str] = []
        while queue:
            cur = queue.popleft()
            install_order.append(cur)
            for nxt in sorted(dependents[cur]):
                indegree[nxt] -= 1
                if indegree[nxt] == 0:
                    queue.append(nxt)
        if len(install_order) < len(graph):
            findings.append({
                "severity": "error",
                "check": "dependency.unresolvable",
                "message": f"仅 {len(install_order)}/{len(graph)} 个插件可排出拓扑顺序（存在循环依赖）",
            })

        errors = [f for f in findings if f["severity"] == "error"]
        warnings = [f for f in findings if f["severity"] == "warning"]
        return {
            "success": not errors,
            "plugin_count": len(graph),
            "cycle_count": len(cycles),
            "install_order": install_order,
            "error_count": len(errors),
            "warning_count": len(warnings),
            "errors": errors[:MAX_FINDINGS],
            "warnings": warnings[:MAX_FINDINGS],
        }

    async def stream(self, inputs: Any, **kwargs: Any):
        yield await self.invoke(inputs, **kwargs)
