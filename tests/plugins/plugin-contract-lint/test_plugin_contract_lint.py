# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""plugin-contract-lint 行为测试。"""

from __future__ import annotations

import asyncio
import importlib.util
import json
from pathlib import Path

import pytest

pytest.importorskip("openjiuwen")

REPO_ROOT = Path(__file__).resolve().parents[3]
TOOL_PATH = REPO_ROOT / "plugins" / "plugin-contract-lint" / "tools" / "lint_plugin_contract_tool.py"


def _load():
    spec = importlib.util.spec_from_file_location("lint_plugin_contract_tool_under_test", TOOL_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def tool():
    return _load().LintPluginContractTool()


def _invoke(tool, **kwargs):
    return asyncio.run(tool.invoke(kwargs))


def _checks(result):
    return {item["check"] for item in result["errors"]}


def _good_bundle():
    manifest = {
        "version": "1.0.0",
        "package_type": "plugin",
        "id": "demo-plugin",
        "name": "演示插件",
        "description": "演示",
        "display_name": {"en": "Demo", "zh": "演示"},
        "display_description": {"en": "Demo plugin.", "zh": "演示插件。"},
        "category": "Engineering",
        "source": "local",
        "default_init_input": {"en": "Run demo", "zh": "运行演示"},
        "tags": [{"en": "A", "zh": "甲"}, {"en": "B", "zh": "乙"}, {"en": "C", "zh": "丙"}],
        "quick_inputs": [
            {"en": "Run demo", "zh": "运行演示"},
            {"en": "Step 2", "zh": "步骤二"},
            {"en": "Step 3", "zh": "步骤三"},
        ],
        "skills": [{"dir": "./skills/demo-skill", "mode": "all"}],
        "tools": [{
            "file": "tools/demo_tool.py",
            "class": "DemoTool",
            "display_name": {"en": "Demo Tool", "zh": "演示工具"},
            "display_description": {"en": "Demo.", "zh": "演示。"},
        }],
    }
    skill_md = "---\nname: demo-skill\ndescription: Demo skill.\n---\n# Demo\n"
    tool_py = (
        "from openjiuwen.core.foundation.tool import Tool, ToolCard\n"
        "class DemoTool(Tool):\n"
        "    def __init__(self):\n"
        "        super().__init__(ToolCard(id='demo_tool', name='demo_tool', description='Demo', "
        "input_params={'type': 'object', 'properties': {'text': {'type': 'string'}}, 'required': ['text']}))\n"
        "    async def invoke(self, inputs, **kwargs):\n"
        "        return {'success': True}\n"
        "    async def stream(self, inputs, **kwargs):\n"
        "        yield await self.invoke(inputs, **kwargs)\n"
    )
    return {
        "demo-plugin/manifest.json": json.dumps(manifest, ensure_ascii=False, indent=2),
        "demo-plugin/README.md": "# 演示插件\n",
        "demo-plugin/skills/demo-skill/SKILL.md": skill_md,
        "demo-plugin/tools/demo_tool.py": tool_py,
    }


def test_is_real_tool(tool):
    from openjiuwen.core.foundation.tool import Tool

    assert isinstance(tool, Tool)
    assert tool.card.id == "lint_plugin_contract"


def test_missing_params(tool):
    assert _invoke(tool, plugin_id="Bad_ID", files={})["success"] is False
    assert _invoke(tool, plugin_id="demo-plugin", files={})["success"] is False


def test_clean_bundle_passes(tool):
    res = _invoke(tool, plugin_id="demo-plugin", files=_good_bundle())
    assert res["success"] is True, res
    assert res["checked_files"] == 4
    assert res["error_count"] == 0


def test_detects_missing_declared_file(tool):
    files = _good_bundle()
    del files["demo-plugin/tools/demo_tool.py"]
    res = _invoke(tool, plugin_id="demo-plugin", files=files)
    assert res["success"] is False
    assert "declared_file.missing" in _checks(res)


def test_detects_missing_declared_class(tool):
    files = _good_bundle()
    files["demo-plugin/tools/demo_tool.py"] = files["demo-plugin/tools/demo_tool.py"].replace("class DemoTool", "class OtherTool")
    res = _invoke(tool, plugin_id="demo-plugin", files=files)
    assert res["success"] is False
    assert "declared_class.missing" in _checks(res)


def test_detects_skill_frontmatter_mismatch(tool):
    files = _good_bundle()
    files["demo-plugin/skills/demo-skill/SKILL.md"] = "---\nname: wrong-name\ndescription: x\n---\n"
    res = _invoke(tool, plugin_id="demo-plugin", files=files)
    assert res["success"] is False
    assert "skill.frontmatter" in _checks(res)


def test_detects_duplicate_json_keys(tool):
    files = _good_bundle()
    files["demo-plugin/manifest.json"] = files["demo-plugin/manifest.json"].replace('"version": "1.0.0",', '"version": "1.0.0", "version": "1.0.0",')
    res = _invoke(tool, plugin_id="demo-plugin", files=files)
    assert res["success"] is False
    assert "json.duplicate_key" in _checks(res)


def test_detects_default_init_mismatch_and_forbidden_key(tool):
    files = _good_bundle()
    m = json.loads(files["demo-plugin/manifest.json"])
    m["default_init_input"]["en"] = "Different"
    m["mcps"] = [{"name": "x"}]
    files["demo-plugin/manifest.json"] = json.dumps(m, ensure_ascii=False)
    res = _invoke(tool, plugin_id="demo-plugin", files=files)
    assert res["success"] is False
    assert {"manifest.default_init_input", "manifest.forbidden"} <= _checks(res)


def test_detects_toolcard_schema_error(tool):
    files = _good_bundle()
    files["demo-plugin/tools/demo_tool.py"] = files["demo-plugin/tools/demo_tool.py"].replace(
        "'required': ['text']", "'required': ['text', 'ghost']"
    )
    res = _invoke(tool, plugin_id="demo-plugin", files=files)
    assert res["success"] is False
    assert "toolcard.schema" in _checks(res)
    assert any("ghost" in e["message"] for e in res["errors"])


def test_detects_bom_and_unsafe_path(tool):
    files = _good_bundle()
    files["demo-plugin/manifest.json"] = "﻿" + files["demo-plugin/manifest.json"]
    files["../escape.json"] = "{}"
    res = _invoke(tool, plugin_id="demo-plugin", files=files)
    assert res["success"] is False
    assert {"utf8_bom", "path"} <= _checks(res)


def test_detects_path_collision_and_surrogate(tool):
    files = _good_bundle()
    files["demo-plugin/tools/./demo_tool.py"] = files["demo-plugin/tools/demo_tool.py"]
    res = _invoke(tool, plugin_id="demo-plugin", files=files)
    assert res["success"] is False
    assert "path.collision" in _checks(res)
    assert _invoke(tool, plugin_id="demo-plugin", files={"demo-plugin/manifest.json": "\ud800"})["success"] is False


def test_detects_absolute_declared_path(tool):
    files = _good_bundle()
    m = json.loads(files["demo-plugin/manifest.json"])
    m["tools"][0]["file"] = "/etc/passwd"
    files["demo-plugin/manifest.json"] = json.dumps(m, ensure_ascii=False)
    res = _invoke(tool, plugin_id="demo-plugin", files=files)
    assert res["success"] is False
    assert "declared_path.invalid" in _checks(res)


def test_rejects_non_list_capabilities_and_missing_spec_fields(tool):
    files = _good_bundle()
    m = json.loads(files["demo-plugin/manifest.json"])
    m["tools"] = 5
    m["skills"][0]["mode"] = "INVALID_MODE"
    for key in ("name", "description", "category"):
        del m[key]
    m["packageType"] = "plugin"
    files["demo-plugin/manifest.json"] = json.dumps(m, ensure_ascii=False)
    res = _invoke(tool, plugin_id="demo-plugin", files=files)
    assert res["success"] is False
    assert {"manifest.tools", "skill.mode", "manifest.name", "manifest.description", "manifest.category", "manifest.legacy_camel"} <= _checks(res)


def test_rejects_absolute_skill_dir_and_duplicate_key_flood(tool):
    files = _good_bundle()
    m = json.loads(files["demo-plugin/manifest.json"])
    m["skills"][0]["dir"] = "/outside/skills/evil"
    files["demo-plugin/manifest.json"] = json.dumps(m, ensure_ascii=False)
    files["outside/skills/evil/SKILL.md"] = "---\nname: evil\ndescription: x\n---\n"
    res = _invoke(tool, plugin_id="demo-plugin", files=files)
    assert res["success"] is False
    assert "declared_path.invalid" in _checks(res)

    many_dups = _good_bundle()
    many_dups["demo-plugin/manifest.json"] = (
        '{"id": "demo-plugin", '
        + ", ".join(f'"k{i}": 0, "k{i}": 0' for i in range(2100))
        + "}"
    )
    res2 = _invoke(tool, plugin_id="demo-plugin", files=many_dups)
    assert res2["truncated"] is True
    assert res2["success"] is False
    assert 2000 <= res2["error_count"] < 2100
    assert len(res2["errors"]) == res2["error_count"]


@pytest.mark.parametrize("field,entry", [
    ("skills", {"dir": ""}),
    ("tools", {"file": "", "display_name": {}, "display_description": {}}),
    ("rails", {"file": "", "display_name": {}, "display_description": {}}),
])
def test_large_manifest_caps_findings(tool, field, entry):
    manifest = {"id": "demo-plugin", field: [dict(entry) for _ in range(2500)]}
    res = _invoke(tool, plugin_id="demo-plugin", files={"demo-plugin/manifest.json": json.dumps(manifest)})
    assert res["success"] is False
    assert res["truncated"] is True
    assert res["error_count"] == 2000
    assert len(res["errors"]) == 2000


def test_nul_byte_in_declared_python_degrades(tool):
    files = _good_bundle()
    files["demo-plugin/tools/demo_tool.py"] = "class DemoTool(Tool):\n    pass\n\x00\n"
    res = _invoke(tool, plugin_id="demo-plugin", files=files)
    assert res["success"] is False
    assert "python.syntax" in _checks(res)


def test_agent_card_suggestion_does_not_point_to_forbidden_field(tool):
    """agentCard is forbidden in plugin-spec §1.3; fix guidance must not recommend agent_card."""
    files = _good_bundle()
    m = json.loads(files["demo-plugin/manifest.json"])
    m["agentCard"] = {"name": "old"}
    files["demo-plugin/manifest.json"] = json.dumps(m, ensure_ascii=False)
    res = _invoke(tool, plugin_id="demo-plugin", files=files)
    assert res["success"] is False
    assert "manifest.legacy_camel" in _checks(res)
    legacy_msgs = [e["message"] for e in res["errors"] if e["check"] == "manifest.legacy_camel"]
    assert any("agentCard" in msg for msg in legacy_msgs)
    assert all("agent_card" not in msg for msg in legacy_msgs)
    assert all("应改为" not in msg for msg in legacy_msgs)


def test_stream_yields_one_result(tool):
    async def _run():
        return [x async for x in tool.stream({"plugin_id": "demo-plugin", "files": _good_bundle()})]

    out = asyncio.run(_run())
    assert len(out) == 1
    assert out[0]["success"] is True
