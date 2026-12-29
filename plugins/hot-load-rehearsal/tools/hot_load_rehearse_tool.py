# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""Hot-load rehearsal tool for JiuwenSwarm plugin packages.

Reproduces the official ``scripts/hot_load_worker.py`` canonical import chain
(equivalent in-process rehearsal, not the official script itself) in an isolated
subprocess, twice, to expose import errors, broken inheritance and
"Tool already bound" style registration residue before a PR is opened.
Also performs static contract checks that the official L0/L1 gate does not
cover: import-time side effects, ToolCard JSON-schema details, Rail prompt
section symmetry, catalog drift and 1:1 package isolation.

Depends only on the Python standard library and the host ``openjiuwen``
runtime; no file writes, no network access, no secrets.
"""

from __future__ import annotations

import ast
import asyncio
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

from openjiuwen.core.foundation.tool import Tool, ToolCard

NAME_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]*[a-z0-9])?$")
SEMVER_RE = re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+$")
# Regex rather than a literal placeholder token so the validator's
# residue scan does not flag this detector's own source.
PLACEHOLDER_RE = re.compile(r"\[\s*TODO")
FORBIDDEN_ROOT_KEYS = ("persona", "agent_card", "model", "subagents", "memories", "rubrics", "mcps")
FORBIDDEN_OUTPUT_PARAMS = {
    "artifact_root",
    "output_root",
    "workspace_root",
    "base_output_dir",
    "absolute_path",
}
I18N_FIELDS = ("display_name", "display_description", "default_init_input", "tags", "quick_inputs")
CAPABILITY_FIELDS = ("skills", "tools", "rails")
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
SIDE_EFFECT_MODULES = {
    "os": {"system", "popen", "spawn", "getcwd", "cwd", "remove", "unlink", "rmdir", "mkdir", "makedirs", "rename", "replace"},
    "subprocess": {"run", "call", "check_call", "check_output", "Popen", "getoutput", "getstatusoutput"},
    "socket": {"socket", "create_connection", "create_server", "getaddrinfo", "gethostbyname"},
    "requests": {"get", "post", "put", "delete", "patch", "head", "request", "Session"},
    "urllib": {"urlopen", "request", "urlretrieve"},
    "shutil": {"rmtree", "copy", "copytree", "move", "which"},
    "http": {"request", "client"},
    "ftplib": {"FTP", "FTP_TLS"},
}
IMPORT_SIDE_EFFECT_NAMES = {name for names in SIDE_EFFECT_MODULES.values() for name in names} | {
    "run",
    "call",
    "check_call",
    "check_output",
    "system",
    "popen",
}
PATH_WRITE_METHODS = {"write_text", "write_bytes", "unlink", "mkdir", "touch"}
ENV_ALLOWLIST = ("PATH", "PYTHONPATH", "HOME", "SYSTEMROOT", "USERPROFILE", "TEMP", "TMP", "APPDATA", "LOCALAPPDATA", "PATHEXT")
WORKER_TIMEOUT_SEC = 60

# Executed in a fresh child interpreter; never interpolated with user input.
_WORKER_CODE = r"""
import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType

sys.dont_write_bytecode = True
NS = "openjiuwen.extensions.harness"
HOOKS = (
    "before_invoke", "after_invoke", "before_model_call", "after_model_call",
    "before_tool_call", "after_tool_call", "before_task_iteration", "after_task_iteration",
)


def _namespace(pkg):
    harness = sys.modules.get(NS)
    if harness is None:
        harness = ModuleType(NS)
        harness.__path__ = [str(pkg.parent)]
        sys.modules[NS] = harness
    name = f"{NS}.{pkg.name}"
    package = sys.modules.get(name)
    if package is None:
        package = ModuleType(name)
        package.__path__ = [str(pkg)]
        sys.modules[name] = package
        setattr(harness, pkg.name, package)
    return name


