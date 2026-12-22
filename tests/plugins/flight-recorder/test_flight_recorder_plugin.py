"""Behavior tests for flight-recorder plugin (manifest, graceful degradation, kill switches)."""
from __future__ import annotations

import asyncio
import builtins
import importlib.util
import json
import sqlite3
import sys
import types
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
PLUGIN_DIR = REPO_ROOT / "plugins" / "flight-recorder"


def _load_module(name: str, rel_path: str):
    path = PLUGIN_DIR / rel_path
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_manifest_and_skills_match() -> None:
    manifest = json.loads((PLUGIN_DIR / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["id"] == "flight-recorder"
    assert manifest["package_type"] == "plugin"
    assert manifest["default_init_input"] == manifest["quick_inputs"][0]
    assert len(manifest["tags"]) == 3
    assert len(manifest["quick_inputs"]) == 3
    for sk in manifest["skills"]:
        sk_md = PLUGIN_DIR / sk["dir"].removeprefix("./") / "SKILL.md"
        assert sk_md.is_file()
        text = sk_md.read_text(encoding="utf-8")
        assert f"name: {sk_md.parent.name}" in text


def test_tools_degrade_gracefully_without_agentbisect(monkeypatch: pytest.MonkeyPatch) -> None:
    oj = pytest.importorskip("openjiuwen")
    assert oj is not None

    real_import = builtins.__import__

    def fake_import(name: str, globals: Any = None, locals: Any = None, fromlist: Any = (), level: int = 0):
        if name == "agentbisect" or name.startswith("agentbisect."):
            raise ImportError("simulated missing agentbisect")
        return real_import(name, globals, locals, fromlist, level)

    for k in [k for k in list(sys.modules) if k == "agentbisect" or k.startswith("agentbisect.")]:
        monkeypatch.delitem(sys.modules, k, raising=False)
    monkeypatch.setattr(builtins, "__import__", fake_import)

    diff_mod = _load_module("fr_test_diff", "tools/diff_runs_tool.py")
    check_mod = _load_module("fr_test_check", "tools/check_delivery_tool.py")
    sql_mod = _load_module("fr_test_sql", "tools/sqlite_readback_tool.py")

    r1 = asyncio.run(diff_mod.RecorderDiffRunsTool().invoke({"left_run_id": "a" * 32, "right_run_id": "b" * 32}))
    r2 = asyncio.run(check_mod.RecorderCheckDeliveryTool().invoke({"file_path": "demo.pptx"}))
    r3 = asyncio.run(sql_mod.RecorderSqliteReadbackTool().invoke({"db_path": "demo.db"}))

    for res in (r1, r2, r3):
        assert res["success"] is False
        assert "agentbisect" in res["error"]


def test_tools_reject_missing_required_inputs() -> None:
    pytest.importorskip("openjiuwen")
    diff_mod = _load_module("fr_test_diff_req", "tools/diff_runs_tool.py")
    check_mod = _load_module("fr_test_check_req", "tools/check_delivery_tool.py")
    sql_mod = _load_module("fr_test_sql_req", "tools/sqlite_readback_tool.py")

    assert asyncio.run(diff_mod.RecorderDiffRunsTool().invoke({}))["success"] is False
    assert asyncio.run(check_mod.RecorderCheckDeliveryTool().invoke({}))["success"] is False
    assert asyncio.run(sql_mod.RecorderSqliteReadbackTool().invoke({}))["success"] is False


def test_rails_kill_switches_and_missing_dep_degradation(monkeypatch: pytest.MonkeyPatch) -> None:
    pytest.importorskip("openjiuwen")
    fr_mod = _load_module("fr_test_rail", "rails/flight_recorder_rail.py")
    eg_mod = _load_module("fr_test_gate", "rails/evolution_gate_rail.py")

    monkeypatch.setenv("FLIGHT_RECORDER", "0")
    monkeypatch.setenv("EVOLUTION_GATE", "0")
    assert fr_mod.FlightRecorderRail()._ensure_inner() is None
    skipped = eg_mod.FlightEvolutionGateRail().verify_pending(object())
    assert skipped["allow_write"] is True and skipped["skipped"] is True

    monkeypatch.setenv("FLIGHT_RECORDER", "1")
    monkeypatch.setenv("EVOLUTION_GATE", "1")
    real_import = builtins.__import__

    def fake_import(name: str, globals: Any = None, locals: Any = None, fromlist: Any = (), level: int = 0):
        if name == "agentbisect" or name.startswith("agentbisect."):
            raise ImportError("simulated missing agentbisect")
        return real_import(name, globals, locals, fromlist, level)

    for k in [k for k in list(sys.modules) if k == "agentbisect" or k.startswith("agentbisect.")]:
        monkeypatch.delitem(sys.modules, k, raising=False)
    monkeypatch.setattr(builtins, "__import__", fake_import)

    assert fr_mod.FlightRecorderRail()._ensure_inner() is None
    verdict = eg_mod.FlightEvolutionGateRail().verify_pending(object())
    assert verdict["allow_write"] is False
    assert verdict["reason"] == "missing_dependency:agentbisect"


def test_flight_recorder_rail_enabled_hooks_and_uninit(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    pytest.importorskip("openjiuwen")
    monkeypatch.setenv("FLIGHT_RECORDER", "1")
    fr_mod = _load_module("fr_test_rail_enabled", "rails/flight_recorder_rail.py")

    created: list[Any] = []

    class FakeRunStore:
        def __init__(self, path: Path) -> None:
            self.path = path

    class FakeAgentBisectRail:
        def __init__(self, store: Any, **kwargs: Any) -> None:
            self.store = store
            self.kwargs = kwargs
            self.calls: list[tuple[str, Any]] = []
            self.last_run_id = "r1"
            self.last_run_meta = {"id": "r1"}
            created.append(self)

        def init(self, agent: Any) -> None:
            self.calls.append(("init", agent))

        def uninit(self, agent: Any) -> None:
            self.calls.append(("uninit", agent))

        async def before_invoke(self, ctx: Any) -> None:
            self.calls.append(("before_invoke", ctx))

        async def after_invoke(self, ctx: Any) -> None:
            self.calls.append(("after_invoke", ctx))

        async def before_model_call(self, ctx: Any) -> None:
            self.calls.append(("before_model_call", ctx))

        async def after_model_call(self, ctx: Any) -> None:
            self.calls.append(("after_model_call", ctx))

        async def on_model_exception(self, ctx: Any) -> None:
            self.calls.append(("on_model_exception", ctx))

        async def before_tool_call(self, ctx: Any) -> None:
            self.calls.append(("before_tool_call", ctx))

        async def after_tool_call(self, ctx: Any) -> None:
            self.calls.append(("after_tool_call", ctx))

        async def on_tool_exception(self, ctx: Any) -> None:
            self.calls.append(("on_tool_exception", ctx))

    pkg = types.ModuleType("agentbisect")
    rail_mod = types.ModuleType("agentbisect.rail")
    rail_mod.AgentBisectRail = FakeAgentBisectRail  # type: ignore[attr-defined]
    runs_mod = types.ModuleType("agentbisect.runs")
    runs_mod.RunStore = FakeRunStore  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "agentbisect", pkg)
    monkeypatch.setitem(sys.modules, "agentbisect.rail", rail_mod)
    monkeypatch.setitem(sys.modules, "agentbisect.runs", runs_mod)

    rail = fr_mod.FlightRecorderRail(store_dir=tmp_path / "store", workspace=tmp_path)
    agent_a = object()
    ctx = {"step": 1}

    async def _exercise() -> None:
        rail.init(agent_a)
        await rail.before_invoke(ctx)
        await rail.before_model_call(ctx)
        await rail.after_model_call(ctx)
        await rail.on_model_exception(ctx)
        await rail.before_tool_call(ctx)
        await rail.after_tool_call(ctx)
        await rail.on_tool_exception(ctx)
        await rail.after_invoke(ctx)
        rail.uninit(agent_a)

    asyncio.run(_exercise())

    assert len(created) == 1
    first = created[0]
    assert [name for name, _ in first.calls] == [
        "init",
        "before_invoke",
        "before_model_call",
        "after_model_call",
        "on_model_exception",
        "before_tool_call",
        "after_tool_call",
        "on_tool_exception",
        "after_invoke",
        "uninit",
    ]
    assert rail._inner is None
    assert rail._agent is None

    agent_b = object()
    rail.init(agent_b)
    assert len(created) == 2
    assert created[1] is not first
    assert created[1].calls == [("init", agent_b)]


def test_evolution_gate_rail_requires_script_and_cases_pair(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    pytest.importorskip("openjiuwen")
    monkeypatch.setenv("EVOLUTION_GATE", "1")
    eg_mod = _load_module("fr_test_gate_pair", "rails/evolution_gate_rail.py")

    pkg = types.ModuleType("agentbisect")
    evo_mod = types.ModuleType("agentbisect.evolution_gate")
    evo_mod.EvolutionVerificationGate = lambda *args, **kwargs: object()  # type: ignore[attr-defined]
    rail_mod = types.ModuleType("agentbisect.rail")
    rail_mod.EvolutionGateRail = lambda *args, **kwargs: object()  # type: ignore[attr-defined]
    runs_mod = types.ModuleType("agentbisect.runs")
    runs_mod.RunStore = lambda *args, **kwargs: object()  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "agentbisect", pkg)
    monkeypatch.setitem(sys.modules, "agentbisect.evolution_gate", evo_mod)
    monkeypatch.setitem(sys.modules, "agentbisect.rail", rail_mod)
    monkeypatch.setitem(sys.modules, "agentbisect.runs", runs_mod)

    only_script = eg_mod.FlightEvolutionGateRail(workspace=tmp_path, script_rel="agent.py", store_dir=tmp_path / "s1")
    with pytest.raises(ValueError, match="script_rel and cases"):
        only_script._ensure_inner()
    with pytest.raises(ValueError, match="script_rel and cases"):
        only_script.verify_pending(object())

    only_cases = eg_mod.FlightEvolutionGateRail(
        workspace=tmp_path,
        cases=[{"name": "c1"}],
        store_dir=tmp_path / "s2",
    )
    with pytest.raises(ValueError, match="script_rel and cases"):
        only_cases._ensure_inner()
    with pytest.raises(ValueError, match="script_rel and cases"):
        only_cases.verify_pending(object())


def test_check_delivery_tool_validates_patterns_and_catches_errors(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    pytest.importorskip("openjiuwen")
    check_mod = _load_module("fr_test_check_bounds", "tools/check_delivery_tool.py")
    tool = check_mod.RecorderCheckDeliveryTool()

    bad_patterns: list[Any] = ["secret", ["x"] * 17, [123], [""]]
    for pat in bad_patterns:
        res = asyncio.run(tool.invoke({"file_path": "demo.pptx", "forbidden_patterns": pat}))
        assert res["success"] is False

    # Real end-to-end check against a corrupt zip file when agentbisect is installed.
    try:
        import agentbisect.artifacts  # noqa: F401
    except ImportError:
        pass
    else:
        bad_zip = tmp_path / "corrupt.pptx"
        bad_zip.write_text("not a zip archive", encoding="utf-8")
        res_real = asyncio.run(tool.invoke({"file_path": str(bad_zip)}))
        assert res_real["success"] is False

    pkg = types.ModuleType("agentbisect")
    for exc in (zipfile.BadZipFile("bad zip"), KeyError("missing part"), ET.ParseError("bad xml")):
        art_mod = types.ModuleType("agentbisect.artifacts")

        def _boom(*args: Any, _exc: BaseException = exc, **kwargs: Any) -> dict[str, Any]:
            raise _exc

        art_mod.inspect_container = _boom  # type: ignore[attr-defined]
        art_mod.compare_containers = _boom  # type: ignore[attr-defined]
        monkeypatch.setitem(sys.modules, "agentbisect", pkg)
        monkeypatch.setitem(sys.modules, "agentbisect.artifacts", art_mod)
        res = asyncio.run(tool.invoke({"file_path": "demo.pptx"}))
        assert res["success"] is False
        assert res["error"]


def test_sqlite_readback_tool_catches_sqlite_error(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    pytest.importorskip("openjiuwen")
    sql_mod = _load_module("fr_test_sql_bounds", "tools/sqlite_readback_tool.py")
    tool = sql_mod.RecorderSqliteReadbackTool()

    # Real end-to-end check against a corrupt DB file when agentbisect is installed.
    try:
        import agentbisect.runs  # noqa: F401
    except ImportError:
        pass
    else:
        bad_db = tmp_path / "corrupt.db"
        bad_db.write_bytes(b"not a sqlite database")
        res_real = asyncio.run(tool.invoke({"db_path": str(bad_db)}))
        assert res_real["success"] is False

    pkg = types.ModuleType("agentbisect")
    runs_mod = types.ModuleType("agentbisect.runs")

    def _boom(_db_path: str) -> dict[str, Any]:
        raise sqlite3.DatabaseError("file is not a database")

    runs_mod.snapshot_sqlite = _boom  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "agentbisect", pkg)
    monkeypatch.setitem(sys.modules, "agentbisect.runs", runs_mod)
    res = asyncio.run(tool.invoke({"db_path": "demo.db"}))
    assert res["success"] is False
    assert "not a database" in res["error"]
