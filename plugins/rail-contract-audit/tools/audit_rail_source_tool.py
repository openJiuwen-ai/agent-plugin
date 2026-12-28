# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""Offline AST audit for JiuwenSwarm Rail components.

Pure stdlib; no file writes, no network access, no subprocess, no secrets.
All source text comes from caller-supplied inputs.
"""

from __future__ import annotations

import ast
import json
from typing import Any

from openjiuwen.core.foundation.tool import Tool, ToolCard

RAIL_HOOKS = (
    "before_invoke",
    "after_invoke",
    "before_model_call",
    "after_model_call",
    "before_tool_call",
    "after_tool_call",
    "before_task_iteration",
    "after_task_iteration",
)
FORBIDDEN_ROOT_NAMES = {"artifact_root", "output_root", "workspace_root", "base_output_dir"}
MAX_SOURCE_CHARS = 200_000
MAX_EVENT_LOG_CHARS = 200_000
MAX_FINDINGS = 500


def _string_literal(node: ast.expr | None) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


def _callee_name(func: ast.expr) -> str:
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return ""


def _section_names(call: ast.Call) -> tuple[list[str], bool]:
    """Return (literal section names, has_dynamic_name)."""
    names: list[str] = []
    dynamic = False
    for arg in call.args:
        if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
            names.append(arg.value)
        elif isinstance(arg, ast.Call) and _callee_name(arg.func) == "PromptSection":
            sub_names, sub_dynamic = _section_names(arg)
            names.extend(sub_names)
            dynamic = dynamic or sub_dynamic
        elif isinstance(arg, (ast.Dict, ast.List, ast.Tuple, ast.Set)):
            # 字面量容器是 content 之类的内容参数，不是段名
            continue
        else:
            # 非字面量位置参数（如 self._sec）无法静态确定段名，需动态告警
            dynamic = True
    for kw in call.keywords:
        if kw.arg != "name":
            continue
        val = kw.value
        if isinstance(val, ast.Constant) and isinstance(val.value, str):
            names.append(val.value)
        elif isinstance(val, ast.Call) and _callee_name(val.func) == "PromptSection":
            sub_names, sub_dynamic = _section_names(val)
            names.extend(sub_names)
            dynamic = dynamic or sub_dynamic
        else:
            dynamic = True
    return names, dynamic


def _root_name(node: ast.expr) -> str:
    while isinstance(node, ast.Attribute):
        node = node.value
    return node.id if isinstance(node, ast.Name) else ""


def _audit_source(source: str, findings: list[dict[str, Any]]) -> dict[str, Any]:
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError, RecursionError) as exc:
        findings.append({"severity": "error", "check": "rail.syntax", "line": 0, "message": f"Python 解析失败: {exc}"})
        return {"hooks": [], "sections_added": [], "sections_removed": []}

    classes = [n for n in tree.body if isinstance(n, ast.ClassDef)]
    rail_cls = next((c for c in classes if any(_base_is_rail(b) for b in c.bases)), None)
    if rail_cls is None:
        findings.append({"severity": "error", "check": "rail.base", "line": 0, "message": "未找到继承 Rail 基类的类"})
        return {"hooks": [], "sections_added": [], "sections_removed": []}

    methods = {n.name: n for n in rail_cls.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
    hooks = sorted(set(methods) & set(RAIL_HOOKS))
    if not hooks:
        findings.append({"severity": "error", "check": "rail.hooks", "line": rail_cls.lineno, "message": "未实现任何生命周期钩子（官方 L2 热加载会拒绝）"})

    init = methods.get("__init__")
    if init is not None:
        args = init.args
        positional = [a.arg for a in (*args.posonlyargs, *args.args)][1:]
        required = [a for a, d in zip(positional, [None] * (len(positional) - len(args.defaults)) + list(args.defaults)) if d is None]
        required += [a.arg for a, d in zip(args.kwonlyargs, args.kw_defaults) if d is None]
        if required:
            findings.append({
                "severity": "error",
                "check": "rail.no_arg_init",
                "line": init.lineno,
                "message": f"__init__ 有必填参数 {required}，加载器无法无参构造",
            })

    sections_added: list[str] = []
    sections_removed: list[str] = []
    uninit = methods.get("uninit")
    # 模块顶层与类体内均检查禁止根目录变量与 cwd() 调用
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and node.id in FORBIDDEN_ROOT_NAMES and isinstance(node.ctx, ast.Store):
            findings.append({
                "severity": "error",
                "check": "rail.forbidden_root",
                "line": node.lineno,
                "message": f"禁止自定义根目录变量 {node.id!r}",
            })
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            if isinstance(node.func.value, ast.Name) and node.func.value.id in ("Path", "os") and node.func.attr in ("cwd", "getcwd"):
                findings.append({
                    "severity": "error",
                    "check": "rail.cwd",
                    "line": node.lineno,
                    "message": "禁止 Path.cwd() / os.getcwd()，应使用 get_workspace()",
                })
    for node in ast.walk(rail_cls):
        if isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for target in targets:
                if isinstance(target, ast.Attribute) and target.attr in ("prompt", "messages"):
                    owner = _root_name(target.value)
                    if owner in ("ctx", "context"):
                        findings.append({
                            "severity": "error",
                            "check": "rail.prompt_write",
                            "line": node.lineno,
                            "message": f"禁止直接写 ctx.{target.attr}，应使用 PromptSection",
                        })
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            if node.func.attr in ("append", "extend", "clear", "update", "insert", "pop", "remove"):
                owner = _root_name(node.func.value)
                if isinstance(node.func.value, ast.Attribute) and node.func.value.attr in ("prompt", "messages") and owner in ("ctx", "context"):
                    findings.append({
                        "severity": "error",
                        "check": "rail.prompt_write",
                        "line": node.lineno,
                        "message": f"禁止就地修改 ctx.{node.func.value.attr}，应使用 PromptSection",
                    })
        if isinstance(node, ast.Attribute) and node.attr == "rails":
            if not (isinstance(node.value, ast.Name) and node.value.id in ("self", "cls")):
                findings.append({
                    "severity": "error",
                    "check": "rail.isolation",
                    "line": node.lineno,
                    "message": "禁止读写 agent.rails 或其他 Rail 实例字段",
                })
        if isinstance(node, ast.Call):
            func = node.func
            is_open = (isinstance(func, ast.Name) and func.id == "open") or (
                isinstance(func, ast.Attribute) and func.attr == "open"
            )
            if is_open:
                mode = ""
                for arg in node.args:
                    literal = _string_literal(arg)
                    if literal is not None and literal and set(literal) <= set("rwaxbtU+"):
                        mode = literal
                        break
                for kw in node.keywords:
                    if kw.arg == "mode":
                        mode = _string_literal(kw.value) or ""
                if any(f in mode for f in ("w", "a", "x", "+")) and _contains_package_path(node):
                    findings.append({
                        "severity": "error",
                        "check": "rail.package_write",
                        "line": node.lineno,
                        "message": "禁止用 __file__ 或包内路径写运行时文件，请使用 get_workspace()",
                    })
            if isinstance(func, ast.Attribute):
                if func.attr == "add_section":
                    got, dynamic = _section_names(node)
                    sections_added.extend(got)
                    if dynamic:
                        findings.append({
                            "severity": "warning",
                            "check": "rail.section_dynamic",
                            "line": node.lineno,
                            "message": "add_section 名称非字面量，无法静态判定 uninit 清理对称性",
                        })
                if func.attr == "remove_section" and uninit is not None and _in_node(node, uninit):
                    got, dynamic = _section_names(node)
                    sections_removed.extend(got)
                    if dynamic:
                        findings.append({
                            "severity": "warning",
                            "check": "rail.section_dynamic",
                            "line": node.lineno,
                            "message": "remove_section 名称非字面量，无法静态判定清理完整性",
                        })
        if isinstance(node, (ast.ExceptHandler,)):
            body = node.body
            swallowed = len(body) == 1 and isinstance(body[0], ast.Pass)
            if swallowed or (node.type is None and body and isinstance(body[0], ast.Continue)):
                findings.append({
                    "severity": "warning",
                    "check": "rail.swallowed_exception",
                    "line": node.lineno,
                    "message": "Rail 钩子内静默吞异常，可能导致回调框架难以定位失败",
                })
    leaked = sorted(set(sections_added) - set(sections_removed))
    if leaked:
        findings.append({
            "severity": "error",
            "check": "rail.section_leak",
            "line": rail_cls.lineno,
            "message": f"add_section 注入的 {leaked} 未在 uninit 中 remove_section，可能跨会话泄漏",
        })
    return {"hooks": hooks, "sections_added": sorted(set(sections_added)), "sections_removed": sorted(set(sections_removed))}


def _base_is_rail(node: ast.expr) -> bool:
    text = node.id if isinstance(node, ast.Name) else getattr(node, "attr", "") if isinstance(node, ast.Attribute) else ""
    return text.split(".")[-1] in {"Rail", "BaseRail", "DeepAgentRail"}


def _contains_package_path(node: ast.AST) -> bool:
    return any(isinstance(child, ast.Name) and child.id == "__file__" for child in ast.walk(node))


def _in_node(target: ast.AST, owner: ast.AST) -> bool:
    return any(child is target for child in ast.walk(owner))


class AuditRailSourceTool(Tool):
    """按官方 plugin-spec §5 与 review-checklist 第 5 条审计 Rail 源码。"""

    def __init__(self) -> None:
        super().__init__(
            ToolCard(
                id="audit_rail_source",
                name="audit_rail_source",
                description=(
                    "Rail 契约审计工具：传入 source（Rail 模块的 Python 源码文本）与可选 event_log"
                    "（JSON 事件日志数组或 JSON 字符串），按官方 plugin-spec §5 检查无参构造、生命周期钩子、"
                    "PromptSection 注入与 uninit 清理对称性、ctx.prompt/messages 直写、agent.rails 隔离、"
                    "cwd/包内路径写与静默吞异常；事件日志模式额外核对 AFTER_INVOKE 缺失与回调静默异常。"
                    "只读入参、不写文件、不联网。"
                ),
                input_params={
                    "type": "object",
                    "properties": {
                        "source": {
                            "type": "string",
                            "description": "Rail 模块的 Python 源码文本",
                        },
                        "event_log": {
                            "type": "string",
                            "description": "可选：JSON 事件日志数组或 JSON 字符串",
                        },
                    },
                    "required": ["source"],
                },
            )
        )

    async def invoke(self, inputs: Any, **kwargs: Any) -> dict[str, Any]:
        try:
            return await self._run_audit(inputs)
        except (ValueError, TypeError, RecursionError) as exc:
            return {"success": False, "error": f"Rail 审计失败: {exc}"}

    async def _run_audit(self, inputs: Any) -> dict[str, Any]:
        source = inputs.get("source") if isinstance(inputs, dict) else getattr(inputs, "source", None)
        if not isinstance(source, str) or not source.strip():
            return {"success": False, "error": "缺少必填参数 source"}
        if len(source) > MAX_SOURCE_CHARS:
            return {"success": False, "error": f"source 超过 {MAX_SOURCE_CHARS} 字符上限"}
        event_log = inputs.get("event_log") if isinstance(inputs, dict) else getattr(inputs, "event_log", None)
        entries: list[Any] = []
        if event_log is not None:
            raw_log = event_log if isinstance(event_log, str) else json.dumps(event_log, ensure_ascii=False, default=str)
            if len(raw_log) > MAX_EVENT_LOG_CHARS:
                return {"success": False, "error": f"event_log 超过 {MAX_EVENT_LOG_CHARS} 字符上限"}
            parsed = json.loads(raw_log)
            if not isinstance(parsed, list):
                return {"success": False, "error": "event_log 必须是事件数组"}
            entries = parsed

        findings: list[dict[str, Any]] = []
        summary = _audit_source(source, findings)
        if entries:
            events = [str(e.get("event") or e.get("hook") or "").upper().replace("-", "_") for e in entries if isinstance(e, dict)]
            if "BEFORE_INVOKE" in events and "AFTER_INVOKE" not in events:
                findings.append({
                    "severity": "warning",
                    "check": "event.after_invoke_missing",
                    "line": 0,
                    "message": "事件日志有 BEFORE_INVOKE 但无 AFTER_INVOKE，可能导致 Rail 锁与提示词段泄漏",
                })
            for idx, entry in enumerate(entries):
                if isinstance(entry, dict) and entry.get("exception"):
                    findings.append({
                        "severity": "warning",
                        "check": "event.callback_exception",
                        "line": 0,
                        "message": f"事件日志第 {idx} 条含回调异常 {str(entry.get('exception'))[:120]}",
                    })
        total = len(findings)
        truncated = total > MAX_FINDINGS
        errors = [f for f in findings if f["severity"] == "error"]
        warnings = [f for f in findings if f["severity"] == "warning"]
        if truncated:
            # 优先保留 error，随后 warning，避免 warning 把 error 挤出结果
            findings = (errors + warnings)[:MAX_FINDINGS]
            errors = [f for f in findings if f["severity"] == "error"]
            warnings = [f for f in findings if f["severity"] == "warning"]
        return {
            "success": not errors and not truncated,
            "summary": summary,
            "truncated": truncated,
            "dropped_count": total - len(findings),
            "error_count": len(errors),
            "warning_count": len(warnings),
            "errors": errors,
            "warnings": warnings,
        }

    async def stream(self, inputs: Any, **kwargs: Any):
        yield await self.invoke(inputs, **kwargs)
