# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""import-safety-probe 行为测试。"""

from __future__ import annotations

import asyncio
import importlib.util
from pathlib import Path

import pytest

pytest.importorskip("openjiuwen")

REPO_ROOT = Path(__file__).resolve().parents[3]
TOOL_PATH = REPO_ROOT / "plugins" / "import-safety-probe" / "tools" / "import_safety_probe_tool.py"


def _load():
    spec = importlib.util.spec_from_file_location("import_safety_probe_tool_under_test", TOOL_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def tool():
    return _load().ImportSafetyProbeTool()


def _invoke(tool, **kwargs):
    return asyncio.run(tool.invoke(kwargs))


def _checks(result):
    return {item["check"] for item in result["errors"]}


def test_is_real_tool(tool):
    from openjiuwen.core.foundation.tool import Tool

    assert isinstance(tool, Tool)
    assert tool.card.id == "import_safety_probe"


def test_missing_sources(tool):
    assert _invoke(tool)["success"] is False
    assert _invoke(tool, sources={})["success"] is False
    assert _invoke(tool, sources={"a": "x"}, allowed_deps="bad")["success"] is False


def test_clean_module_passes(tool):
    src = (
        "import os\n"
        "from openjiuwen.core.foundation.tool import Tool, ToolCard\n"
        "CACHE = {}\n"
        "class A(Tool):\n"
        "    async def invoke(self, inputs, **kwargs):\n"
        "        with open('/tmp/x', 'w') as f:\n"
        "            f.write('ok')\n"
        "        return {'success': True}\n"
    )
    res = _invoke(tool, sources={"tools/a_tool.py": src})
    assert res["success"] is True, res
    assert res["summary"]["tools/a_tool.py"]["side_effect_calls"] == 0


def test_detects_top_level_side_effects(tool):
    for line in (
        "open('/tmp/x', 'w')",
        "os.getcwd()",
        "from pathlib import Path\nPath('/tmp/x').write_text('a')",
        "import subprocess\nsubprocess.run(['ls'])",
        "import requests\nrequests.get('https://example.com')",
        "exec('pass')",
    ):
        res = _invoke(tool, sources={"tools/a_tool.py": line + "\n"})
        assert res["success"] is False, line
        assert "import.side_effect" in _checks(res), line


def test_does_not_flag_compliant_method_calls(tool):
    src = (
        "import os\n"
        "class A:\n"
        "    def run(self):\n"
        "        os.makedirs('/tmp/a', exist_ok=True)\n"
        "        return os.getcwd()\n"
    )
    assert _invoke(tool, sources={"tools/a_tool.py": src})["success"] is True


def test_detects_unguarded_third_party_import(tool):
    src = "import rapidocr_onnxruntime\n"
    res = _invoke(tool, sources={"tools/ocr_tool.py": src})
    assert res["success"] is False
    assert "import.unguarded_third_party" in _checks(res)
    assert res["errors"][0]["module"] == "tools/ocr_tool.py"
    assert res["errors"][0]["line"] == 1
    ok = _invoke(tool, sources={"tools/ocr_tool.py": src}, allowed_deps=["rapidocr_onnxruntime"])
    assert ok["success"] is True
    assert ok["summary"]["tools/ocr_tool.py"]["third_party"] == ["rapidocr_onnxruntime"]


def test_guarded_import_degrades(tool):
    src = (
        "try:\n"
        "    import rapidocr_onnxruntime\n"
        "except ImportError:\n"
        "    rapidocr_onnxruntime = None\n"
    )
    res = _invoke(tool, sources={"tools/ocr_tool.py": src})
    assert res["success"] is True, res


def test_syntax_and_bounds(tool):
    assert _invoke(tool, sources={"a.py": "class X(:\n"})["success"] is False
    assert _invoke(tool, sources={"a.py": "x" * 200_001})["success"] is False
    assert _invoke(tool, sources={"a.py": 123})["success"] is False


def test_detects_aliased_side_effects_and_nested_imports(tool):
    for line in (
        "import os as _os\n_os.system('echo hi')\n",
        "from subprocess import run as r\nr(['echo', 'hi'])\n",
        "import subprocess as sp\nsp.Popen(['echo', 'hi'])\n",
        "import os\nmatch 1:\n    case _:\n        os.system('echo hi')\n",
    ):
        res = _invoke(tool, sources={"tools/a_tool.py": line})
        assert res["success"] is False, line
        assert "import.side_effect" in _checks(res), line

    bad_guard = "try:\n    import numpy\nexcept ValueError:\n    numpy = None\n"
    res = _invoke(tool, sources={"tools/a_tool.py": bad_guard})
    assert res["success"] is False
    assert "import.unguarded_third_party" in _checks(res)
    assert res["summary"]["tools/a_tool.py"]["third_party"] == ["numpy"]


def test_relative_imports_not_flagged_as_third_party(tool):
    src = "from .common import helper\nfrom . import utils\nfrom ..subprocess import run\n"
    res = _invoke(tool, sources={"tools/a_tool.py": src})
    assert res["success"] is True, res
    assert res["summary"]["tools/a_tool.py"]["third_party"] == []


def test_re_compile_is_not_side_effect(tool):
    for src in (
        "import re\nPATTERN = re.compile(r'^https?://')\n",
        "from re import compile\nPATTERN = compile(r'^https?://')\n",
    ):
        res = _invoke(tool, sources={"tools/a_tool.py": src})
        assert res["success"] is True, (src, res)
        assert res["summary"]["tools/a_tool.py"]["side_effect_calls"] == 0


def test_lambda_defaults_and_trystar_are_audited(tool):
    import sys
    for src in (
        "f = lambda cb=open('/tmp/x', 'w'): cb\n",
        "try:\n    import numpy\nexcept* ValueError:\n    pass\n",
        "del d[open('/tmp/x', 'w')]\n",
    ):
        res = _invoke(tool, sources={"tools/a.py": src})
        assert res["success"] is False, src
        if "import numpy" in src and hasattr(__import__("ast"), "TryStar") and sys.version_info >= (3, 11):
            assert "import.unguarded_third_party" in _checks(res)


def test_nested_try_outer_import_error_guard(tool):
    src = (
        "try:\n"
        "    try:\n"
        "        import numpy\n"
        "    except ValueError:\n"
        "        pass\n"
        "except ImportError:\n"
        "    pass\n"
    )
    res = _invoke(tool, sources={"tools/a.py": src})
    assert res["success"] is True, res


def test_from_import_aliases_cannot_bypass_side_effect_detection(tool):
    for src in (
        "from io import open as o\no('/tmp/x', 'w')\n",
        "from builtins import eval as e\ne('1+1')\n",
    ):
        res = _invoke(tool, sources={"tools/a.py": src})
        assert res["success"] is False, src
        assert "import.side_effect" in _checks(res), src


def test_truncation_and_skipped_modules_are_reported(tool):
    spec = importlib.util.spec_from_file_location("import_safety_probe_for_truncation", TOOL_PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    sources = {
        f"tools/m{i}.py": "import os\nos.system('echo hi')\n"
        for i in range(mod.MAX_SOURCES + 5)
    }
    res = _invoke(tool, sources=sources)
    assert res["success"] is False
    assert len(res["errors"]) > 0
    assert res["truncated"] is True
    assert len(res["skipped_modules"]) >= 5
    assert res["dropped_count"] > 0


def test_local_import_does_not_shadow_module_alias(tool):
    src = (
        "import os\n"
        "def f():\n"
        "    import re as os\n"
        "    return os.compile('x')\n"
        "os.system('echo hi')\n"
    )
    res = _invoke(tool, sources={"tools/a.py": src})
    assert res["success"] is False
    assert "import.side_effect" in _checks(res)


def test_type_checking_import_and_shutil_which_are_not_false_positives(tool):
    src = (
        "from typing import TYPE_CHECKING\n"
        "if TYPE_CHECKING:\n"
        "    import numpy\n"
        "import shutil\n"
        "shutil.which('git')\n"
    )
    res = _invoke(tool, sources={"tools/a.py": src})
    assert res["success"] is True, res


def test_stream_yields_one_result(tool):
    async def _run():
        return [x async for x in tool.stream({"sources": {"a.py": "import os\n"}})]

    out = asyncio.run(_run())
    assert len(out) == 1
    assert out[0]["success"] is True


def test_lazy_imports_and_attribute_side_effects(tool):
    lazy = (
        "def f():\n"
        "    import numpy\n"
        "    return numpy.array([])\n"
    )
    assert _invoke(tool, sources={"tools/a.py": lazy})["success"] is True
    for line in (
        "from pathlib import Path\nPath.cwd()\n",
        "import io\nio.open('/tmp/x', 'w')\n",
        "from pathlib import Path\nPath('/tmp/x').open('w')\n",
    ):
        res = _invoke(tool, sources={"tools/a.py": line})
        assert res["success"] is False, line
        assert "import.side_effect" in _checks(res), line
