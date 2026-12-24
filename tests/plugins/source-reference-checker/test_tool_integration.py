"""Cold-start subprocess SDK integration tests for VerifySourceReferencesTool."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

openjiuwen_available = importlib.util.find_spec("openjiuwen") is not None

pytestmark = pytest.mark.skipif(
    not openjiuwen_available,
    reason="openjiuwen SDK not installed in current Python environment",
)

PLUGIN_DIR = Path(__file__).resolve().parents[3] / "plugins" / "source-reference-checker"


def test_tool_cold_start_relative_import_and_decoy_isolation():
    """Run in a fresh Python process with zero preloaded reference_engine module.

    Also injects a decoy top-level ``reference_engine`` module into ``sys.modules``
    to prove relative import inside the package cannot collide with another plugin.
    """
    script = rf"""
import asyncio
import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType

pkg_dir = Path({str(PLUGIN_DIR)!r}).resolve()
tools_dir = pkg_dir / "tools"

# 1. Prove cold start: no preloaded reference_engine, no tools dir on sys.path.
assert "reference_engine" not in sys.modules
assert str(tools_dir) not in sys.path

# 2. Inject a decoy top-level module with the same bare name.
decoy = ModuleType("reference_engine")
def _boom(*args, **kwargs):
    raise AssertionError("decoy top-level reference_engine was called!")
decoy.verify_source_references = _boom
sys.modules["reference_engine"] = decoy

# 3. Load tool mirroring scripts/hot_load_worker.py (including cleanup).
pkg_name = "openjiuwen.extensions.harness.source-reference-checker"
harness = ModuleType("openjiuwen.extensions.harness")
harness.__path__ = [str(pkg_dir.parent)]
sys.modules["openjiuwen.extensions.harness"] = harness

pkg_mod = ModuleType(pkg_name)
pkg_mod.__path__ = [str(pkg_dir)]
sys.modules[pkg_name] = pkg_mod

file_path = tools_dir / "verify_source_references_tool.py"
module_name = f"{{pkg_name}}.tools.verify_source_references_tool"
spec = importlib.util.spec_from_file_location(module_name, file_path)
module = importlib.util.module_from_spec(spec)
sys.modules[module_name] = module

added = []
for entry in (str(file_path.parent), str(pkg_dir)):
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
        if name == module_name or name.startswith(f"{{pkg_name}}."):
            continue
        loaded = sys.modules.get(name)
        loaded_file = getattr(loaded, "__file__", None)
        if loaded_file and Path(loaded_file).resolve().is_relative_to(pkg_dir):
            sys.modules.pop(name, None)

assert str(tools_dir) not in sys.path
assert str(pkg_dir) not in sys.path

from openjiuwen.core.foundation.tool import Tool
tool = module.VerifySourceReferencesTool()
assert isinstance(tool, Tool)
assert tool.card.id == "verify_source_references"
assert tool.card.input_params["type"] == "object"

payload = {{
    "sources": [{{"id": "a.py", "text": "def f():\n    return 42\n", "format": "code"}}],
    "references": [{{
        "ref_id": "T1",
        "source_id": "a.py",
        "quote": "return 42",
        "location": {{"start_line": 2, "end_line": 2}},
    }}],
}}

async def _run():
    res = await tool.invoke(payload)
    chunks = [c async for c in tool.stream(payload)]
    return res, chunks

res, chunks = asyncio.run(_run())
print(json.dumps({{"res": res, "chunk_count": len(chunks), "same": chunks[0] == res}}))
"""
    proc = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert proc.returncode == 0, f"STDERR:\n{proc.stderr}\nSTDOUT:\n{proc.stdout}"
    data = json.loads(proc.stdout.strip().splitlines()[-1])
    assert data["res"]["success"] is True
    assert data["res"]["results"][0]["status"] == "exact"
    assert data["res"]["semantic_support"] == "not_evaluated"
    assert data["res"]["source_authenticity"] == "not_verified"
    assert data["chunk_count"] == 1
    assert data["same"] is True
