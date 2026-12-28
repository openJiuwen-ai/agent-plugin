# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""Offline JSON-serializability and schema compatibility check for tool payloads.

Grounded in jiuwenswarm#16035 (tool.call event rewrote arguments into a Python
set that cannot be JSON-serialized) and #16581 (send_file_to_user parameter
schema only allows string, contradicting its description).

Pure stdlib; no file reads/writes, no network access, no subprocess, no secrets.
All payload data comes from caller-supplied inputs.
"""

from __future__ import annotations

import ast
import json
from typing import Any

from openjiuwen.core.foundation.tool import Tool, ToolCard

MAX_SOURCE_CHARS = 100_000
MAX_FINDINGS = 500
VALID_TYPES = {"object", "array", "string", "integer", "number", "boolean", "null"}
JSON_BUILTINS = {"dict", "list", "tuple", "str", "int", "float", "bool"}
NON_JSON_BUILTINS = {"bytes", "bytearray", "complex", "set", "frozenset"}
MAX_ARRAY_ITEMS = 50


def _check_ast_payload(source: str, findings: list[dict[str, Any]]) -> None:
    try:
        tree = ast.parse(source, mode="eval")
    except (SyntaxError, ValueError, RecursionError) as exc:
        findings.append({"severity": "error", "check": "payload.syntax", "message": f"载荷 Python 表达式解析失败: {exc}"})
        return

    def walk(node: ast.AST, path: str) -> None:
        if isinstance(node, ast.Call):
            name = node.func.id if isinstance(node.func, ast.Name) else ""
            if not name and isinstance(node.func, ast.Attribute):
                # Only reject built-in set()/frozenset() constructors; do not
                # confuse obj.set(...) method calls with them.
                if isinstance(node.func.value, ast.Name) and node.func.value.id == "builtins":
                    name = node.func.attr
            if name == "float" and node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
                arg = node.args[0].value.strip().lower()
                try:
                    numeric = float(node.args[0].value)
                except ValueError:
                    numeric = 0.0
                if arg in ("nan", "inf", "infinity", "-inf", "-infinity") or numeric != numeric or numeric in (float("inf"), float("-inf")):
                    findings.append({
                        "severity": "error",
                        "check": "payload.non_finite_number",
                        "path": path,
                        "message": f"float({node.args[0].value!r}) 产生 NaN/Infinity，不是合法 JSON 数值",
                    })
            if name in NON_JSON_BUILTINS:
                findings.append({
                    "severity": "error",
                    "check": "payload.non_json_literal",
                    "path": path,
                    "message": f"{name}() 产物 {name!r} 不可 JSON 序列化",
                })
            if name not in JSON_BUILTINS and name not in NON_JSON_BUILTINS:
                findings.append({
                    "severity": "warning",
                    "check": "payload.non_json_object",
                    "path": path,
                    "message": f"无法静态确认 {name!r} 的返回值可 JSON 序列化（如 datetime.now()/np.array()）",
                })
        elif isinstance(node, (ast.Set, ast.SetComp)):
            findings.append({
                "severity": "error",
                "check": "payload.set",
                "path": path,
                "message": "Python set 不可 JSON 序列化（jiuwenswarm#16035）",
            })
        elif isinstance(node, ast.GeneratorExp):
            findings.append({
                "severity": "error",
                "check": "payload.generator",
                "path": path,
                "message": "生成器表达式产生 generator 对象，不可 JSON 序列化",
            })
        elif isinstance(node, ast.Constant):
            val = node.value
            if isinstance(val, float) and (val != val or val in (float("inf"), float("-inf"))):
                findings.append({
                    "severity": "error",
                    "check": "payload.non_finite_number",
                    "path": path,
                    "message": f"NaN / Infinity 不是合法 JSON 数值: {val!r}",
                })
            elif isinstance(val, (bytes, bytearray, complex)):
                findings.append({
                    "severity": "error",
                    "check": "payload.non_json_literal",
                    "path": path,
                    "message": f"字面量类型 {type(val).__name__} 不可 JSON 序列化",
                })
        for idx, child in enumerate(ast.iter_child_nodes(node)):
            step = f"[{idx}]" if isinstance(node, (ast.List, ast.Tuple, ast.Set)) else ""
            walk(child, f"{path}{step}")

    walk(tree.body, "$")


def _matches_json_type(value: Any, expected: str) -> bool:
    if expected == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected == "string":
        return isinstance(value, str)
    if expected == "boolean":
        return isinstance(value, bool)
    if expected == "null":
        return value is None
    if expected == "array":
        return isinstance(value, list)
    if expected == "object":
        return isinstance(value, dict)
    return True


def _check_json_payload(text: str, schema: dict[str, Any] | None, findings: list[dict[str, Any]]) -> None:
    # 允许解析 NaN/Infinity，再显式报 payload.non_finite_number（比笼统的 json_syntax 更准确）
    try:
        payload = json.loads(text, parse_constant=lambda c: float(c))
    except (json.JSONDecodeError, ValueError, RecursionError) as exc:
        findings.append({"severity": "error", "check": "payload.json_syntax", "message": f"载荷不是合法 JSON: {exc}"})
        return
    _detect_non_finite(payload, "$", findings)
    if schema is not None:
        _check_json_against_schema(payload, schema, "$", findings)


def _detect_non_finite(value: Any, path: str, findings: list[dict[str, Any]]) -> None:
    if isinstance(value, float) and (value != value or value in (float("inf"), float("-inf"))):
        findings.append({
            "severity": "error",
            "check": "payload.non_finite_number",
            "path": path,
            "message": f"NaN / Infinity 不是合法 JSON 数值: {value!r}",
        })
    elif isinstance(value, dict):
        for key, sub in value.items():
            _detect_non_finite(sub, f"{path}.{key}", findings)
    elif isinstance(value, list):
        for idx, item in enumerate(value):
            _detect_non_finite(item, f"{path}[{idx}]", findings)


def _check_json_against_schema(value: Any, schema: Any, path: str, findings: list[dict[str, Any]]) -> None:
    if not isinstance(schema, dict):
        return
    expected = schema.get("type")
    if expected is not None:
        candidates = expected if isinstance(expected, list) else [expected]
        invalid = (
            not isinstance(expected, (str, list))
            or not candidates
            or any(not isinstance(t, str) or t not in VALID_TYPES for t in candidates)
        )
        if invalid:
            findings.append({
                "severity": "warning",
                "check": "schema.invalid_type",
                "path": path,
                "message": "Schema 的 type 必须是合法 JSON Schema 类型名或其非空数组，已忽略该字段的类型检查",
            })
        elif isinstance(expected, str) and not _matches_json_type(value, expected):
            findings.append({
                "severity": "error",
                "check": "payload.schema_type_mismatch",
                "path": path,
                "message": f"值类型 {type(value).__name__} 与 Schema 声明 {expected!r} 不一致",
            })
        elif isinstance(expected, list) and not any(_matches_json_type(value, t) for t in expected):
            findings.append({
                "severity": "error",
                "check": "payload.schema_type_mismatch",
                "path": path,
                "message": f"值类型 {type(value).__name__} 不匹配 union 类型 {expected!r}",
            })
    if isinstance(value, dict):
        props = schema.get("properties") if isinstance(schema.get("properties"), dict) else {}
        required = schema.get("required")
        if required is not None and (not isinstance(required, list) or not all(isinstance(k, str) for k in required)):
            findings.append({
                "severity": "warning",
                "check": "schema.invalid_required",
                "path": path,
                "message": "Schema 的 required 必须是字符串数组，已忽略该字段的必填检查",
            })
            required = []
        for key in required or []:
            if key not in value:
                findings.append({
                    "severity": "error",
                    "check": "payload.missing_required",
                    "path": path,
                    "message": f"缺少必填参数 {key!r}",
                })
        for key, sub in value.items():
            if key in props:
                _check_json_against_schema(sub, props[key], f"{path}.{key}", findings)
    elif isinstance(value, list):
        if len(value) > MAX_ARRAY_ITEMS:
            findings.append({
                "severity": "warning",
                "check": "schema.partial_array_check",
                "path": path,
                "message": f"数组共 {len(value)} 项，仅按 items Schema 校验前 {MAX_ARRAY_ITEMS} 项",
            })
        sub_schema = schema.get("items")
        if isinstance(sub_schema, dict):
            for idx, item in enumerate(value[:MAX_ARRAY_ITEMS]):
                _check_json_against_schema(item, sub_schema, f"{path}[{idx}]", findings)


class CheckToolPayloadTool(Tool):
    """离线体检工具调用载荷的 JSON 可序列化性与 Schema 兼容性。"""

    def __init__(self) -> None:
        super().__init__(
            ToolCard(
                id="check_tool_payload",
                name="check_tool_payload",
                description=(
                    "工具载荷 JSON 守卫：传入 payload（Python 表达式文本或 JSON 字符串）、"
                    "可选 format（auto / python / json）与 schema（工具 input_params JSON Schema），"
                    "检测 set / bytes / NaN / Infinity / 自定义对象等不可 JSON 序列化内容"
                    "及 Schema 类型漂移（jiuwenswarm#16035 / #16581）。"
                    "只读入参、不写文件、不联网、不执行被测代码。"
                ),
                input_params={
                    "type": "object",
                    "properties": {
                        "payload": {
                            "type": "string",
                            "description": "工具调用参数载荷（Python 表达式或 JSON 字符串）",
                        },
                        "format": {
                            "type": "string",
                            "description": "auto（默认）/ python / json",
                        },
                        "schema": {
                            "type": "object",
                            "description": "可选：工具 input_params JSON Schema",
                        },
                    },
                    "required": ["payload"],
                },
            )
        )

    async def invoke(self, inputs: Any, **kwargs: Any) -> dict[str, Any]:
        try:
            return await self._run_check(inputs)
        except (ValueError, TypeError, RecursionError) as exc:
            return {"success": False, "error": f"载荷体检失败: {exc}"}

    async def _run_check(self, inputs: Any) -> dict[str, Any]:
        payload = inputs.get("payload") if isinstance(inputs, dict) else getattr(inputs, "payload", None)
        if not isinstance(payload, str) or not payload.strip():
            return {"success": False, "error": "缺少必填参数 payload"}
        if len(payload) > MAX_SOURCE_CHARS:
            return {"success": False, "error": f"payload 超过 {MAX_SOURCE_CHARS} 字符上限"}
        fmt = inputs.get("format") if isinstance(inputs, dict) else getattr(inputs, "format", None)
        fmt = fmt.strip().lower() if isinstance(fmt, str) and fmt.strip() else "auto"
        if fmt not in ("auto", "python", "json"):
            return {"success": False, "error": "format 只能是 auto / python / json"}
        schema = inputs.get("schema") if isinstance(inputs, dict) else getattr(inputs, "schema", None)
        if schema is not None and not isinstance(schema, dict):
            return {"success": False, "error": "schema 必须是对象"}

        use_json = fmt == "json" or (fmt == "auto" and payload.lstrip().startswith(("{", "[", '"')))
        # Python 集合字面量 {'a'} 与 JSON 对象开头相同，需按是否含 Python set/非 JSON 字面量区分
        if fmt == "auto" and use_json:
            try:
                json.loads(payload, parse_constant=lambda c: float(c))
            except (json.JSONDecodeError, ValueError, RecursionError):
                use_json = False
        findings: list[dict[str, Any]] = []
        if use_json:
            _check_json_payload(payload, schema, findings)
        else:
            _check_ast_payload(payload, findings)
            if schema is not None:
                findings.append({
                    "severity": "warning",
                    "check": "schema.not_checked",
                    "message": "Python 表达式模式不执行代码，无法做运行时 Schema 校验；请传 JSON 字符串以启用 Schema 检查",
                })
        total = len(findings)
        errors = [f for f in findings if f["severity"] == "error"]
        warnings = [f for f in findings if f["severity"] == "warning"]
        truncated = total > MAX_FINDINGS
        if truncated:
            # 优先保留 error，避免 warning 把 error 挤出结果导致假 PASS
            findings = (errors + warnings)[:MAX_FINDINGS]
            errors = [f for f in findings if f["severity"] == "error"]
            warnings = [f for f in findings if f["severity"] == "warning"]
        return {
            "success": not errors and not truncated,
            "mode": "json" if use_json else "python",
            "truncated": truncated,
            "total_findings": total,
            "error_count": len(errors),
            "warning_count": len(warnings),
            "errors": errors,
            "warnings": warnings,
        }

    async def stream(self, inputs: Any, **kwargs: Any):
        yield await self.invoke(inputs, **kwargs)