def _load(pkg, rel_file, package_name):
    pkg_root = pkg.resolve()
    file_path = (pkg_root / rel_file).resolve()
    if not file_path.is_relative_to(pkg_root) or not file_path.is_file():
        raise ValueError(f"declared path escapes package root: {rel_file}")
    dotted = ".".join(file_path.relative_to(pkg_root).with_suffix("").parts)
    module_name = f"{package_name}.{dotted}"
    spec = importlib.util.spec_from_file_location(module_name, file_path)
    if spec is None or spec.loader is None:
        raise ValueError(f"cannot build module spec: {rel_file}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    added = []
    for entry in (str(file_path.parent), str(pkg_root)):
        if entry not in sys.path:
            sys.path.insert(0, entry)
            added.append(entry)
    before = set(sys.modules)
    try:
        spec.loader.exec_module(module)
    finally:
        for entry in added:
            sys.path.remove(entry)
        for name in set(sys.modules) - before:
            if name == module_name or name.startswith(f"{package_name}."):
                continue
            loaded = sys.modules.get(name)
            loaded_file = getattr(loaded, "__file__", None)
            if loaded_file and Path(loaded_file).resolve().is_relative_to(pkg_root):
                sys.modules.pop(name, None)
    return module


def _pass(pkg, manifest, pass_no, package_name):
    from openjiuwen.core.foundation.tool import Tool

    notes = []
    for field in ("tools", "rails"):
        if not (manifest.get(field) or []):
            continue
        deep_agent_rail = None
        if field == "rails":
            from openjiuwen.harness.rails.base import DeepAgentRail

            deep_agent_rail = DeepAgentRail
        for idx, item in enumerate(manifest.get(field) or []):
            if not isinstance(item, dict):
                continue
            rel = str(item.get("file") or "")
            cls_name = str(item.get("class") or "")
            try:
                module = _load(pkg, rel, package_name)
                cls = getattr(module, cls_name, None)
                if cls is None:
                    raise AttributeError(f"class {cls_name!r} not found in {rel}")
                instance = cls()
                if field == "tools":
                    if not isinstance(instance, Tool):
                        raise TypeError(f"{cls_name} is not a Tool instance")
                    card = getattr(instance, "tool_card", None)
                    if card is None:
                        card = getattr(instance, "card", None)
                    if card is None or not getattr(card, "id", None) or not getattr(card, "name", None):
                        notes.append(f"pass{pass_no} tool {cls_name}: instantiated (ToolCard via runtime binding)")
                    else:
                        notes.append(f"pass{pass_no} tool {cls_name}: ToolCard id={card.id}")
                else:
                    if not isinstance(instance, deep_agent_rail):
                        raise TypeError(f"{cls_name} is not a DeepAgentRail instance")
                    hooks = [
                        h for h in HOOKS
                        if callable(getattr(instance, h, None))
                        and getattr(type(instance), h, None) is not getattr(deep_agent_rail, h, None)
                    ]
                    if not hooks:
                        raise ValueError(f"{cls_name} implements no lifecycle hook")
                    notes.append(f"pass{pass_no} rail {cls_name}: hooks={','.join(hooks)}")
            except Exception as exc:
                return {"ok": False, "error": f"{field}[{idx}] ({rel}#{cls_name}) pass{pass_no}: {exc}", "notes": notes}
    return {"ok": True, "notes": notes}


def main():
    pkg = Path(sys.argv[1]).expanduser().resolve()
    manifest = json.loads((pkg / "manifest.json").read_text(encoding="utf-8"))
    out = {"passes": []}
    for pass_no in (1, 2):
        package_name = _namespace(pkg)
        result = _pass(pkg, manifest, pass_no, package_name)
        out["passes"].append(result)
        if not result["ok"]:
            return out
    return out


if __name__ == "__main__":
    import json as _json
    import os as _os

    _os.write(2, b"__HOT_LOAD_REHEARSAL_RESULT__" + _json.dumps(main(), ensure_ascii=False).encode("utf-8") + b"\n")
"""


def _string_literal(node: ast.expr | None) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


def _dict_value(node: ast.Dict, key: str) -> ast.expr | None:
    for k, v in zip(node.keys, node.values):
        if _string_literal(k) == key:
            return v
    return None


def _callee_name(func: ast.expr) -> str:
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return ""


def _is_i18n_dict(value: Any) -> bool:
    return isinstance(value, dict) and all(isinstance(value.get(k), str) and value[k].strip() for k in ("en", "zh"))


def _read_manifest(plugin_dir: Path, findings: list[dict[str, Any]]) -> dict[str, Any] | None:
    path = plugin_dir / "manifest.json"
    if not path.is_file():
        findings.append({"severity": "error", "check": "manifest", "message": "缺少 manifest.json"})
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        findings.append({"severity": "error", "check": "manifest", "message": f"manifest.json 解析失败: {exc}"})
        return None
    if not isinstance(data, dict):
        findings.append({"severity": "error", "check": "manifest", "message": "manifest.json 顶层必须是对象"})
        return None
    return data


def _check_manifest(plugin_dir: Path, manifest: dict[str, Any], findings: list[dict[str, Any]]) -> None:
    if not NAME_RE.match(plugin_dir.name):
        findings.append({"severity": "error", "check": "manifest.id", "message": f"目录名 {plugin_dir.name!r} 不是 kebab-case"})
    if manifest.get("id") != plugin_dir.name:
        findings.append({"severity": "error", "check": "manifest.id", "message": f"id {manifest.get('id')!r} 必须等于目录名 {plugin_dir.name!r}"})
    if manifest.get("package_type") != "plugin":
        findings.append({"severity": "error", "check": "manifest.package_type", "message": "package_type 必须为 'plugin'"})
    if manifest.get("source") != "local":
        findings.append({"severity": "error", "check": "manifest.source", "message": "source 必须为 'local'"})
    if not isinstance(manifest.get("version"), str) or not SEMVER_RE.match(manifest["version"]):
        findings.append({"severity": "error", "check": "manifest.version", "message": "version 必须是 semver（如 1.0.0）"})
    for key in FORBIDDEN_ROOT_KEYS:
        if key in manifest:
            findings.append({"severity": "error", "check": "manifest.forbidden", "message": f"禁止声明 {key!r}"})
    for field in CAPABILITY_FIELDS:
        if manifest.get(field) == []:
            findings.append({"severity": "error", "check": "manifest.capability", "message": f"{field} 是空数组，应整段省略"})
    if not any(isinstance(manifest.get(f), list) and manifest[f] for f in CAPABILITY_FIELDS):
        findings.append({"severity": "error", "check": "manifest.capability", "message": "至少声明一类 skills / tools / rails"})
    for field in I18N_FIELDS:
        if not _is_i18n_dict(manifest.get(field)) and not (
            field in ("tags", "quick_inputs")
            and isinstance(manifest.get(field), list)
            and len(manifest[field]) == 3
            and all(_is_i18n_dict(x) for x in manifest[field])
        ):
            findings.append({"severity": "error", "check": f"manifest.{field}", "message": f"{field} 缺少完整的中英双语字段"})
    qi = manifest.get("quick_inputs")
    if isinstance(qi, list) and qi and isinstance(manifest.get("default_init_input"), dict):
        if manifest["default_init_input"] != qi[0]:
            findings.append({
                "severity": "error",
                "check": "manifest.default_init_input",
                "message": "default_init_input 必须与 quick_inputs[0] 逐字一致",
            })
    for field in ("tools", "rails"):
        for idx, item in enumerate(manifest.get(field) or []):
            if not isinstance(item, dict) or not _is_i18n_dict(item.get("display_name")) or not _is_i18n_dict(
                item.get("display_description")
            ):
                findings.append({
                    "severity": "error",
                    "check": f"manifest.{field}[{idx}]",
                    "message": "工具/Rail 条目缺少双语 display_name / display_description",
                })


def _check_paths_and_skills(plugin_dir: Path, manifest: dict[str, Any], findings: list[dict[str, Any]]) -> None:
    root = plugin_dir.resolve()
    for idx, item in enumerate(manifest.get("skills") or []):
        rel = item.get("dir") if isinstance(item, dict) else item
        if not isinstance(rel, str):
            findings.append({"severity": "error", "check": f"skills[{idx}]", "message": "skills 条目缺少 dir"})
            continue
        skill_dir = (root / rel).resolve()
        if not skill_dir.is_relative_to(root) or not skill_dir.is_dir():
            findings.append({"severity": "error", "check": f"skills[{idx}]", "message": f"技能目录不存在或越界: {rel}"})
            continue
        skill_md = skill_dir / "SKILL.md"
        if not skill_md.is_file():
            findings.append({"severity": "error", "check": f"skills[{idx}]", "message": f"缺少 {rel}/SKILL.md"})
            continue
        text = skill_md.read_text(encoding="utf-8", errors="replace")
        match = re.match(r"^---\s*\n(.*?)\n---", text, re.DOTALL)
        if not match:
            findings.append({"severity": "error", "check": f"skills[{idx}]", "message": f"{rel}/SKILL.md 缺少 YAML frontmatter"})
            continue
        front = match.group(1)
        name = re.search(r"^name\s*:\s*['\"]?([^'\"\s]+)['\"]?\s*$", front, re.MULTILINE)
        if not name or name.group(1) != skill_dir.name:
            findings.append({
                "severity": "error",
                "check": f"skills[{idx}]",
                "message": f"{rel}/SKILL.md frontmatter name 必须等于目录名 {skill_dir.name!r}",
            })
        if not re.search(r"^description\s*:\s*\S", front, re.MULTILINE):
            findings.append({"severity": "error", "check": f"skills[{idx}]", "message": f"{rel}/SKILL.md frontmatter 缺少 description"})
    for field in ("tools", "rails"):
        for idx, item in enumerate(manifest.get(field) or []):
            rel = str(item.get("file") or "") if isinstance(item, dict) else ""
            target = (root / rel).resolve()
            if not rel or not target.is_relative_to(root) or not target.is_file():
                findings.append({"severity": "error", "check": f"{field}[{idx}]", "message": f"声明的文件不存在或越界: {rel}"})
    dev_dirs = {"tests", "dist", ".git", ".pytest_cache", ".github"}
    soft_dev_dirs = {"scripts", "docs"}
    for child in plugin_dir.iterdir():
        if child.name in dev_dirs:
            findings.append({
                "severity": "error",
                "check": "package.1to1",
                "message": f"包内出现开发态条目 {child.name!r}；应放在仓库层 tests/plugins/<name>/",
            })
        elif child.name in soft_dev_dirs:
            findings.append({
                "severity": "warning",
                "check": "package.1to1",
                "message": f"包内出现 {child.name!r}；若是技能运行脚本可保留，否则应移到仓库层",
            })
        elif child.name.startswith("."):
            findings.append({
                "severity": "warning",
                "check": "package.1to1",
                "message": f"包内出现点文件/目录 {child.name!r}，通常不随插件分发",
            })
    for path in plugin_dir.rglob("*"):
        if not path.is_file() or "__pycache__" in path.parts or path.suffix == ".pyc":
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if PLACEHOLDER_RE.search(text):
            findings.append({
                "severity": "error",
                "check": "package.todo",
                "message": f"{path.relative_to(plugin_dir).as_posix()} 残留占位符标记",
            })


def _check_catalog(manifest: dict[str, Any], catalog_file: Path | None, findings: list[dict[str, Any]]) -> None:
    if catalog_file is None:
        return
    if not catalog_file.is_file():
        findings.append({"severity": "error", "check": "catalog", "message": f"目录清单不存在: {catalog_file}"})
        return
    try:
        catalog = json.loads(catalog_file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        findings.append({"severity": "error", "check": "catalog", "message": f"catalog.json 解析失败: {exc}"})
        return
    if not isinstance(catalog, dict):
        findings.append({"severity": "error", "check": "catalog", "message": "catalog.json 顶层必须是对象"})
        return
    entries = [x for x in (catalog.get("plugins") or []) if isinstance(x, dict) and x.get("id") == manifest.get("id")]
    if not entries:
        findings.append({"severity": "warning", "check": "catalog", "message": f"catalog 尚无 {manifest.get('id')!r} 条目（新插件需在 PR 中运行 scripts/catalog.py）"})
        return
    version = entries[0].get("version")
    if version != manifest.get("version"):
        findings.append({
            "severity": "error",
            "check": "catalog.version",
            "message": f"catalog 版本 {version!r} 与 manifest 版本 {manifest.get('version')!r} 不一致",
        })


def _check_tool_source(path: Path, findings: list[dict[str, Any]]) -> None:
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    except (OSError, SyntaxError, UnicodeDecodeError) as exc:
        findings.append({"severity": "error", "check": "tool.syntax", "message": f"{path.name}: 语法或编码错误 {exc}"})
        return
    rel = path.name
    _check_import_side_effects(tree, rel, findings)
    classes = [n for n in tree.body if isinstance(n, ast.ClassDef)]
    tool_cls = next((c for c in classes if any(_has_base_name(b, "Tool") for b in c.bases)), None)
    if tool_cls is None:
        findings.append({"severity": "error", "check": "tool.base", "message": f"{rel}: 未找到继承 Tool 的类"})
        return
    init = next((n for n in tool_cls.body if isinstance(n, ast.FunctionDef) and n.name == "__init__"), None)
    if init is not None:
        args = init.args
        positional = [a.arg for a in (*args.posonlyargs, *args.args)][1:]
        required = [a.arg for a, d in zip(positional, [None] * (len(positional) - len(args.defaults)) + list(args.defaults)) if d is None]
        required += [a.arg for a, d in zip(args.kwonlyargs, args.kw_defaults) if d is None]
        if required:
            findings.append({
                "severity": "warning",
                "check": "tool.init",
                "message": f"{rel}: {tool_cls.name}.__init__ 有必填参数 {required}，可能无法无参构造",
            })
    card_call = next((n for n in ast.walk(tool_cls) if isinstance(n, ast.Call) and _callee_name(n.func) == "ToolCard"), None)
    if card_call is None:
        findings.append({"severity": "error", "check": "tool.card", "message": f"{rel}: 未找到字面量 ToolCard(...) 调用（官方 L1 也只能警告）"})
        return
    kwargs = {kw.arg: kw.value for kw in card_call.keywords if kw.arg}
    for key in ("id", "name"):
        if not _string_literal(kwargs.get(key)):
            findings.append({"severity": "error", "check": "tool.card", "message": f"{rel}: ToolCard 必须显式设置字面量 {key!r}"})
    params = kwargs.get("input_params")
    if not isinstance(params, ast.Dict):
        findings.append({"severity": "error", "check": "tool.card", "message": f"{rel}: ToolCard.input_params 必须是字面量 object Schema"})
        return
    if _string_literal(_dict_value(params, "type")) != "object":
        findings.append({"severity": "error", "check": "tool.card", "message": f'{rel}: input_params 必须含 "type": "object"'})
    properties = _dict_value(params, "properties")
    if isinstance(properties, ast.Dict):
        keys = {k for k in (_string_literal(key) for key in properties.keys) if isinstance(k, str)}
        forbidden = sorted(keys & FORBIDDEN_OUTPUT_PARAMS)
        if forbidden:
            findings.append({"severity": "error", "check": "tool.card", "message": f"{rel}: properties 禁止暴露 {forbidden}"})
        req = _dict_value(params, "required")
        if isinstance(req, (ast.List, ast.Tuple)):
            req_keys = {k for k in (_string_literal(x) for x in req.elts) if isinstance(k, str)}
            unknown = sorted(k for k in req_keys if k not in keys)
            if unknown:
                findings.append({"severity": "error", "check": "tool.card", "message": f"{rel}: required 引用了未声明的参数 {unknown}"})
    invoke = next((n for n in tool_cls.body if isinstance(n, ast.AsyncFunctionDef) and n.name == "invoke"), None)
    if invoke is None:
        findings.append({"severity": "error", "check": "tool.invoke", "message": f"{rel}: 缺少 async def invoke(...)"})
    stream = next((n for n in tool_cls.body if isinstance(n, ast.AsyncFunctionDef) and n.name == "stream"), None)
    if stream is None:
        findings.append({"severity": "warning", "check": "tool.stream", "message": f"{rel}: 缺少 async def stream(...)，官方规范要求流式包装"})


def _has_base_name(node: ast.expr, name: str) -> bool:
    """按导入名的最后一段精确匹配基类，避免 ToolCard 之类子串误报。"""
    accepted = {
        "Tool": {"Tool", "BaseTool", "SyncTool", "AsyncTool"},
        "Rail": {"Rail", "BaseRail", "DeepAgentRail"},
    }.get(name, {name})
    text = node.id if isinstance(node, ast.Name) else getattr(node, "attr", "") if isinstance(node, ast.Attribute) else ""
    return text.split(".")[-1] in accepted


def _check_import_side_effects(tree: ast.Module, rel: str, findings: list[dict[str, Any]]) -> None:
    """官方 review-checklist 第 1 条：import 期无副作用（L0/L1 未自动检查）。"""
    top_level_calls: list[ast.Call] = []
    for node in tree.body:
        # 只检查模块顶层立即执行的表达式；函数体/方法体在调用时才执行，不算 import 期。
        if isinstance(node, ast.Expr):
            top_level_calls.extend(n for n in ast.walk(node) if isinstance(n, ast.Call))
        elif isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign, ast.If, ast.Try, ast.For, ast.While, ast.With)):
            for child in ast.walk(node):
                if isinstance(child, ast.Call) and not _inside_function_body(node, child):
                    top_level_calls.append(child)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            for deco in node.decorator_list:
                top_level_calls.extend(n for n in ast.walk(deco) if isinstance(n, ast.Call))
            defaults = getattr(node.args, "defaults", []) if hasattr(node, "args") else []
            kw_defaults = getattr(node.args, "kw_defaults", []) if hasattr(node, "args") else []
            for part in (*defaults, *kw_defaults):
                if part is not None:
                    top_level_calls.extend(n for n in ast.walk(part) if isinstance(n, ast.Call))
            if isinstance(node, ast.ClassDef):
                for base in node.bases:
                    top_level_calls.extend(n for n in ast.walk(base) if isinstance(n, ast.Call))
                for stmt in node.body:
                    if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        continue
                    for child in ast.walk(stmt):
                        if isinstance(child, ast.Call):
                            top_level_calls.append(child)
    for call in top_level_calls:
        if isinstance(call.func, ast.Attribute):
            name = _callee_name(call.func)
            if name in PATH_WRITE_METHODS or name in IMPORT_SIDE_EFFECT_NAMES:
                root = _root_name(call.func.value)
                allowed = SIDE_EFFECT_MODULES.get(root, set())
                if name in PATH_WRITE_METHODS or (root in SIDE_EFFECT_MODULES and name in allowed):
                    findings.append({
                        "severity": "error",
                        "check": "import.side_effect",
                        "message": f"{rel} 第 {call.lineno} 行：模块顶层调用 {root or '<expr>'}.{name}（import 期副作用）",
                    })
        elif isinstance(call.func, ast.Name) and (
            _callee_name(call.func) in ("open", "exec", "eval", "compile") or _callee_name(call.func) in IMPORT_SIDE_EFFECT_NAMES
        ):
            findings.append({
                "severity": "error",
                "check": "import.side_effect",
                "message": f"{rel} 第 {call.lineno} 行：模块顶层调用 {_callee_name(call.func)}（import 期副作用）",
            })


def _root_name(node: ast.expr) -> str:
    """解析属性链的根模块名（如 os.path -> os）。"""
    while isinstance(node, ast.Attribute):
        node = node.value
    return node.id if isinstance(node, ast.Name) else ""


def _inside_function_body(owner: ast.AST, target: ast.Call) -> bool:
    """判断 target 是否位于 owner 内嵌的函数/类定义体中。"""
    for parent in ast.walk(owner):
        if isinstance(parent, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and parent is not owner:
            if any(child is target or _contains_node(child, target) for child in ast.iter_child_nodes(parent)):
                return True
    return False


def _contains_node(node: ast.AST, target: ast.AST) -> bool:
    return any(child is target or _contains_node(child, target) for child in ast.iter_child_nodes(node))


def _check_rail_source(path: Path, findings: list[dict[str, Any]]) -> None:
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    except (OSError, SyntaxError, UnicodeDecodeError) as exc:
        findings.append({"severity": "error", "check": "rail.syntax", "message": f"{path.name}: 语法或编码错误 {exc}"})
        return
    rel = path.name
    _check_import_side_effects(tree, rel, findings)
    rail_cls = next((n for n in tree.body if isinstance(n, ast.ClassDef) and any(_has_base_name(b, "Rail") for b in n.bases)), None)
    if rail_cls is None:
        findings.append({"severity": "error", "check": "rail.base", "message": f"{rel}: 未找到继承 Rail 基类的类"})
        return
    methods = {n.name: n for n in rail_cls.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
    hooks = sorted(set(methods) & set(RAIL_HOOKS))
    if not hooks:
        findings.append({"severity": "error", "check": "rail.hooks", "message": f"{rel}: 未实现任何生命周期钩子（热加载 L2 会拒绝）"})
    for node in ast.walk(rail_cls):
        if isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for target in targets:
                if (
                    isinstance(target, ast.Attribute)
                    and target.attr in ("prompt", "messages")
                    and isinstance(target.value, ast.Name)
                    and target.value.id == "ctx"
                ):
                    findings.append({
                        "severity": "error",
                        "check": "rail.prompt_write",
                        "message": f"{rel} 第 {node.lineno} 行：禁止直接写 ctx.prompt / ctx.messages，应使用 PromptSection",
                    })
        # 禁止读写 agent.rails / self.agent.rails 等 Rail 实例字段（含赋值、下标、方法调用）
        if isinstance(node, ast.Attribute) and node.attr == "rails":
            if not (isinstance(node.value, ast.Name) and node.value.id in ("self", "cls")):
                findings.append({
                    "severity": "error",
                    "check": "rail.isolation",
                    "message": f"{rel} 第 {node.lineno} 行：禁止读写 agent.rails 或其他 Rail 实例字段",
                })
        if not isinstance(node, ast.Call):
            continue
        name = _callee_name(node.func)
        if name == "add_section":
            sections = [
                _string_literal(k.value)
                for k in node.keywords
                if k.arg == "name" and _string_literal(k.value)
            ]
            # 官方规范 §5 用的是 add_section(PromptSection(name=..., content=...)) 位置参数形式
            for arg in node.args:
                if isinstance(arg, ast.Call) and _callee_name(arg.func) == "PromptSection":
                    for k in arg.keywords:
                        val = _string_literal(k.value)
                        if k.arg == "name" and val:
                            sections.append(val)
            if sections:
                uninit = methods.get("uninit")
                removed = set()
                if uninit is not None:
                    for inner in ast.walk(uninit):
                        if isinstance(inner, ast.Call) and _callee_name(inner.func) == "remove_section":
                            for arg in inner.args:
                                val = _string_literal(arg)
                                if val:
                                    removed.add(val)
                                elif isinstance(arg, ast.Call) and _callee_name(arg.func) == "PromptSection":
                                    for k in arg.keywords:
                                        kval = _string_literal(k.value)
                                        if k.arg == "name" and kval:
                                            removed.add(kval)
                            for k in inner.keywords:
                                kval = _string_literal(k.value)
                                if k.arg == "name" and kval:
                                    removed.add(kval)
                missing = sorted(set(sections) - removed)
                if missing:
                    findings.append({
                        "severity": "error",
                        "check": "rail.section_leak",
                        "message": f"{rel}: add_section 注入的 {missing} 未在 uninit 中 remove_section，可能跨会话泄漏",
                    })
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            chain = _callee_name(node.func.value) if isinstance(node.func.value, (ast.Attribute, ast.Name)) else None
            if (
                node.func.attr in ("prompt", "messages", "append", "extend", "insert", "pop", "clear", "update", "setdefault")
                and chain == "ctx"
            ) or (
                node.func.attr in ("append", "extend", "insert", "pop", "clear", "update", "setdefault")
                and isinstance(node.func.value, ast.Attribute)
                and node.func.value.attr in ("prompt", "messages")
                and isinstance(node.func.value.value, ast.Name)
                and node.func.value.value.id == "ctx"
            ):
                findings.append({
                    "severity": "error",
                    "check": "rail.prompt_write",
                    "message": f"{rel} 第 {node.lineno} 行：禁止直接写 ctx.prompt / ctx.messages，应使用 PromptSection",
                })


async def _rehearse_hot_load(plugin_dir: Path, manifest: dict[str, Any]) -> tuple[bool, str, list[str]]:
    """两次复现官方 canonical 热加载链，检测导入失败与 Tool already bound 残留。"""
    if not (manifest.get("tools") or manifest.get("rails")):
        return True, "包内无 tools / rails 代码组件，无需热加载预演", []
    env = {key: os.environ[key] for key in ENV_ALLOWLIST if key in os.environ}
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    try:
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            proc = subprocess.run(
                [sys.executable, "-B", "-c", _WORKER_CODE, str(plugin_dir.resolve())],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=WORKER_TIMEOUT_SEC,
                check=False,
                env=env,
            )
        else:
            # Offload the blocking subprocess so async invoke does not stall the event loop.
            proc = await loop.run_in_executor(
                None,
                lambda: subprocess.run(
                    [sys.executable, "-B", "-c", _WORKER_CODE, str(plugin_dir.resolve())],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=WORKER_TIMEOUT_SEC,
                    check=False,
                    env=env,
                ),
            )
    except (OSError, subprocess.SubprocessError) as exc:
        return False, f"热加载预演子进程启动失败: {exc}", []
    output = (proc.stderr or "").strip().splitlines()
    marker = "__HOT_LOAD_REHEARSAL_RESULT__"
    results = [line[len(marker):] for line in output if line.startswith(marker)]
    if not results:
        return False, f"热加载预演无结果输出（exit={proc.returncode}）: {(proc.stderr or '')[-400:]}", []
    try:
        payload = json.loads(results[-1])
    except json.JSONDecodeError as exc:
        return False, f"热加载预演结果解析失败: {exc}", []
    notes: list[str] = []
    failures = []
    for idx, item in enumerate(payload.get("passes") or []):
        notes.extend(item.get("notes") or [])
        if not item.get("ok"):
            failures.append(f"第 {idx + 1} 次加载失败: {item.get('error')}")
    if failures:
        return False, "; ".join(failures), notes
    return True, "两次等价规范热加载均通过（第二遍未抛出重复实例化/绑定异常）", notes


class HotLoadRehearseTool(Tool):
    """对本地插件包执行规范热加载预演与静态契约检查。"""

    def __init__(self) -> None:
        super().__init__(
            ToolCard(
                id="hot_load_rehearse",
                name="hot_load_rehearse",
                description=(
                    "插件包提交 PR 前的热加载预演与规范体检工具：传入 plugin_dir，"
                    "可选传入 catalog_path，两次复现官方热加载链并检测绑定残留、"
                    "manifest 漂移、ToolCard 契约、Rail 提示词段泄漏与 import 期副作用。"
                    "只读本地目录，不写文件、不联网。"
                ),
                input_params={
                    "type": "object",
                    "properties": {
                        "plugin_dir": {
                            "type": "string",
                            "description": "待检查插件包目录的绝对路径或相对路径",
                        },
                        "catalog_path": {
                            "type": "string",
                            "description": "可选：仓库 catalog/catalog.json 路径，用于版本一致性核对",
                        },
                    },
                    "required": ["plugin_dir"],
                },
            )
        )

    async def invoke(self, inputs: Any, **kwargs: Any) -> dict[str, Any]:
        try:
            return await self._run_check(inputs)
        except Exception as exc:  # noqa: BLE001 — 静态检查异常必须诚实降级为 success=false
            return {"success": False, "error": f"预演检查执行失败: {exc}"}

    async def _run_check(self, inputs: Any) -> dict[str, Any]:
        plugin_dir_raw = inputs.get("plugin_dir") if isinstance(inputs, dict) else getattr(inputs, "plugin_dir", None)
        catalog_raw = inputs.get("catalog_path") if isinstance(inputs, dict) else getattr(inputs, "catalog_path", None)
        if not isinstance(plugin_dir_raw, str) or not plugin_dir_raw.strip():
            return {"success": False, "error": "缺少必填参数 plugin_dir"}
        plugin_dir = Path(plugin_dir_raw).expanduser().resolve()
        if not plugin_dir.is_dir():
            return {"success": False, "error": f"插件包目录不存在: {plugin_dir}"}
        catalog_file = Path(catalog_raw).expanduser().resolve() if isinstance(catalog_raw, str) and catalog_raw.strip() else None

        findings: list[dict[str, Any]] = []
        manifest = _read_manifest(plugin_dir, findings)
        if manifest is None:
            return {"success": False, "error": "manifest 不可读", "findings": findings, "plugin_dir": str(plugin_dir)}

        _check_manifest(plugin_dir, manifest, findings)
        _check_paths_and_skills(plugin_dir, manifest, findings)
        _check_catalog(manifest, catalog_file, findings)
        for idx, item in enumerate(manifest.get("tools") or []):
            rel = str(item.get("file") or "") if isinstance(item, dict) else ""
            target = (plugin_dir / rel).resolve()
            if target.is_file() and target.is_relative_to(plugin_dir):
                _check_tool_source(target, findings)
        for idx, item in enumerate(manifest.get("rails") or []):
            rel = str(item.get("file") or "") if isinstance(item, dict) else ""
            target = (plugin_dir / rel).resolve()
            if target.is_file() and target.is_relative_to(plugin_dir):
                _check_rail_source(target, findings)

        hot_ok, hot_message, hot_notes = await _rehearse_hot_load(plugin_dir, manifest)
        if not hot_ok:
            findings.append({"severity": "error", "check": "hot_load", "message": hot_message})

        errors = [f for f in findings if f["severity"] == "error"]
        warnings = [f for f in findings if f["severity"] == "warning"]
        return {
            "success": not errors,
            "plugin_id": manifest.get("id"),
            "version": manifest.get("version"),
            "plugin_dir": str(plugin_dir),
            "error_count": len(errors),
            "warning_count": len(warnings),
            "hot_load": {"ok": hot_ok, "message": hot_message, "notes": hot_notes},
            "errors": errors,
            "warnings": warnings,
        }

    async def stream(self, inputs: Any, **kwargs: Any):
        yield await self.invoke(inputs, **kwargs)
