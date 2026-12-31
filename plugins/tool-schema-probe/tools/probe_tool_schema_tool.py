# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""Offline JSON Schema probe for tool input contracts (explicit ``type: object`` root).

Pure stdlib; no file writes, no network access, no subprocess, no secrets.
All data comes from caller-supplied inputs.
"""

from __future__ import annotations

import ast
import json
import re
from typing import Any
from openjiuwen.core.foundation.tool import Tool, ToolCard

VALID_TYPES = {"object", "array", "string", "integer", "number", "boolean", "null"}
FORBIDDEN_OUTPUT_PARAMS = {"artifact_root", "output_root", "workspace_root", "base_output_dir", "absolute_path"}
MAX_SCHEMA_DEPTH = 20
MAX_ARRAY_SAMPLES = 50


def _annotation_union_branches(ann: ast.AST) -> tuple[set[str], bool, bool]:
    """Return (non-None branch names, has_none, is_union) for a type annotation.

    SKILL.md recommends ``Optional[T]`` and ``Union[int, str]`` as safe fixes
    (at most two branches total). Warn only on unions with more than two
    branches, e.g. ``int | str | None`` or ``Optional[Union[int, str]]``, so
    docs, detector and tests agree (agent-core#4507).
    """
    if isinstance(ann, ast.BinOp) and isinstance(ann.op, ast.BitOr):
        left_types, left_none, _ = _annotation_union_branches(ann.left)
        right_types, right_none, _ = _annotation_union_branches(ann.right)
        return left_types | right_types, left_none or right_none, True
    if isinstance(ann, ast.Subscript):
        base = ann.value
        name = base.id if isinstance(base, ast.Name) else (base.attr if isinstance(base, ast.Attribute) else "")
        if name in ("Optional", "Union"):
            inner = ann.slice
            if isinstance(inner, ast.Tuple):
                types: set[str] = set()
                has_none = False
                for elt in inner.elts:
                    sub_types, sub_none, _ = _annotation_union_branches(elt)
                    types |= sub_types
                    has_none = has_none or sub_none
                return types, has_none or name == "Optional", True
            sub_types, sub_none, _ = _annotation_union_branches(inner)
            return sub_types, sub_none or name == "Optional", True
    text = ast.unparse(ann)
    if text == "None":
        return set(), True, False
    return {text}, False, False


def _union_annotation_risk(ann: ast.AST) -> bool:
    """Return True when a Python annotation matches the @tool union misdetection.

    SKILL.md recommends ``Optional[T]`` and ``Union[int, str]`` as safe fixes
    (both have at most two branches total). Warn only when the union has more
    than two branches, e.g. ``int | str | None`` or ``Optional[Union[int, str]]``,
    so docs, detector and tests agree (agent-core#4507).
    """
    types, has_none, is_union = _annotation_union_branches(ann)
    return is_union and len(types) + int(has_none) > 2


def _same_json_value(a: Any, b: Any) -> bool:
    """Type-sensitive JSON equality so True != 1 and 1 != 1.0 for enum checks."""
    if isinstance(a, bool) or isinstance(b, bool):
        return isinstance(a, bool) and isinstance(b, bool) and a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return type(a) is type(b) and a == b
    return type(a) is type(b) and a == b


def _type_matches(value: Any, expected: str) -> bool:
    if expected == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected == "boolean":
        return isinstance(value, bool)
    if expected == "null":
        return value is None
    if expected == "string":
        return isinstance(value, str)
    if expected == "array":
        return isinstance(value, list)
    if expected == "object":
        return isinstance(value, dict)
    return True


def _check_schema_shape(
    schema: Any,
    *,
    path: str,
    depth: int,
    findings: list[dict[str, Any]],
) -> None:
    if depth > MAX_SCHEMA_DEPTH:
        findings.append({"severity": "error", "check": "schema.depth", "path": path, "message": f"Schema 嵌套超过 {MAX_SCHEMA_DEPTH} 层"})
        return
    if isinstance(schema, bool):
        return
    if not isinstance(schema, dict):
        findings.append({"severity": "error", "check": "schema.type", "path": path, "message": "Schema 节点必须是对象或布尔值"})
        return
    typ = schema.get("type")
    if typ is not None:
        types = typ if isinstance(typ, list) else [typ]
        if not all(isinstance(t, str) and t in VALID_TYPES for t in types):
            findings.append({"severity": "error", "check": "schema.type", "path": path, "message": f"未知 JSON Schema 类型 {typ!r}"})
        elif isinstance(typ, list) and len(typ) > 1:
            findings.append({
                "severity": "warning",
                "check": "schema.union_type",
                "path": path,
                "message": f"union 类型 {typ!r} 可能被 @tool 注解器误判为 object（agent-core#4507）",
            })
        elif isinstance(typ, list) and not typ:
            findings.append({"severity": "error", "check": "schema.type", "path": path, "message": "type 数组不能为空"})
    if "enum" in schema:
        enum_vals = schema["enum"]
        if not isinstance(enum_vals, list) or not enum_vals:
            findings.append({"severity": "error", "check": "schema.enum", "path": path, "message": "enum 必须是非空数组"})
        elif isinstance(typ, str):
            bad = [v for v in enum_vals if not _type_matches(v, typ)]
            if bad:
                findings.append({
                    "severity": "error",
                    "check": "schema.enum",
                    "path": path,
                    "message": f"enum 元素 {bad!r} 与声明类型 {typ!r} 不一致",
                })
        elif isinstance(typ, list) and typ:
            bad = [v for v in enum_vals if not any(_type_matches(v, t) for t in typ)]
            if bad:
                findings.append({
                    "severity": "error",
                    "check": "schema.enum",
                    "path": path,
                    "message": f"enum 元素 {bad!r} 与声明 union 类型 {typ!r} 不一致",
                })
    props = schema.get("properties")
    if props is not None:
        if not isinstance(props, dict):
            findings.append({"severity": "error", "check": "schema.properties", "path": path, "message": "properties 必须是对象"})
        else:
            for name, sub in props.items():
                if name in FORBIDDEN_OUTPUT_PARAMS:
                    findings.append({"severity": "error", "check": "schema.forbidden", "path": f"{path}.{name}", "message": f"禁止暴露产物根参数 {name!r}"})
                _check_schema_shape(sub, path=f"{path}.{name}", depth=depth + 1, findings=findings)
    req = schema.get("required")
    if req is not None:
        if not isinstance(req, list) or not all(isinstance(x, str) for x in req):
            findings.append({"severity": "error", "check": "schema.required", "path": path, "message": "required 必须是字符串数组"})
        elif isinstance(props, dict):
            missing = sorted(set(req) - set(props))
            if missing:
                findings.append({"severity": "error", "check": "schema.required", "path": path, "message": f"required 引用未声明参数 {missing}"})
    for branch_key in ("anyOf", "oneOf", "allOf"):
        branches = schema.get(branch_key)
        if branches is not None:
            if not isinstance(branches, list) or not branches:
                findings.append({"severity": "error", "check": "schema.combinator", "path": path, "message": f"{branch_key} 必须是非空数组"})
            else:
                for idx, sub in enumerate(branches):
                    _check_schema_shape(sub, path=f"{path}.{branch_key}[{idx}]", depth=depth + 1, findings=findings)
    for nested_key in ("items", "prefixItems", "additionalProperties"):
        sub = schema.get(nested_key)
        if isinstance(sub, dict):
            _check_schema_shape(sub, path=f"{path}.{nested_key}", depth=depth + 1, findings=findings)
        elif isinstance(sub, list):
            for idx, item in enumerate(sub):
                _check_schema_shape(item, path=f"{path}.{nested_key}[{idx}]", depth=depth + 1, findings=findings)
    if "patternProperties" in schema and isinstance(schema["patternProperties"], dict):
        pattern_map = schema["patternProperties"]
        if not all(isinstance(k, str) for k in pattern_map):
            findings.append({"severity": "error", "check": "schema.patternProperties", "path": path, "message": "patternProperties 键必须是正则字符串"})
        for pattern, sub in pattern_map.items():
            if isinstance(pattern, str):
                try:
                    re.compile(pattern)
                except re.error as exc:
                    findings.append({"severity": "error", "check": "schema.patternProperties", "path": path, "message": f"patternProperties 正则 {pattern!r} 非法: {exc}"})
            if isinstance(sub, dict):
                _check_schema_shape(sub, path=f"{path}.patternProperties[{pattern!r}]", depth=depth + 1, findings=findings)
    if "additionalProperties" in schema and isinstance(schema["additionalProperties"], dict):
        ap = schema["additionalProperties"]
        if isinstance(ap.get("type"), str):
            findings.append({
                "severity": "warning",
                "check": "schema.additionalProperties",
                "path": path,
                "message": f"typed additionalProperties ({ap.get('type')}) 可能导致非匹配类型的键被运行时静默丢弃（agent-core#4528）",
            })


def _validate_value(
    schema: Any,
    value: Any,
    *,
    path: str,
    findings: list[dict[str, Any]],
    stats: dict[str, int],
) -> None:
    stats["checked_values"] += 1
    if not isinstance(schema, dict):
        return
    expected = schema.get("type")
    if isinstance(expected, list) and expected:
        if not any(_type_matches(value, t) for t in expected):
            findings.append({
                "severity": "error",
                "check": "payload.type_mismatch",
                "path": path,
                "message": f"样例值 {value!r} 不匹配 union 类型 {expected!r}",
            })
    elif isinstance(expected, str) and not _type_matches(value, expected):
        findings.append({
            "severity": "error",
            "check": "payload.type_mismatch",
            "path": path,
            "message": f"样例值 {value!r} 与声明类型 {expected!r} 不匹配",
        })
        return
    if "enum" in schema and isinstance(schema["enum"], list) and schema["enum"]:
        enum_vals = schema["enum"]
        if isinstance(expected, str):
            bad = [v for v in enum_vals if not _type_matches(v, expected)]
            if bad:
                findings.append({
                    "severity": "error",
                    "check": "schema.enum",
                    "path": path,
                    "message": f"enum 元素 {bad!r} 与声明类型 {expected!r} 不一致",
                })
        elif isinstance(expected, list) and expected:
            bad = [v for v in enum_vals if not any(_type_matches(v, t) for t in expected)]
            if bad:
                findings.append({
                    "severity": "error",
                    "check": "schema.enum",
                    "path": path,
                    "message": f"enum 元素 {bad!r} 与声明 union 类型 {expected!r} 不一致",
                })
        if not any(_same_json_value(value, v) for v in enum_vals):
            findings.append({
                "severity": "error",
                "check": "payload.enum_mismatch",
                "path": path,
                "message": f"样例值 {value!r} 不在 enum {enum_vals!r} 中",
            })
    if isinstance(value, dict):
        props = schema.get("properties") if isinstance(schema.get("properties"), dict) else {}
        req = schema.get("required") if isinstance(schema.get("required"), list) else []
        for key in req:
            if key not in value:
                findings.append({
                    "severity": "error",
                    "check": "payload.missing_required",
                    "path": path,
                    "message": f"样例缺少必填参数 {key!r}",
                })
        ap = schema.get("additionalProperties")
        pp = schema.get("patternProperties")
        pp_rules: list[tuple[re.Pattern[str], Any]] = []
        if isinstance(pp, dict):
            for pattern, sub in pp.items():
                if not isinstance(pattern, str):
                    continue
                try:
                    pp_rules.append((re.compile(pattern), sub))
                except re.error as exc:
                    findings.append({
                        "severity": "error",
                        "check": "schema.patternProperties",
                        "path": path,
                        "message": f"patternProperties 正则 {pattern!r} 非法: {exc}",
                    })
        for key, sub in value.items():
            if key in props:
                _validate_value(props[key], sub, path=f"{path}.{key}", findings=findings, stats=stats)
            elif any(pat.search(key) for pat, _ in pp_rules):
                # 命中 patternProperties 的键按其子 Schema 递归校验，跳过 additionalProperties 分支。
                sub_schema = next((s for pat, s in pp_rules if pat.search(key)), None)
                if isinstance(sub_schema, dict):
                    _validate_value(sub_schema, sub, path=f"{path}.{key}", findings=findings, stats=stats)
                continue
            elif ap is False:
                findings.append({
                    "severity": "error",
                    "check": "payload.additionalProperties_forbidden",
                    "path": f"{path}.{key}",
                    "message": f"additionalProperties=false 不允许额外键 {key!r}",
                })
            elif isinstance(ap, dict) and isinstance(ap.get("type"), str):
                # SchemaUtils._create_model_from_schema 对任何 dict additionalProperties 都设 extra="ignore"，
                # 因此所有额外键（即使类型匹配）都会在 MCPTool.invoke 内被静默丢弃（agent-core#4528）。
                findings.append({
                    "severity": "error",
                    "check": "payload.additionalProperties_drop",
                    "path": f"{path}.{key}",
                    "message": (
                        f"额外键 {key!r} 命中 typed additionalProperties ({ap.get('type')})，"
                        "可能在 MCPTool.invoke 内被静默删除；请改为显式 properties 或 additionalProperties=true"
                    ),
                })
    elif isinstance(value, list):
        if len(value) > MAX_ARRAY_SAMPLES:
            findings.append({
                "severity": "warning",
                "check": "payload.array_truncated",
                "path": path,
                "message": f"数组超过 {MAX_ARRAY_SAMPLES} 项，仅校验前 {MAX_ARRAY_SAMPLES} 项",
            })
        sub_schema = schema.get("items")
        if isinstance(sub_schema, dict):
            for idx, item in enumerate(value[:MAX_ARRAY_SAMPLES]):
                _validate_value(sub_schema, item, path=f"{path}[{idx}]", findings=findings, stats=stats)


class ProbeToolSchemaTool(Tool):
    """离线校验工具 JSON Schema 与样例入参。"""

    def __init__(self) -> None:
        super().__init__(
            ToolCard(
                id="probe_tool_schema",
                name="probe_tool_schema",
                description=(
                    "工具 JSON Schema 体检工具：传入 schema（JSON Schema 对象或 JSON 字符串）、"
                    "可选 samples（样例入参数组）与 python_source（@tool 标注的 Python 源码文本），"
                    "检测非 object 根、非法类型、required 漂移、enum 绕过、union 折叠、"
                    "typed additionalProperties 静默丢字段与 Python union 注解误判。"
                    "只读入参、不写文件、不联网。"
                ),
                input_params={
                    "type": "object",
                    "properties": {
                        "schema": {
                            "type": ["object", "string"],
                            "description": "待体检的工具 input_params JSON Schema（对象或 JSON 字符串）",
                        },
                        "samples": {
                            "type": "array",
                            "items": {"type": "object"},
                            "description": "可选：样例入参数组，用于验证类型、required、enum 与 additionalProperties",
                        },
                        "python_source": {
                            "type": "string",
                            "description": "可选：含 @tool 注解的 Python 源码文本，用于检测 union 类型注解风险",
                        },
                    },
                    "required": ["schema"],
                },
            )
        )

    async def invoke(self, inputs: Any, **kwargs: Any) -> dict[str, Any]:
        try:
            return await self._run_probe(inputs)
        except (RecursionError, ValueError, TypeError, re.error) as exc:
            return {"success": False, "error": f"Schema 体检失败: {exc}"}

    async def _run_probe(self, inputs: Any) -> dict[str, Any]:
        raw_schema = inputs.get("schema") if isinstance(inputs, dict) else getattr(inputs, "schema", None)
        if raw_schema is None:
            return {"success": False, "error": "缺少必填参数 schema"}
        schema = json.loads(raw_schema) if isinstance(raw_schema, str) else raw_schema
        samples = inputs.get("samples") if isinstance(inputs, dict) else getattr(inputs, "samples", None)
        if samples is not None and (not isinstance(samples, list) or not all(isinstance(s, dict) for s in samples)):
            return {"success": False, "error": "samples 必须是对象数组"}
        source = inputs.get("python_source") if isinstance(inputs, dict) else getattr(inputs, "python_source", None)
        if source is not None and not isinstance(source, str):
            return {"success": False, "error": "python_source 必须是字符串"}

        findings: list[dict[str, Any]] = []
        stats = {"checked_values": 0, "checked_samples": 0}
        if not isinstance(schema, dict) or schema.get("type") != "object":
            findings.append({"severity": "error", "check": "schema.root", "path": "$", "message": '工具 input_params 根必须是 {"type": "object"}'})
        else:
            _check_schema_shape(schema, path="$", depth=0, findings=findings)
            for idx, sample in enumerate(samples or []):
                stats["checked_samples"] += 1
                _validate_value(schema, sample, path=f"samples[{idx}]", findings=findings, stats=stats)
        if source is not None:
            try:
                tree = ast.parse(source)
            except SyntaxError as exc:
                findings.append({"severity": "error", "check": "python_source.syntax", "path": "$", "line": 0, "message": f"Python 源码语法错误: {exc}"})
            else:
                for node in ast.walk(tree):
                    if not isinstance(node, (ast.arg, ast.AnnAssign)):
                        continue
                    ann = getattr(node, "annotation", None)
                    if ann is not None:
                        text = ast.unparse(ann)
                        types, has_none, is_union = _annotation_union_branches(ann)
                        risky = is_union and len(types) + int(has_none) > 2
                        if risky:
                            findings.append({
                                "severity": "warning",
                                "check": "python_source.union_annotation",
                                "path": "$",
                                "line": getattr(node, "lineno", 0),
                                "message": f"工具参数注解 {text!r} 含多分支 union / Optional，可能被 @tool 误判为 object（agent-core#4507）",
                            })
        errors = [f for f in findings if f["severity"] == "error"]
        warnings = [f for f in findings if f["severity"] == "warning"]
        if not samples:
            warnings.append({
                "severity": "warning",
                "check": "samples.empty",
                "path": "$",
                "message": "未提供样例入参，样例校验未执行",
            })
        return {
            "success": not errors,
            "stats": stats,
            "error_count": len(errors),
            "warning_count": len(warnings),
            "errors": errors,
            "warnings": warnings,
        }

    async def stream(self, inputs: Any, **kwargs: Any):
        yield await self.invoke(inputs, **kwargs)
