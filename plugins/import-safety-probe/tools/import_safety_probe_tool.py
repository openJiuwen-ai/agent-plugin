# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""Offline AST audit for import-time side effects and dependency hygiene.

Pure stdlib; no file writes, no network access, no subprocess, no secrets.
All source text comes from caller-supplied inputs.
"""

from __future__ import annotations

import ast
import sys
from typing import Any

from openjiuwen.core.foundation.tool import Tool, ToolCard

MAX_SOURCE_CHARS = 200_000
MAX_SOURCES = 200
MAX_TOTAL_CHARS = 2_000_000
MAX_FINDINGS = 500
_STDLIB_FALLBACK = frozenset({
    '__future__', '_abc', '_aix_support', '_android_support', '_apple_support', '_ast', '_asyncio', '_bisect', '_blake2', '_bz2', '_codecs', '_codecs_cn', '_codecs_hk', '_codecs_iso2022', '_codecs_jp', '_codecs_kr', '_codecs_tw', '_collections', '_collections_abc', '_colorize', '_compat_pickle', '_compression', '_contextvars', '_csv', '_ctypes', '_curses', '_curses_panel', '_datetime', '_dbm', '_decimal', '_elementtree', '_frozen_importlib', '_frozen_importlib_external', '_functools', '_gdbm', '_hashlib', '_heapq', '_imp', '_interpchannels', '_interpqueues', '_interpreters', '_io', '_ios_support', '_json', '_locale', '_lsprof', '_lzma', '_markupbase', '_md5', '_multibytecodec', '_multiprocessing', '_opcode', '_opcode_metadata', '_operator', '_osx_support', '_overlapped', '_pickle', '_posixshmem', '_posixsubprocess', '_py_abc', '_pydatetime', '_pydecimal', '_pyio', '_pylong', '_pyrepl', '_queue', '_random', '_scproxy', '_sha1', '_sha2', '_sha3', '_signal', '_sitebuiltins', '_socket', '_sqlite3', '_sre', '_ssl', '_stat', '_statistics', '_string', '_strptime', '_struct', '_suggestions', '_symtable', '_sysconfig', '_thread', '_threading_local', '_tkinter', '_tokenize', '_tracemalloc', '_typing', '_uuid', '_warnings', '_weakref', '_weakrefset', '_winapi', '_wmi', '_zoneinfo', 'abc', 'aifc', 'antigravity', 'argparse', 'array', 'ast', 'asyncio', 'atexit', 'audioop', 'base64', 'bdb', 'binascii', 'bisect', 'builtins', 'bz2', 'cProfile', 'calendar', 'cgi', 'cgitb', 'chunk', 'cmath', 'cmd', 'code', 'codecs', 'codeop', 'collections', 'colorsys', 'compileall', 'concurrent', 'configparser', 'contextlib', 'contextvars', 'copy', 'copyreg', 'crypt', 'csv', 'ctypes', 'curses', 'dataclasses', 'datetime', 'dbm', 'decimal', 'difflib', 'dis', 'distutils', 'doctest', 'email', 'encodings', 'ensurepip', 'enum', 'errno', 'faulthandler', 'fcntl', 'filecmp', 'fileinput', 'fnmatch', 'fractions', 'ftplib', 'functools', 'gc', 'genericpath', 'getopt', 'getpass', 'gettext', 'glob', 'graphlib', 'grp', 'gzip', 'hashlib', 'heapq', 'hmac', 'html', 'http', 'idlelib', 'imaplib', 'imghdr', 'importlib', 'inspect', 'io', 'ipaddress', 'itertools', 'json', 'keyword', 'lib2to3', 'linecache', 'locale', 'logging', 'lzma', 'mailbox', 'mailcap', 'marshal', 'math', 'mimetypes', 'mmap', 'modulefinder', 'msvcrt', 'multiprocessing', 'netrc', 'nntplib', 'nt', 'ntpath', 'nturl2path', 'numbers', 'opcode', 'operator', 'optparse', 'os', 'pathlib', 'pdb', 'pickle', 'pickletools', 'pipes', 'pkgutil', 'platform', 'plistlib', 'poplib', 'posix', 'posixpath', 'pprint', 'profile', 'pstats', 'pty', 'pwd', 'py_compile', 'pyclbr', 'pydoc', 'pydoc_data', 'pyexpat', 'queue', 'quopri', 'random', 're', 'readline', 'reprlib', 'resource', 'rlcompleter', 'runpy', 'sched', 'secrets', 'select', 'selectors', 'shelve', 'shlex', 'shutil', 'signal', 'site', 'smtpd', 'smtplib', 'sndhdr', 'socket', 'socketserver', 'spwd', 'sqlite3', 'sre_compile', 'sre_constants', 'sre_parse', 'ssl', 'stat', 'statistics', 'string', 'stringprep', 'struct', 'subprocess', 'symtable', 'sys', 'sysconfig', 'syslog', 'tabnanny', 'tarfile', 'telnetlib', 'tempfile', 'termios', 'textwrap', 'this', 'threading', 'time', 'timeit', 'tkinter', 'token', 'tokenize', 'tomllib', 'trace', 'traceback', 'tracemalloc', 'tty', 'turtle', 'turtledemo', 'types', 'typing', 'unicodedata', 'unittest', 'urllib', 'uu', 'uuid', 'venv', 'warnings', 'wave', 'weakref', 'webbrowser', 'winreg', 'winsound', 'wsgiref', 'xdrlib', 'xml', 'xmlrpc', 'zipapp', 'zipfile', 'zipimport', 'zlib', 'zoneinfo',
})


def _stdlib_names() -> frozenset[str]:
    names = getattr(sys, "stdlib_module_names", None)
    return frozenset(names) if names else _STDLIB_FALLBACK


_STDLIB_NAMES = _stdlib_names()
SIDE_EFFECT_MODULES: dict[str, set[str]] = {
    "os": {"system", "popen", "spawn", "getcwd", "chdir", "fchdir", "execl", "execle",
           "execlp", "execlpe", "execv", "execve", "execvp", "execvpe", "putenv",
           "remove", "unlink", "rmdir", "mkdir", "makedirs", "rename", "replace"},
    "subprocess": {"run", "call", "check_call", "check_output", "Popen", "getoutput", "getstatusoutput"},
    "socket": {"socket", "create_connection", "create_server", "getaddrinfo", "gethostbyname"},
    "requests": {"get", "post", "put", "delete", "patch", "head", "request", "Session"},
    "urllib": {"urlopen", "request", "urlretrieve"},
    "shutil": {"rmtree", "copy", "copytree", "move"},
    "http": {"request", "client"},
    "ftplib": {"FTP", "FTP_TLS"},
    "pathlib": {"cwd"},
}
PATH_WRITE_METHODS = {"write_text", "write_bytes", "unlink", "mkdir", "touch"}
IMPORT_SIDE_EFFECT_NAMES = {n for names in SIDE_EFFECT_MODULES.values() for n in names} | {
    "run",
    "call",
    "check_call",
    "check_output",
    "system",
    "popen",
    "cwd",
}
# 宿主运行时与官方插件包内允许导入的模块前缀
RUNTIME_PREFIXES = ("openjiuwen", "jiuwenswarm")


def _callee_name(func: ast.expr) -> str:
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return ""


def _root_name(node: ast.expr) -> str:
    while isinstance(node, ast.Attribute):
        node = node.value
    return node.id if isinstance(node, ast.Name) else ""


def _import_time_calls(tree: ast.Module) -> list[ast.Call]:
    """只收集模块顶层立即执行的调用，真正跳过函数体/方法体与 lambda 体。"""
    out: list[ast.Call] = []

    def walk_expr(node: ast.AST) -> None:
        stack = [node]
        while stack:
            cur = stack.pop()
            if isinstance(cur, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                # Function/lambda bodies are lazy, but decorators and default
                # argument expressions execute at definition/import time.
                args = getattr(cur, "args", None)
                if isinstance(cur, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    for deco in cur.decorator_list:
                        stack.append(deco)
                if args is not None:
                    for part in (*args.defaults, *args.kw_defaults):
                        if part is not None:
                            stack.append(part)
                continue
            if isinstance(cur, ast.Call):
                out.append(cur)
            stack.extend(ast.iter_child_nodes(cur))

    try_stmt = (ast.Try, ast.TryStar) if hasattr(ast, "TryStar") else (ast.Try,)
    top_stmt = (ast.Expr, ast.Assign, ast.AnnAssign, ast.AugAssign, ast.Delete,
                ast.If, ast.For, ast.While, ast.With, ast.Assert, ast.Raise) + try_stmt
    if hasattr(ast, "Match"):
        top_stmt += (ast.Match,)
    for node in tree.body:
        if isinstance(node, top_stmt):
            walk_expr(node)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            for deco in node.decorator_list:
                walk_expr(deco)
            args = getattr(node, "args", None)
            if args is not None:
                for part in (*args.defaults, *args.kw_defaults):
                    if part is not None:
                        walk_expr(part)
            if isinstance(node, ast.ClassDef):
                for base in node.bases:
                    walk_expr(base)
                for stmt in node.body:
                    if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        for deco in stmt.decorator_list:
                            walk_expr(deco)
                        args = stmt.args
                        for part in (*args.defaults, *args.kw_defaults):
                            if part is not None:
                                walk_expr(part)
                    else:
                        walk_expr(stmt)
    return out


def _all_imports(tree: ast.Module) -> list[tuple[int, str, str, ast.Import | ast.ImportFrom]]:
    """Collect import nodes reachable at module load time (top-level/try/if/class body).

    Imports inside function/method/lambda bodies are lazy and cannot crash
    plugin loading, so they are excluded from the load-time dependency audit.
    """
    out: list[tuple[int, str, str, ast.Import | ast.ImportFrom]] = []

    def walk(node: ast.AST, in_type_checking: bool = False) -> None:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            # Only decorators and argument defaults execute at load time.
            for deco in getattr(node, "decorator_list", ()):
                walk(deco, in_type_checking)
            args = getattr(node, "args", None)
            if args is not None:
                for part in (*args.defaults, *args.kw_defaults):
                    if part is not None:
                        walk(part, in_type_checking)
            return
        if isinstance(node, ast.If) and not in_type_checking:
            test = node.test
            is_tc = (
                isinstance(test, ast.Name)
                and test.id == "TYPE_CHECKING"
            ) or (
                isinstance(test, ast.Attribute)
                and test.attr == "TYPE_CHECKING"
            ) or (
                isinstance(test, ast.Constant)
                and test.value is False
            )
            if is_tc:
                return
        if isinstance(node, ast.Import):
            if in_type_checking:
                return
            for alias in node.names:
                out.append((node.lineno, alias.name, alias.asname or alias.name.split(".")[0], node))
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            if in_type_checking:
                return
            for alias in node.names:
                out.append((node.lineno, node.module, alias.asname or alias.name, node))
        for child in ast.iter_child_nodes(node):
            walk(child, in_type_checking)

    walk(tree)
    return out


def _import_alias_map(tree: ast.Module) -> dict[str, tuple[str, str]]:
    """Map top-level imported aliases to (root_module, member_name).

    ``import os as _os`` -> ``{"_os": ("os", "")}``
    ``from subprocess import run as r`` -> ``{"r": ("subprocess", "run")}``
    Only import-time bindings are included; function-local imports do not
    shadow module-level aliases during top-level side-effect analysis.
    """
    mapping: dict[str, tuple[str, str]] = {}
    try_stmt = (ast.Try, ast.TryStar) if hasattr(ast, "TryStar") else (ast.Try,)
    top_stmt = (ast.Import, ast.ImportFrom, ast.Assign, ast.AnnAssign, ast.AugAssign,
                ast.Delete, ast.Expr, ast.If, ast.For, ast.While, ast.With,
                ast.Assert, ast.Raise, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef) + try_stmt
    if hasattr(ast, "Match"):
        top_stmt += (ast.Match,)

    def walk(node: ast.AST) -> None:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)):
            # Local imports inside a function/class body never bind module-level
            # aliases; only its decorators and argument defaults do.
            for deco in getattr(node, "decorator_list", ()):
                walk(deco)
            args = getattr(node, "args", None)
            if args is not None:
                for part in (*args.defaults, *args.kw_defaults):
                    if part is not None:
                        walk(part)
            return
        if isinstance(node, ast.Import):
            for alias in node.names:
                mapping[alias.asname or alias.name.split(".")[0]] = (alias.name.split(".")[0], "")
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            root = node.module.split(".")[0]
            for alias in node.names:
                mapping[alias.asname or alias.name] = (root, alias.name)
        for child in ast.iter_child_nodes(node):
            walk(child)

    for node in tree.body:
        if isinstance(node, top_stmt):
            walk(node)
    return mapping


def _is_guarded_import(node: ast.AST, tree: ast.Module, parent_map: dict[int, ast.AST] | None = None) -> bool:
    """判断 import 是否位于 Try 的 body 内且 handler 捕获 ImportError/ModuleNotFoundError/Exception。"""
    if parent_map is None:
        parent_map = {}
        for parent in ast.walk(tree):
            for child in ast.iter_child_nodes(parent):
                parent_map[id(child)] = parent
    try_stmt = (ast.Try, ast.TryStar) if hasattr(ast, "TryStar") else (ast.Try,)
    cur = node
    while id(cur) in parent_map:
        parent = parent_map[id(cur)]
        if isinstance(parent, try_stmt):
            # cur is always a direct child of parent, so membership in parent.body
            # is O(1) identity check; no recursive subtree scan needed.
            if any(inner is cur for inner in parent.body) and any(
                h.type is None or _handler_catches_import_error(h.type)
                for h in parent.handlers
            ):
                return True
        cur = parent
    return False


def _contains_node(node: ast.AST, target: ast.AST) -> bool:
    return any(child is target or _contains_node(child, target) for child in ast.iter_child_nodes(node))


def _handler_catches_import_error(expr: ast.expr) -> bool:
    texts = [n.id if isinstance(n, ast.Name) else getattr(n, "attr", "") for n in ast.walk(expr)]
    return any(t in ("ImportError", "ModuleNotFoundError", "Exception") for t in texts)


def _audit_source(
    source: str, allowed_deps: set[str], findings: list[dict[str, Any]], module_name: str
) -> dict[str, Any]:
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError, RecursionError) as exc:
        findings.append({"severity": "error", "check": "import.syntax", "module": module_name, "line": 0, "message": f"Python 解析失败: {exc}"})
        return {"imports": [], "third_party": [], "side_effect_calls": 0, "parse_error": True}

    imports = _all_imports(tree)
    alias_map = _import_alias_map(tree)
    parent_map: dict[int, ast.AST] = {}
    for parent in ast.walk(tree):
        for child in ast.iter_child_nodes(parent):
            parent_map[id(child)] = parent
    third_party: list[str] = []
    seen_findings: set[tuple] = set()
    for lineno, module, alias, import_node in imports:
        root = module.split(".")[0]
        if root in _STDLIB_NAMES or root in RUNTIME_PREFIXES:
            continue
        if root not in third_party:
            third_party.append(root)
        if root not in allowed_deps and not _is_guarded_import(import_node, tree, parent_map):
            key = ("import.unguarded_third_party", lineno, root)
            if key not in seen_findings:
                seen_findings.add(key)
                findings.append({
                "severity": "error",
                "check": "import.unguarded_third_party",
                "module": module_name,
                "line": lineno,
                "message": f"三方依赖 {root!r} 未列入 allowed_deps 且无 ImportError 降级，依赖缺失会直接导致装载崩溃",
            })

    calls = _import_time_calls(tree)
    side_effects = 0
    for call in calls:
        name = _callee_name(call.func)
        hit = False
        if isinstance(call.func, ast.Attribute):
            root = _root_name(call.func.value)
            root = alias_map.get(root, (root, ""))[0]
            if name in PATH_WRITE_METHODS:
                hit = True
            elif name in ("open", "exec", "eval", "compile"):
                # Only provider modules that actually execute or open resources
                # are import-time side effects; re.compile / webbrowser.open are not.
                # An empty root covers common receiver expressions like Path(...).open('w').
                if name == "compile":
                    hit = root in ("builtins", "")
                else:
                    hit = (root in SIDE_EFFECT_MODULES or root == "builtins") or (
                        name == "open"
                        and root in ("", "io", "codecs", "tarfile", "pathlib", "builtins")
                    )
            elif name in IMPORT_SIDE_EFFECT_NAMES:
                hit = root in SIDE_EFFECT_MODULES and name in SIDE_EFFECT_MODULES[root]
        elif isinstance(call.func, ast.Name):
            root, member = alias_map.get(name, ("", ""))
            checked_name = member or name
            if checked_name == "compile" and root == "re":
                # `from re import compile` is pure regex compilation.
                hit = False
            elif checked_name in ("open", "exec", "eval", "compile"):
                hit = root in ("", "builtins") or (
                    root in ("io", "codecs", "tarfile", "pathlib")
                    and checked_name == "open"
                ) or (
                    root in SIDE_EFFECT_MODULES
                    and checked_name in SIDE_EFFECT_MODULES[root]
                )
            elif root in SIDE_EFFECT_MODULES and checked_name in SIDE_EFFECT_MODULES[root]:
                hit = True
        if hit:
            side_effects += 1
            findings.append({
                "severity": "error",
                "check": "import.side_effect",
                "module": module_name,
                "line": call.lineno,
                "message": f"模块顶层调用 {ast.unparse(call.func)} 属于 import 期副作用",
            })
    return {
        "imports": sorted({m for _, m, _, _ in imports}),
        "third_party": sorted(set(third_party)),
        "side_effect_calls": side_effects,
        "parse_error": False,
    }


class ImportSafetyProbeTool(Tool):
    """按官方 review-checklist 第 1、4 条离线审计插件源码的导入安全性。"""

    def __init__(self) -> None:
        super().__init__(
            ToolCard(
                id="import_safety_probe",
                name="import_safety_probe",
                description=(
                    "导入安全体检工具：传入 sources（{模块名: Python 源码文本}）与可选 allowed_deps"
                    "（已在 README/PR 声明的三方依赖白名单），按官方 review-checklist 第 1、4 条"
                    "用 AST 检查模块顶层立即执行的副作用调用（网络/子进程/文件写入/exec）与"
                    "未声明、无 ImportError 降级的三方导入。只读入参、不写文件、不联网、不执行被测代码。"
                ),
                input_params={
                    "type": "object",
                    "properties": {
                        "sources": {
                            "type": "object",
                            "description": "模块名到 Python 源码文本的映射",
                        },
                        "allowed_deps": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "可选：已声明的三方依赖根模块名白名单",
                        },
                    },
                    "required": ["sources"],
                },
            )
        )

    async def invoke(self, inputs: Any, **kwargs: Any) -> dict[str, Any]:
        try:
            return await self._run_probe(inputs)
        except (ValueError, TypeError, RecursionError) as exc:
            return {"success": False, "error": f"导入安全体检失败: {exc}"}

    async def _run_probe(self, inputs: Any) -> dict[str, Any]:
        sources = inputs.get("sources") if isinstance(inputs, dict) else getattr(inputs, "sources", None)
        if not isinstance(sources, dict) or not sources:
            return {"success": False, "error": "缺少必填参数 sources（非空对象）"}
        allowed_raw = inputs.get("allowed_deps") if isinstance(inputs, dict) else getattr(inputs, "allowed_deps", None)
        if allowed_raw is None:
            allowed: set[str] = set()
        elif isinstance(allowed_raw, list) and all(isinstance(x, str) for x in allowed_raw):
            allowed = {x.split(".")[0] for x in allowed_raw}
        else:
            return {"success": False, "error": "allowed_deps 必须是字符串数组"}

        findings: list[dict[str, Any]] = []
        summary: dict[str, Any] = {}
        skipped_modules: list[str] = []
        total_chars = 0
        processed = 0
        for name, src in sources.items():
            if len(findings) >= MAX_FINDINGS or processed >= MAX_SOURCES or total_chars > MAX_TOTAL_CHARS:
                skipped_modules.append(str(name))
                continue
            if not isinstance(name, str) or not isinstance(src, str):
                findings.append({"severity": "error", "check": "input", "module": str(name), "line": 0, "message": "sources 键与值必须是字符串"})
                continue
            if len(src) > MAX_SOURCE_CHARS:
                findings.append({"severity": "error", "check": "input.limit", "module": name, "line": 0, "message": f"模块 {name!r} 超过 {MAX_SOURCE_CHARS} 字符上限"})
                continue
            total_chars += len(src)
            processed += 1
            summary[name] = _audit_source(src, allowed, findings, name)
        total = len(findings) + len(skipped_modules)
        truncated = total > MAX_FINDINGS or bool(skipped_modules)
        if len(findings) > MAX_FINDINGS:
            findings = findings[:MAX_FINDINGS]
        errors = [f for f in findings if f["severity"] == "error"]
        warnings = [f for f in findings if f["severity"] == "warning"]
        return {
            "success": not errors and not truncated,
            "summary": summary,
            "truncated": truncated,
            "skipped_modules": skipped_modules,
            "dropped_count": max(0, total - len(findings)),
            "error_count": len(errors),
            "warning_count": len(warnings),
            "errors": errors,
            "warnings": warnings,
        }

    async def stream(self, inputs: Any, **kwargs: Any):
        yield await self.invoke(inputs, **kwargs)
