# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""hot-load-rehearsal 行为测试：覆盖正向预演与真实缺陷检出。"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import shutil
from pathlib import Path

import pytest

pytest.importorskip("openjiuwen")

REPO_ROOT = Path(__file__).resolve().parents[3]
PLUGIN_DIR = REPO_ROOT / "plugins" / "hot-load-rehearsal"
TOOL_PATH = PLUGIN_DIR / "tools" / "hot_load_rehearse_tool.py"
HAS_RUNTIME = importlib.util.find_spec("openjiuwen") is not None


def _load_tool_module():
    spec = importlib.util.spec_from_file_location("hot_load_rehearse_tool_under_test", TOOL_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def tool():
    return _load_tool_module().HotLoadRehearseTool()


@pytest.fixture
def plugin_copy(tmp_path):
    target = tmp_path / "hot-load-rehearsal"
    shutil.copytree(PLUGIN_DIR, target)
    return target


def _invoke(tool, plugin_dir, catalog_path=None):
    inputs = {"plugin_dir": str(plugin_dir)}
    if catalog_path is not None:
        inputs["catalog_path"] = str(catalog_path)
    return asyncio.run(tool.invoke(inputs))


def _checks(result):
    return {item["check"] for item in result["errors"]}


def _read_manifest(path):
    return json.loads((path / "manifest.json").read_text(encoding="utf-8"))


def _write_manifest(path, data):
    (path / "manifest.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def test_is_real_tool(tool):
    from openjiuwen.core.foundation.tool import Tool

    assert isinstance(tool, Tool)
    assert tool.card.id == "hot_load_rehearse"


def test_missing_plugin_dir(tool, tmp_path):
    result = asyncio.run(tool.invoke({"plugin_dir": str(tmp_path / "nonexistent")}))
    assert result["success"] is False
    assert "error" in result


def test_missing_required_param(tool):
    result = asyncio.run(tool.invoke({}))
    assert result["success"] is False
    assert "plugin_dir" in result["error"]


def test_self_rehearsal_passes(tool, plugin_copy):
    before = sorted(str(p.relative_to(plugin_copy)) for p in plugin_copy.rglob("*"))
    result = _invoke(tool, plugin_copy)
    assert result["success"] is True, result
    assert result["error_count"] == 0
    assert result["plugin_id"] == "hot-load-rehearsal"
    if HAS_RUNTIME:
        assert result["hot_load"]["ok"] is True
        assert len([n for n in result["hot_load"]["notes"] if n.startswith("pass1 ")]) >= 1
        assert len([n for n in result["hot_load"]["notes"] if n.startswith("pass2 ")]) >= 1
    after = sorted(str(p.relative_to(plugin_copy)) for p in plugin_copy.rglob("*"))
    assert before == after, "预演不得在被检查插件目录内写入任何文件"


def test_two_pass_hot_load_and_negative_detection(tool, plugin_copy):
    """Two hot-load passes are executed and a second-pass binding failure is reported by invoke."""
    import subprocess
    from unittest.mock import patch

    mod = _load_tool_module()
    assert "for pass_no in (1, 2)" in mod._WORKER_CODE
    assert "pass{pass_no}" in mod._WORKER_CODE
    marker = "__HOT_LOAD_REHEARSAL_RESULT__"

    def _fake_run(payload):
        def _run(cmd, **kwargs):
            return subprocess.CompletedProcess(
                cmd, 0, "", marker + json.dumps(payload, ensure_ascii=False) + "\n"
            )
        return _run

    with patch.object(mod.subprocess, "run", _fake_run({
        "passes": [
            {"ok": True, "notes": ["pass1 tool SampleTool: ToolCard id=sample"]},
            {"ok": True, "notes": ["pass2 tool SampleTool: ToolCard id=sample"]},
        ]
    })):
        ok, message, notes = asyncio.run(mod._rehearse_hot_load(plugin_copy, _read_manifest(plugin_copy)))
    assert ok is True, message
    assert [n for n in notes if n.startswith("pass1 ")] and [n for n in notes if n.startswith("pass2 ")]

    # Real failure path: worker returns a second-pass error, invoke surfaces check=hot_load.
    with patch.object(mod.subprocess, "run", _fake_run({
        "passes": [
            {"ok": True, "notes": ["pass1 tool SampleTool: ToolCard id=sample"]},
            {"ok": False, "error": "tools[0] pass2: Tool already bound", "notes": []},
        ]
    })):
        res = _invoke(tool, plugin_copy)
    assert res["success"] is False
    assert "hot_load" in _checks(res)
    assert "pass2" in str(res["errors"])


def test_real_worker_reports_broken_tool_import(tool, plugin_copy):
    """Run the actual worker subprocess on a broken plugin to verify check=hot_load."""
    spec = importlib.util.find_spec("openjiuwen.core.foundation.tool")
    if spec is None or not getattr(spec, "origin", None):
        pytest.skip("real openjiuwen runtime required for worker subprocess")
    manifest = _read_manifest(plugin_copy)
    tool_file = plugin_copy / manifest["tools"][0]["file"]
    tool_file.write_text("raise RuntimeError('boom_on_import')\n", encoding="utf-8")
    res = _invoke(tool, plugin_copy)
    assert res["success"] is False
    assert "hot_load" in _checks(res)
    assert "boom_on_import" in str(res["errors"])


def test_second_pass_binding_failure_is_reported(tool, plugin_copy):
    """Real worker second pass: a tool that binds state at import time fails."""
    spec = importlib.util.find_spec("openjiuwen.core.foundation.tool")
    if spec is None or not getattr(spec, "origin", None):
        pytest.skip("real openjiuwen runtime required for worker subprocess")
    manifest = _read_manifest(plugin_copy)
    tool_file = plugin_copy / manifest["tools"][0]["file"]
    class_name = manifest["tools"][0]["class"]
    tool_file.write_text(
        "import sys\n"
        "if 'second_pass_sentinel' in sys.modules:\n"
        "    raise RuntimeError('Tool already bound on second pass')\n"
        "sys.modules['second_pass_sentinel'] = True\n"
        "from openjiuwen.core.foundation.tool import Tool, ToolCard\n"
        f"class {class_name}(Tool):\n"
        "    def __init__(self):\n"
        "        super().__init__(ToolCard(id='injected', name='injected', "
        "description='x', input_params={'type': 'object', 'properties': {}}))\n"
        "    async def invoke(self, inputs, **kwargs):\n"
        "        return {'success': True}\n",
        encoding="utf-8",
    )
    res = _invoke(tool, plugin_copy)
    assert res["success"] is False
    assert "hot_load" in _checks(res)
    assert "pass2" in str(res["errors"])


def _collect_stream(tool, inputs):
    async def _run():
        return [item async for item in tool.stream(inputs)]

    return asyncio.run(_run())


def test_stream_yields_same_result(tool, plugin_copy):
    outputs = _collect_stream(tool, {"plugin_dir": str(plugin_copy)})
    assert len(outputs) == 1
    assert outputs[0]["success"] is True


def test_detects_manifest_id_drift(tool, plugin_copy):
    manifest = _read_manifest(plugin_copy)
    manifest["id"] = "other-name"
    _write_manifest(plugin_copy, manifest)
    result = _invoke(tool, plugin_copy)
    assert result["success"] is False
    assert "manifest.id" in _checks(result)


def test_detects_default_init_mismatch(tool, plugin_copy):
    manifest = _read_manifest(plugin_copy)
    manifest["default_init_input"]["zh"] = "另一句引导语"
    _write_manifest(plugin_copy, manifest)
    result = _invoke(tool, plugin_copy)
    assert result["success"] is False
    assert "manifest.default_init_input" in _checks(result)


def test_detects_forbidden_root_key(tool, plugin_copy):
    manifest = _read_manifest(plugin_copy)
    manifest["mcps"] = [{"name": "x"}]
    _write_manifest(plugin_copy, manifest)
    result = _invoke(tool, plugin_copy)
    assert result["success"] is False
    assert "manifest.forbidden" in _checks(result)


def test_detects_dev_files_in_package(tool, plugin_copy):
    (plugin_copy / "tests").mkdir()
    (plugin_copy / "tests" / "test_x.py").write_text("pass\n", encoding="utf-8")
    result = _invoke(tool, plugin_copy)
    assert result["success"] is False
    assert "package.1to1" in _checks(result)


def test_detects_placeholder_residue(tool, plugin_copy):
    skill_md = plugin_copy / "skills" / "hot-load-drill" / "SKILL.md"
    skill_md.write_text(skill_md.read_text(encoding="utf-8") + "\n[" + "TODO" + "]\n", encoding="utf-8")
    result = _invoke(tool, plugin_copy)
    assert result["success"] is False
    assert "package.todo" in _checks(result)


def test_detects_import_time_side_effect(tool, plugin_copy):
    tool_file = plugin_copy / "tools" / "hot_load_rehearse_tool.py"
    src = tool_file.read_text(encoding="utf-8")
    tool_file.write_text(src + "\nimport os\nCWD_SNAPSHOT = os.getcwd()\n", encoding="utf-8")
    result = _invoke(tool, plugin_copy)
    assert result["success"] is False
    assert "import.side_effect" in _checks(result)


def test_detects_forbidden_toolcard_param(tool, plugin_copy):
    tool_file = plugin_copy / "tools" / "hot_load_rehearse_tool.py"
    src = tool_file.read_text(encoding="utf-8")
    tool_file.write_text(
        src.replace('"plugin_dir": {', '"artifact_root": {"type": "string", "description": "x"},\n                        "plugin_dir": {'),
        encoding="utf-8",
    )
    result = _invoke(tool, plugin_copy)
    assert result["success"] is False
    assert "tool.card" in _checks(result)


def test_detects_catalog_version_drift(tool, plugin_copy, tmp_path):
    catalog = tmp_path / "catalog.json"
    catalog.write_text(
        json.dumps({"schema_version": 1, "plugins": [{"id": "hot-load-rehearsal", "version": "0.9.0"}]}),
        encoding="utf-8",
    )
    result = _invoke(tool, plugin_copy, catalog_path=catalog)
    assert result["success"] is False
    assert "catalog.version" in _checks(result)


def test_required_undeclared_param_detected_without_forbidden_param(tool, plugin_copy):
    tool_file = plugin_copy / "tools" / "hot_load_rehearse_tool.py"
    src = tool_file.read_text(encoding="utf-8")
    tool_file.write_text(src.replace('"required": ["plugin_dir"],', '"required": ["plugin_dir", "ghost_param"],'), encoding="utf-8")
    result = _invoke(tool, plugin_copy)
    assert result["success"] is False
    assert "tool.card" in _checks(result)
    assert any("ghost_param" in e["message"] for e in result["errors"])


def test_import_side_effect_detects_subprocess_import_and_no_fp_in_methods(tool, plugin_copy):
    tool_file = plugin_copy / "tools" / "hot_load_rehearse_tool.py"
    src = tool_file.read_text(encoding="utf-8")
    # 合规的函数体内调用不得被误报为 import 期副作用
    assert _invoke(tool, plugin_copy)["success"] is True
    # 顶层 from-import 裸名调用与 subprocess.run 必须被抓到
    tool_file.write_text(src + "\nfrom subprocess import run\nrun(['echo', 'hi'])\n", encoding="utf-8")
    result = _invoke(tool, plugin_copy)
    assert result["success"] is False
    assert "import.side_effect" in _checks(result)


def test_detects_rail_isolation_attribute_access(tool, tmp_path):
    """官方机器人 P2：agent.rails.append(x) 形态必须被 rail.isolation 抓到。"""
    pkg = tmp_path / "rail-isolation-plugin"
    (pkg / "rails").mkdir(parents=True)
    _write_manifest(
        pkg,
        {
            "version": "1.0.0",
            "package_type": "plugin",
            "id": "rail-isolation-plugin",
            "name": "隔离测试",
            "description": "用于验证 Rail 隔离检查。",
            "display_name": {"en": "Isolation Rail", "zh": "隔离测试"},
            "display_description": {"en": "Isolation rail fixture.", "zh": "隔离测试插件。"},
            "category": "Engineering",
            "source": "local",
            "default_init_input": {"en": "Check", "zh": "检查"},
            "tags": [{"en": "A", "zh": "甲"}, {"en": "B", "zh": "乙"}, {"en": "C", "zh": "丙"}],
            "quick_inputs": [
                {"en": "Check", "zh": "检查"},
                {"en": "Check2", "zh": "检查二"},
                {"en": "Check3", "zh": "检查三"},
            ],
            "rails": [
                {
                    "file": "rails/isolation_rail.py",
                    "class": "IsolationRail",
                    "display_name": {"en": "Isolation Rail", "zh": "隔离 Rail"},
                    "display_description": {"en": "Isolation rail.", "zh": "隔离 Rail。"},
                }
            ],
        },
    )
    (pkg / "README.md").write_text("# Isolation\n", encoding="utf-8")
    (pkg / "rails" / "isolation_rail.py").write_text(
        "from openjiuwen.harness.rails.base import DeepAgentRail\n"
        "class IsolationRail(DeepAgentRail):\n"
        "    def __init__(self):\n"
        "        super().__init__()\n"
        "    def init(self, agent):\n"
        "        self._agent = agent\n"
        "    def uninit(self, agent):\n"
        "        self._agent = None\n"
        "    def before_invoke(self, ctx):\n"
        "        self._agent.rails.append('x')\n",
        encoding="utf-8",
    )
    result = _invoke(tool, pkg)
    assert result["success"] is False
    assert "rail.isolation" in _checks(result)


def test_remove_section_promptsection_form_is_not_false_positive(tool, tmp_path):
    """官方机器人 P2：remove_section(PromptSection(name=...)) 合法写法不得误报泄漏。"""
    pkg = tmp_path / "clean-rail-plugin"
    (pkg / "rails").mkdir(parents=True)
    _write_manifest(
        pkg,
        {
            "version": "1.0.0",
            "package_type": "plugin",
            "id": "clean-rail-plugin",
            "name": "对称测试",
            "description": "用于验证 PromptSection 清理对称性。",
            "display_name": {"en": "Clean Rail", "zh": "对称测试"},
            "display_description": {"en": "Clean rail fixture.", "zh": "对称测试插件。"},
            "category": "Engineering",
            "source": "local",
            "default_init_input": {"en": "Check", "zh": "检查"},
            "tags": [{"en": "A", "zh": "甲"}, {"en": "B", "zh": "乙"}, {"en": "C", "zh": "丙"}],
            "quick_inputs": [
                {"en": "Check", "zh": "检查"},
                {"en": "Check2", "zh": "检查二"},
                {"en": "Check3", "zh": "检查三"},
            ],
            "rails": [
                {
                    "file": "rails/clean_rail.py",
                    "class": "CleanRail",
                    "display_name": {"en": "Clean Rail", "zh": "对称 Rail"},
                    "display_description": {"en": "Clean rail.", "zh": "对称 Rail。"},
                }
            ],
        },
    )
    (pkg / "README.md").write_text("# Clean\n", encoding="utf-8")
    (pkg / "rails" / "clean_rail.py").write_text(
        "from openjiuwen.harness.rails.base import DeepAgentRail\n"
        "from openjiuwen.harness.prompts import PromptSection\n"
        "class CleanRail(DeepAgentRail):\n"
        "    def __init__(self):\n"
        "        super().__init__()\n"
        "    def init(self, agent):\n"
        "        self._agent = agent\n"
        "    def uninit(self, agent):\n"
        "        builder = getattr(agent, 'prompt_builder', None)\n"
        "        if builder:\n"
        "            builder.remove_section(PromptSection(name='clean_section'))\n"
        "        self._agent = None\n"
        "    def before_model_call(self, ctx):\n"
        "        ctx.builder.add_section(PromptSection(name='clean_section', content={'cn': 'x', 'en': 'y'}))\n",
        encoding="utf-8",
    )
    result = _invoke(tool, pkg)
    assert "rail.section_leak" not in _checks(result)


def test_detects_rail_section_leak_without_hot_load(tool, tmp_path):
    """静态检查独立生效：构造一个含 Rail 提示词段泄漏的最小插件包。"""
    pkg = tmp_path / "leaky-rail-plugin"
    (pkg / "rails").mkdir(parents=True)
    _write_manifest(
        pkg,
        {
            "version": "1.0.0",
            "package_type": "plugin",
            "id": "leaky-rail-plugin",
            "name": "泄漏测试",
            "description": "用于验证 Rail 提示词段泄漏检测。",
            "display_name": {"en": "Leaky Rail", "zh": "泄漏测试"},
            "display_description": {"en": "Leaky rail fixture.", "zh": "泄漏测试插件。"},
            "category": "Engineering",
            "source": "local",
            "default_init_input": {"en": "Check", "zh": "检查"},
            "tags": [{"en": "A", "zh": "甲"}, {"en": "B", "zh": "乙"}, {"en": "C", "zh": "丙"}],
            "quick_inputs": [
                {"en": "Check", "zh": "检查"},
                {"en": "Check2", "zh": "检查二"},
                {"en": "Check3", "zh": "检查三"},
            ],
            "rails": [
                {
                    "file": "rails/leaky_rail.py",
                    "class": "LeakyRail",
                    "display_name": {"en": "Leaky Rail", "zh": "泄漏 Rail"},
                    "display_description": {"en": "Leaky rail.", "zh": "会泄漏的 Rail。"},
                }
            ],
        },
    )
    (pkg / "README.md").write_text("# Leaky\n", encoding="utf-8")
    (pkg / "rails" / "leaky_rail.py").write_text(
        "from openjiuwen.harness.rails.base import DeepAgentRail\n"
        "class LeakyRail(DeepAgentRail):\n"
        "    def __init__(self):\n"
        "        super().__init__()\n"
        "    def init(self, agent):\n"
        "        pass\n"
        "    def uninit(self, agent):\n"
        "        pass\n"
        "    def before_model_call(self, ctx):\n"
        "        builder = ctx.builder\n"
        "        builder.add_section(PromptSection(name='leaked_section', content={'cn': 'x', 'en': 'y'}))\n"
        "        ctx.prompt = 'overwrite'\n",
        encoding="utf-8",
    )
    result = _invoke(tool, pkg)
    assert result["success"] is False
    checks = _checks(result)
    assert "rail.section_leak" in checks
    assert "rail.prompt_write" in checks
