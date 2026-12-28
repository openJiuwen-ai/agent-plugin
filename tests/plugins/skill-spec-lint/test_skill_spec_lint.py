# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""skill-spec-lint 行为测试。"""

from __future__ import annotations

import asyncio
import importlib.util
from pathlib import Path

import pytest

pytest.importorskip("openjiuwen")

REPO_ROOT = Path(__file__).resolve().parents[3]
TOOL_PATH = REPO_ROOT / "plugins" / "skill-spec-lint" / "tools" / "lint_skill_spec_tool.py"


def _load():
    spec = importlib.util.spec_from_file_location("lint_skill_spec_tool_under_test", TOOL_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def tool():
    return _load().LintSkillSpecTool()


def _invoke(tool, **kwargs):
    return asyncio.run(tool.invoke(kwargs))


def _checks(result):
    return {item["check"] for item in result["errors"]}


def test_is_real_tool(tool):
    from openjiuwen.core.foundation.tool import Tool

    assert isinstance(tool, Tool)
    assert tool.card.id == "lint_skill_spec"


def test_missing_source(tool):
    assert _invoke(tool)["success"] is False
    assert _invoke(tool, source="")["success"] is False
    assert _invoke(tool, source="---\nname: x\n---\n", skill_name=123)["success"] is False


def test_clean_skill_passes(tool):
    src = "---\nname: demo-skill\ndescription: Demo skill.\n---\n# Body\n"
    res = _invoke(tool, source=src, skill_name="demo-skill")
    assert res["success"] is True, res
    assert res["summary"]["closed"] is True
    assert res["error_count"] == 0


def test_rejects_bad_close_fences(tool):
    for bad in ("----\n", "--- trailing\n", "  ---\n"):
        src = "---\nname: demo-skill\ndescription: x\n" + bad + "body\n"
        res = _invoke(tool, source=src)
        assert res["success"] is False, bad
        assert "frontmatter.close_fence" in _checks(res), bad


def test_rejects_bad_open_fence(tool):
    src = "---name: demo-skill\ndescription: x\n---\nbody\n"
    res = _invoke(tool, source=src)
    assert res["success"] is False
    assert "frontmatter.open_fence" in _checks(res)


def test_detects_required_and_duplicate_keys(tool):
    src = "---\nname: demo\ndescription: x\nname: other\n---\n"
    res = _invoke(tool, source=src)
    assert res["success"] is False
    assert "frontmatter.duplicate_key" in _checks(res)
    missing = _invoke(tool, source="---\nname: demo\n---\n")
    assert "frontmatter.required" in _checks(missing)


def test_detects_name_mismatch(tool):
    res = _invoke(tool, source="---\nname: other\ndescription: x\n---\n", skill_name="demo-skill")
    assert res["success"] is False
    assert "frontmatter.name_mismatch" in _checks(res)


def test_detects_duplicate_role_ids_in_block_and_inline_lists(tool):
    inline = "---\nkind: swarm-skill\nname: demo\ndescription: x\nroles: [\"a\", \" a \", \"b\"]\n---\n"
    assert "frontmatter.duplicate_role_id" in _checks(_invoke(tool, source=inline))
    block = "---\nkind: swarm-skill\nname: demo\ndescription: x\nroles:\n  - id: a\n  - id: a\n---\n"
    assert "frontmatter.duplicate_role_id" in _checks(_invoke(tool, source=block))
    multiline = (
        "---\nkind: swarm-skill\nname: demo\ndescription: x\nroles:\n"
        "  - id: a\n    kind: worker\n  - id: a\n    kind: worker\n---\n"
    )
    assert "frontmatter.duplicate_role_id" in _checks(_invoke(tool, source=multiline))
    with_comment = (
        "---\nkind: swarm-skill\nname: demo\ndescription: x\nroles: # role list\n"
        "  - kind: worker\n    id: a\n  - kind: worker\n    id: a\n---\n"
    )
    assert "frontmatter.duplicate_role_id" in _checks(_invoke(tool, source=with_comment))


def test_escaped_quotes_are_valid_yaml(tool):
    src = '---\nname: demo\ndescription: "say \\"hi\\" # not comment"\n---\n'
    res = _invoke(tool, source=src)
    assert "frontmatter.syntax" not in _checks(res)



def test_truncation_never_false_passes_and_strict_scalars(tool):
    src = "---\nname: demo\n" + ("  ignored: 1\n" * 600) + "---\n"
    res = _invoke(tool, source=src)
    assert res["success"] is False
    assert res["truncated"] is True
    assert res["total_error_count"] >= 1
    assert "frontmatter.required" in _checks(res)
    warn_only = "---\nname: demo\ndescription: x\n" + ("  ignored: 1\n" * 600) + "---\n"
    res_warn = _invoke(tool, source=warn_only)
    assert res_warn["truncated"] is True
    assert res_warn["error_count"] == 0
    assert res_warn["success"] is False
    broken = _invoke(tool, source='---\nname: "abc\ndescription: x\n---\n')
    assert "frontmatter.syntax" in _checks(broken)
    trailing = _invoke(tool, source='---\nname: "abc" trailing\ndescription: x\n---\n')
    assert "frontmatter.syntax" in _checks(trailing)


def test_bounds_and_syntax(tool):
    assert _invoke(tool, source="x" * 200_001)["success"] is False
    too_long = _invoke(tool, source="---\nname: a\ndescription: b\n---\n" + ("x" * 200_001))
    assert too_long["success"] is False
    assert "error" in too_long and "上限" in too_long["error"]
    assert "errors" not in too_long
    res = _invoke(tool, source="---\n=bad\n---\n")
    assert res["success"] is False
    assert "frontmatter.syntax" in _checks(res)


def test_stream_yields_one_result(tool):
    async def _run():
        return [x async for x in tool.stream({"source": "---\nname: a\ndescription: b\n---\n"})]

    out = asyncio.run(_run())
    assert len(out) == 1
    assert out[0]["success"] is True
