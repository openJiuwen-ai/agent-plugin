# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""rail-contract-audit 行为测试。"""

from __future__ import annotations

import asyncio
import importlib.util
import json
from pathlib import Path

import pytest

pytest.importorskip("openjiuwen")

REPO_ROOT = Path(__file__).resolve().parents[3]
TOOL_PATH = REPO_ROOT / "plugins" / "rail-contract-audit" / "tools" / "audit_rail_source_tool.py"


def _load():
    spec = importlib.util.spec_from_file_location("audit_rail_source_tool_under_test", TOOL_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def tool():
    return _load().AuditRailSourceTool()


def _invoke(tool, **kwargs):
    return asyncio.run(tool.invoke(kwargs))


def _checks(result):
    return {item["check"] for item in result["errors"]}


def _good_rail():
    return (
        "from openjiuwen.harness.rails.base import DeepAgentRail\n"
        "from openjiuwen.harness.prompts import PromptSection\n"
        "class GoodRail(DeepAgentRail):\n"
        "    def __init__(self):\n"
        "        super().__init__()\n"
        "        self._agent = None\n"
        "    def init(self, agent):\n"
        "        self._agent = agent\n"
        "    def uninit(self, agent):\n"
        "        builder = getattr(agent, 'system_prompt_builder', None)\n"
        "        if builder:\n"
        "            builder.remove_section(PromptSection(name='guide_sec'))\n"
        "        self._agent = None\n"
        "    async def before_model_call(self, ctx):\n"
        "        ctx.system_prompt_builder.add_section(PromptSection(name='guide_sec', content={'cn':'x','en':'y'}))\n"
    )


def test_is_real_tool(tool):
    from openjiuwen.core.foundation.tool import Tool

    assert isinstance(tool, Tool)
    assert tool.card.id == "audit_rail_source"


def test_missing_source(tool):
    assert _invoke(tool)["success"] is False
    assert _invoke(tool, source="")["success"] is False


def test_clean_rail_passes(tool):
    res = _invoke(tool, source=_good_rail())
    assert res["success"] is True, res
    assert res["summary"]["hooks"] == ["before_model_call"]
    assert res["summary"]["sections_added"] == ["guide_sec"]
    assert res["summary"]["sections_removed"] == ["guide_sec"]
    assert res["error_count"] == 0


def test_detects_missing_hooks_and_init_params(tool):
    source = (
        "from openjiuwen.harness.rails.base import DeepAgentRail\n"
        "class BadRail(DeepAgentRail):\n"
        "    def __init__(self, required):\n"
        "        self.required = required\n"
    )
    res = _invoke(tool, source=source)
    assert res["success"] is False
    assert {"rail.hooks", "rail.no_arg_init"} <= _checks(res)


def test_detects_prompt_section_leak(tool):
    source = _good_rail().replace("builder.remove_section(PromptSection(name='guide_sec'))", "pass")
    res = _invoke(tool, source=source)
    assert res["success"] is False
    assert "rail.section_leak" in _checks(res)


def test_detects_prompt_write_and_rails_isolation(tool):
    source = _good_rail() + (
        "        ctx.prompt = 'overwrite'\n"
        "        self._agent.rails.append('x')\n"
    )
    res = _invoke(tool, source=source)
    assert res["success"] is False
    assert {"rail.prompt_write", "rail.isolation"} <= _checks(res)


def test_detects_cwd_and_forbidden_root(tool):
    source = "import os\nartifact_root = os.getcwd()\n" + _good_rail()
    res = _invoke(tool, source=source)
    assert res["success"] is False
    assert {"rail.cwd", "rail.forbidden_root"} <= _checks(res)


def test_detects_swallowed_exception_as_warning(tool):
    source = _good_rail() + (
        "    def before_invoke(self, ctx):\n"
        "        try:\n"
        "            pass\n"
        "        except Exception:\n"
        "            pass\n"
    )
    res = _invoke(tool, source=source)
    assert res["success"] is True
    assert "rail.swallowed_exception" in {w["check"] for w in res["warnings"]}


def test_event_log_checks(tool):
    log = json.dumps([{"event": "BEFORE_INVOKE"}, {"event": "ERROR", "exception": "AbortError"}])
    res = _invoke(tool, source=_good_rail(), event_log=log)
    assert res["success"] is True
    warn_checks = {w["check"] for w in res["warnings"]}
    assert {"event.after_invoke_missing", "event.callback_exception"} <= warn_checks
    assert _invoke(tool, source=_good_rail(), event_log="{}")["success"] is False


def test_syntax_and_bounds(tool):
    assert _invoke(tool, source="class X(:\n")["success"] is False
    assert _invoke(tool, source="class X: pass\x00")["success"] is False
    assert _invoke(tool, source="x" * 200_001)["success"] is False


def test_truncation_is_honest_and_package_write_requires_file(tool):
    base = _good_rail()
    many = "    def before_invoke(self, ctx):\n" + "        try:\n            pass\n        except Exception:\n            pass\n" * 600
    source = base + "\n" + many
    res = _invoke(tool, source=source)
    assert res["success"] is False
    assert res["truncated"] is True
    assert res["dropped_count"] > 0
    assert res["error_count"] == 0
    error_source = source + "    def after_invoke(self, ctx):\n        ctx.builder.add_section('leaked_sec')\n"
    res_err = _invoke(tool, source=error_source)
    assert "rail.section_leak" in _checks(res_err)
    dynamic_sec = base + "        ctx.builder.add_section(self._sec)\n"
    assert "rail.section_dynamic" in {w["check"] for w in _invoke(tool, source=dynamic_sec)["warnings"]}
    assert _invoke(tool, source=base + "        Path('/tmp/work.log').open('w')\n")["success"] is True
    write_file = base + "        with open(Path(__file__).parent / 'run.log', 'w'):\n            pass\n"
    assert "rail.package_write" in _checks(_invoke(tool, source=write_file))
    path_open = base + "        with Path(__file__).parent.joinpath('run.log').open('w'):\n            pass\n"
    assert "rail.package_write" in _checks(_invoke(tool, source=path_open))
    self_state = base + "        self.messages = []\n"
    assert _invoke(tool, source=self_state)["success"] is True
    inplace = base + "        ctx.messages.append('x')\n"
    assert "rail.prompt_write" in _checks(_invoke(tool, source=inplace))
    lowercase_log = json.dumps([{"event": "before_invoke"}, {"event": "other"}])
    assert "event.after_invoke_missing" in {w["check"] for w in _invoke(tool, source=base, event_log=lowercase_log)["warnings"]}


def test_stream_yields_one_result(tool):
    async def _run():
        return [x async for x in tool.stream({"source": _good_rail()})]

    out = asyncio.run(_run())
    assert len(out) == 1
    assert out[0]["success"] is True
