# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""Plugin contract preflight from a caller-supplied file map.

Pure stdlib; no filesystem reads/writes, no network access, no subprocess, no
secrets. All file contents come from caller-supplied inputs.
"""

from __future__ import annotations

import ast
import json
import re
from typing import Any

from openjiuwen.core.foundation.tool import Tool, ToolCard

NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]*[a-z0-9]$")
SEMVER_RE = re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+$")
CATEGORIES = {"Design", "Engineering", "Life", "IndustryConsultant", "Others"}
LEGACY_CAMEL_KEYS = {
    "packageType": "package_type",
    "displayName": "display_name",
    "displayDescription": "display_description",
    "defaultInitInput": "default_init_input",
    "defaultInitPrompt": "default_init_input",
    "quickInputs": "quick_inputs",
}
# agentCard 也是旧式驼峰键，但规范只允许删除（插件是能力包，不是人设），
# 不能给出「改为 agent_card」这种违反 plugin-spec.md §1.3 的建议。
LEGACY_FORBIDDEN_CAMEL_KEYS = ("agentCard",)
FORBIDDEN_ROOT_KEYS = ("persona", "agent_card", "model", "subagents", "memories", "rubrics", "mcps")
FORBIDDEN_OUTPUT_PARAMS = {"artifact_root", "output_root", "workspace_root", "base_output_dir", "absolute_path"}
CAPABILITY_FIELDS = ("skills", "tools", "rails")
I18N_FIELDS = ("display_name", "display_description", "default_init_input")
UTF8_BOM = b"\xef\xbb\xbf"
MAX_FILES = 200
MAX_FILE_BYTES = 512_000
MAX_FINDINGS = 2000


class _Truncated(Exception):
    """Internal signal to stop checking once MAX_FINDINGS is reached."""


def _append_finding(findings: list[dict[str, Any]], finding: dict[str, Any]) -> None:
    """Append a finding under MAX_FINDINGS; raise _Truncated once the cap is reached."""
    if len(findings) >= MAX_FINDINGS:
        raise _Truncated
    findings.append(finding)


def _no_duplicate_keys(pairs: list[tuple[str, Any]]) -> list[str]:
    seen: set[str] = set()
    dup: list[str] = []
    dup_seen: set[str] = set()
    for key, _ in pairs:
        if key in seen and key not in dup_seen:
            dup.append(key)
            dup_seen.add(key)
        seen.add(key)
    return dup


def _decode_text(raw: Any) -> tuple[str | None, bool, str | None]:
    if isinstance(raw, str):
        try:
            data = raw.encode("utf-8")
        except UnicodeEncodeError as exc:
            return None, False, f"文本含无法编码为 UTF-8 的字符（如孤立代理项）: {exc}"
    elif isinstance(raw, dict):
        import base64

        if "base64" in raw and isinstance(raw["base64"], str):
            try:
                data = base64.b64decode(re.sub(r"\s+", "", raw["base64"]), validate=True)
            except ValueError as exc:
                return None, False, f"base64 解码失败: {exc}"
        elif "hex" in raw and isinstance(raw["hex"], str):
            try:
                data = bytes.fromhex(re.sub(r"\s+", "", raw["hex"]))
            except ValueError as exc:
                return None, False, f"hex 解码失败: {exc}"
        else:
            return None, False, "文件值必须是字符串或 base64/hex 对象"
    else:
        return None, False, "文件值必须是字符串或 base64/hex 对象"
    if len(data) > MAX_FILE_BYTES:
        return None, False, f"单文件超过 {MAX_FILE_BYTES} 字节上限"
    has_bom = data.startswith(UTF8_BOM)
    try:
        return data.decode("utf-8-sig" if has_bom else "utf-8"), has_bom, None
    except UnicodeDecodeError as exc:
        return None, has_bom, f"UTF-8 解码失败: {exc}"


def _is_i18n(value: Any) -> bool:
    return isinstance(value, dict) and all(isinstance(value.get(k), str) and value[k].strip() for k in ("en", "zh"))


def _normalize(path: str) -> str:
    parts = [p for p in path.replace("\\", "/").split("/") if p not in ("", ".")]
    return "/".join(parts)


class LintPluginContractTool(Tool):
    """按官方 plugin-spec 校验调用方提供的插件文件映射。"""

    def __init__(self) -> None:
        super().__init__(
            ToolCard(
                id="lint_plugin_contract",
                name="lint_plugin_contract",
                description=(
                    "插件契约预检工具：传入 plugin_id 与 files（{相对路径: 文本内容 或 {'base64'/'hex': ...}}），"
                    "按官方 docs/plugin-spec.md 预检 manifest 字段、禁用字段、双语展示字段、"
                    "default_init_input 与 quick_inputs[0] 一致性、声明路径存在性、SKILL.md frontmatter、"
                    "JSON 重复键、UTF-8 BOM 与 ToolCard Schema。只读入参，不写文件、不联网。"
                ),
                input_params={
                    "type": "object",
                    "properties": {
                        "plugin_id": {
                            "type": "string",
                            "description": "插件 id（必须等于包目录名，kebab-case）",
                        },
                        "files": {
                            "type": "object",
                            "description": "插件包内文件映射：键为相对路径，值为文本内容或 base64/hex 对象",
                        },
                    },
                    "required": ["plugin_id", "files"],
                },
            )
        )

    async def invoke(self, inputs: Any, **kwargs: Any) -> dict[str, Any]:
        findings: list[dict[str, Any]] = []
        decoded: dict[str, str] = {}
        try:
            return await self._collect_findings(inputs, findings, decoded)
        except _Truncated:
            return self._result(findings, len(decoded), truncated=True)

    async def _collect_findings(
        self,
        inputs: Any,
        findings: list[dict[str, Any]],
        decoded: dict[str, str],
    ) -> dict[str, Any]:
        plugin_id = inputs.get("plugin_id") if isinstance(inputs, dict) else getattr(inputs, "plugin_id", None)
        files = inputs.get("files") if isinstance(inputs, dict) else getattr(inputs, "files", None)
        if not isinstance(plugin_id, str) or not NAME_RE.match(plugin_id):
            return {"success": False, "error": "plugin_id 必须是 kebab-case 字符串"}
        if not isinstance(files, dict) or not files:
            return {"success": False, "error": "缺少必填参数 files（非空对象）"}
        if len(files) > MAX_FILES:
            return {"success": False, "error": f"文件数超过 {MAX_FILES} 上限"}
        for path, raw in files.items():
            if not isinstance(path, str) or not path or path.startswith(("/", "\\")) or re.match(r"^[A-Za-z]:", path) or ".." in path.replace("\\", "/").split("/"):
                _append_finding(findings, {"severity": "error", "check": "path", "file": str(path), "message": "路径必须是相对路径且不得包含 .."})
                continue
            norm = _normalize(path)
            if not norm:
                _append_finding(findings, {"severity": "error", "check": "path", "file": path, "message": "归一化后路径为空"})
                continue
            if norm in decoded:
                _append_finding(findings, {"severity": "error", "check": "path.collision", "file": path, "message": f"归一化路径 {norm!r} 与已有文件冲突"})
                continue
            text, has_bom, err = _decode_text(raw)
            if err is not None or text is None:
                _append_finding(findings, {"severity": "error", "check": "encoding", "file": path, "message": err or "解码失败"})
                continue
            if has_bom:
                _append_finding(findings, {"severity": "error", "check": "utf8_bom", "file": path, "message": "文件含 UTF-8 BOM，部分加载器会拒绝解析"})
            decoded[norm] = text

        manifest_path = f"{plugin_id}/manifest.json"
        # 也接受直接以 manifest.json 为根的文件映射
        if manifest_path not in decoded and "manifest.json" in decoded:
            manifest_path = "manifest.json"
        manifest_text = decoded.get(manifest_path)

        def _add(check: str, file: str, message: str, severity: str = "error") -> None:
            _append_finding(findings, {"severity": severity, "check": check, "file": file, "message": message})

        if manifest_text is None:
            _add("manifest.missing", manifest_path, "缺少 manifest.json")
            return self._result(findings, len(decoded), truncated=False)
        try:
            manifest = json.loads(manifest_text, object_pairs_hook=lambda pairs: self._keep_duplicates(pairs, manifest_path, findings))
        except (json.JSONDecodeError, RecursionError, ValueError) as exc:
            _add("manifest.json_syntax", manifest_path, f"manifest.json 解析失败: {exc}")
            return self._result(findings, 1, truncated=False)
        if not isinstance(manifest, dict):
            _add("manifest", manifest_path, "manifest.json 顶层必须是对象")
            return self._result(findings, 1, truncated=False)

        checked_files = 1

        if manifest.get("id") != plugin_id:
            _add("manifest.id", manifest_path, f"id {manifest.get('id')!r} 必须等于 {plugin_id!r}")
        if manifest.get("package_type") != "plugin":
            _add("manifest.package_type", manifest_path, "package_type 必须为 'plugin'")
        if manifest.get("source") != "local":
            _add("manifest.source", manifest_path, "source 必须为 'local'")
        if not isinstance(manifest.get("version"), str) or not SEMVER_RE.match(manifest["version"]):
            _add("manifest.version", manifest_path, "version 必须是 semver")
        for key in FORBIDDEN_ROOT_KEYS:
            if key in manifest:
                _add("manifest.forbidden", manifest_path, f"禁止声明 {key!r}")
        for old in LEGACY_FORBIDDEN_CAMEL_KEYS:
            if old in manifest:
                _add("manifest.legacy_camel", manifest_path, f"旧式驼峰键 {old!r} 属于插件禁止字段，应整段删除（plugin-spec §1.3）")
        for old, new in LEGACY_CAMEL_KEYS.items():
            if old in manifest:
                _add("manifest.legacy_camel", manifest_path, f"旧式驼峰键 {old!r} 应改为 {new!r}")
        for field in ("name", "description", "category"):
            if not isinstance(manifest.get(field), str) or not manifest[field].strip():
                _add(f"manifest.{field}", manifest_path, f"{field} 必填且为非空字符串")
        if isinstance(manifest.get("category"), str) and manifest["category"] not in CATEGORIES:
            _add("manifest.category", manifest_path, f"category 必须是 {sorted(CATEGORIES)} 之一")
        for field in CAPABILITY_FIELDS:
            val = manifest.get(field)
            if val is None:
                continue
            if not isinstance(val, list):
                _add(f"manifest.{field}", manifest_path, f"{field} 必须是数组")
                continue
            if val == []:
                _add("manifest.empty_capability", manifest_path, f"{field} 是空数组，应整段省略")
        if not any(isinstance(manifest.get(f), list) and manifest[f] for f in CAPABILITY_FIELDS):
            _add("manifest.capability", manifest_path, "至少声明一类 skills / tools / rails")
        for field in I18N_FIELDS:
            if not _is_i18n(manifest.get(field)):
                _add(f"manifest.{field}", manifest_path, f"{field} 缺少完整 en+zh 双语字段")
        for field in ("tags", "quick_inputs"):
            val = manifest.get(field)
            if not isinstance(val, list) or len(val) != 3 or not all(_is_i18n(x) for x in val):
                _add(f"manifest.{field}", manifest_path, f"{field} 必须是 3 项完整双语列表")
        qi = manifest.get("quick_inputs")
        if isinstance(qi, list) and qi and isinstance(manifest.get("default_init_input"), dict) and manifest["default_init_input"] != qi[0]:
            _add(
                "manifest.default_init_input",
                manifest_path,
                "default_init_input 必须与 quick_inputs[0] 逐字一致",
            )

        root_prefix = manifest_path[: -len("manifest.json")]
        readme_path = f"{root_prefix}README.md"
        if readme_path not in decoded:
            _add("readme.missing", readme_path, "缺少 README.md")
        checked_paths: set[str] = {manifest_path}
        skills_list = manifest.get("skills") or []
        if not isinstance(skills_list, list):
            _add("manifest.skills", manifest_path, "skills 必须是数组")
            skills_list = []
        for idx, item in enumerate(skills_list):
            if not isinstance(item, dict) or not isinstance(item.get("mode", "all"), str) or item.get("mode", "all") not in ("all", "auto_list"):
                _add("skill.mode", manifest_path, f"skills[{idx}].mode 只能是 all / auto_list")
            rel = item.get("dir") if isinstance(item, dict) else item
            if not isinstance(rel, str) or not rel:
                _add(f"skills[{idx}]", manifest_path, "skills 条目缺少 dir")
                continue
            if rel.startswith(("/", "\\")) or re.match(r"^[A-Za-z]:", rel) or ".." in rel.replace("\\", "/").split("/"):
                _add("declared_path.invalid", manifest_path, f"skills[{idx}].dir 必须是包内相对路径: {rel!r}")
                continue
            skill_dir = _normalize(root_prefix + rel)
            if not skill_dir.startswith(root_prefix):
                _add("declared_path.invalid", manifest_path, f"skills[{idx}].dir 越出包根目录: {rel!r}")
                continue
            skill_md = f"{skill_dir}/SKILL.md"
            if skill_md not in decoded:
                _add("skill.missing", skill_md, "声明的 skill 目录缺少 SKILL.md")
                continue
            checked_files += skill_md not in checked_paths
            checked_paths.add(skill_md)
            text = decoded[skill_md]
            match = re.match(r"^---\s*\n(.*?)\n---", text, re.DOTALL)
            if not match:
                _add("skill.frontmatter", skill_md, "缺少 YAML frontmatter")
                continue
            front = match.group(1)
            name = re.search(r"^name\s*:\s*['\"]?([^'\"\s]+)['\"]?\s*$", front, re.MULTILINE)
            if not name or name.group(1) != skill_dir.split("/")[-1]:
                _add("skill.frontmatter", skill_md, "frontmatter name 必须等于技能目录名")
            if not re.search(r"^description\s*:\s*\S", front, re.MULTILINE):
                _add("skill.frontmatter", skill_md, "frontmatter 缺少 description")

        for field in ("tools", "rails"):
            cap_list = manifest.get(field) or []
            if not isinstance(cap_list, list):
                _add(f"manifest.{field}", manifest_path, f"{field} 必须是数组")
                continue
            for idx, item in enumerate(cap_list):
                if not isinstance(item, dict):
                    _add(f"{field}[{idx}]", manifest_path, "条目必须是对象")
                    continue
                if not _is_i18n(item.get("display_name")) or not _is_i18n(item.get("display_description")):
                    _add(f"{field}[{idx}].display", manifest_path, "缺少双语 display_name / display_description")
                rel = item.get("file")
                if not isinstance(rel, str) or not rel:
                    _add(f"{field}[{idx}].file", manifest_path, "缺少 file 路径")
                    continue
                if rel.startswith(("/", "\\")) or re.match(r"^[A-Za-z]:", rel) or ".." in rel.replace("\\", "/").split("/"):
                    _add("declared_path.invalid", manifest_path, f"{field}[{idx}].file 必须是包内相对路径: {rel!r}")
                    continue
                target = _normalize(root_prefix + rel)
                if not target.startswith(root_prefix):
                    _add("declared_path.invalid", manifest_path, f"{field}[{idx}].file 越出包根目录: {rel!r}")
                    continue
                src = decoded.get(target)
                if src is None:
                    _add("declared_file.missing", target, "manifest 声明的文件不存在于 files 映射中")
                    continue
                checked_files += target not in checked_paths
                checked_paths.add(target)
                try:
                    tree = ast.parse(src, filename=target)
                except (SyntaxError, ValueError, RecursionError, MemoryError) as exc:
                    _add("python.syntax", target, f"Python 语法错误: {exc}")
                    continue
                cls_name = item.get("class")
                cls = next((n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == cls_name), None)
                if cls is None:
                    _add("declared_class.missing", target, f"未找到类 {cls_name!r}")
                    continue
                if field == "tools":
                    self._check_tool_card(cls, target, findings)
                elif not any(isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name in (
                    "before_invoke", "after_invoke", "before_model_call", "after_model_call",
                    "before_tool_call", "after_tool_call", "before_task_iteration", "after_task_iteration",
                ) for n in cls.body):
                    _add("rail.hooks", target, "Rail 未实现任何生命周期钩子")

        for path, text in decoded.items():
            if path in checked_paths:
                continue
            checked_files += 1
            checked_paths.add(path)
            if path.endswith(".json") and path != manifest_path:
                try:
                    json.loads(text, object_pairs_hook=lambda pairs: self._keep_duplicates(pairs, path, findings))
                except (json.JSONDecodeError, RecursionError, ValueError) as exc:
                    _add("json_syntax", path, f"JSON 解析失败: {exc}")
            elif path.endswith(".py"):
                try:
                    ast.parse(text, filename=path)
                except (SyntaxError, ValueError, RecursionError, MemoryError) as exc:
                    _add("python.syntax", path, f"Python 语法错误: {exc}")
        return self._result(findings, checked_files, truncated=False)

    def _keep_duplicates(self, pairs: list[tuple[str, Any]], path: str, findings: list[dict[str, Any]]) -> dict[str, Any]:
        for key in _no_duplicate_keys(pairs):
            _append_finding(findings, {"severity": "error", "check": "json.duplicate_key", "file": path, "message": f"JSON 重复键 {key!r}"})
        return dict(pairs)

    def _check_tool_card(self, cls: ast.ClassDef, path: str, findings: list[dict[str, Any]]) -> None:
        def _add(check: str, message: str) -> None:
            _append_finding(findings, {"severity": "error", "check": check, "file": path, "message": message})
        init = next((n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == "__init__"), None)
        call = None
        if init is not None:
            for node in ast.walk(init):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "__init__":
                    if isinstance(node.func.value, ast.Call) and isinstance(node.func.value.func, ast.Name) and node.func.value.func.id == "super":
                        call = next((arg for arg in node.args if isinstance(arg, ast.Call) and isinstance(arg.func, ast.Name) and arg.func.id == "ToolCard"), None)
                        if call is not None:
                            break
        if call is None:
            _add("toolcard.missing", "未在 __init__ 的 super().__init__(ToolCard(...)) 中找到字面量 ToolCard 调用")
            return
        kwargs = {kw.arg: kw.value for kw in call.keywords if kw.arg}
        for key in ("id", "name"):
            val = kwargs.get(key)
            if not isinstance(val, ast.Constant) or not isinstance(val.value, str) or not val.value.strip():
                _add("toolcard.field", f"ToolCard 必须显式设置非空字面量 {key!r}")
        desc = kwargs.get("description")
        if not isinstance(desc, ast.Constant) or not isinstance(desc.value, str) or not desc.value.strip():
            _add("toolcard.description", "ToolCard 必须设置非空字面量 description")
        params = kwargs.get("input_params")
        if not isinstance(params, ast.Dict):
            _add("toolcard.schema", "ToolCard.input_params 必须是字面量 object Schema")
            return
        type_val = next((v.value for k, v in zip(params.keys, params.values) if isinstance(k, ast.Constant) and k.value == "type" and isinstance(v, ast.Constant)), None)
        if type_val != "object":
            _add("toolcard.schema", 'input_params 必须含 "type": "object"')
        props = next((v for k, v in zip(params.keys, params.values) if isinstance(k, ast.Constant) and k.value == "properties"), None)
        keys = set()
        if isinstance(props, ast.Dict):
            for k in props.keys:
                if isinstance(k, ast.Constant) and isinstance(k.value, str):
                    keys.add(k.value)
            forbidden = sorted(keys & FORBIDDEN_OUTPUT_PARAMS)
            if forbidden:
                _add("toolcard.schema", f"properties 禁止暴露 {forbidden}")
        req = next((v for k, v in zip(params.keys, params.values) if isinstance(k, ast.Constant) and k.value == "required"), None)
        if isinstance(req, (ast.List, ast.Tuple)):
            req_keys = {e.value for e in req.elts if isinstance(e, ast.Constant) and isinstance(e.value, str)}
            unknown = sorted(req_keys - keys) if isinstance(props, ast.Dict) else sorted(req_keys)
            if unknown:
                _add("toolcard.schema", f"required 引用未声明参数 {unknown}")
        if not any(isinstance(n, ast.AsyncFunctionDef) and n.name == "invoke" for n in cls.body):
            _add("toolcard.invoke", "缺少 async def invoke(...)")

    @staticmethod
    def _result(findings: list[dict[str, Any]], checked_files: int, truncated: bool = False) -> dict[str, Any]:
        errors = [f for f in findings if f["severity"] == "error"]
        warnings = [f for f in findings if f["severity"] == "warning"]
        return {
            "success": not errors,
            "checked_files": checked_files,
            "truncated": truncated,
            "error_count": len(errors),
            "warning_count": len(warnings),
            "errors": errors,
            "warnings": warnings,
        }

    async def stream(self, inputs: Any, **kwargs: Any):
        yield await self.invoke(inputs, **kwargs)
