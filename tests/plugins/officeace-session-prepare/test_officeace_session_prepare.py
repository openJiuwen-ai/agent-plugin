"""Offline checks for the officeace.session-prepare AgentServer extension."""
from __future__ import annotations

import ast
import asyncio
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[3] / "extensions" / "officeace-session-prepare"


def load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


builder = load_module("build_officeace_session_prepare", ROOT / "build.py")
ext_mod = load_module("officeace_session_prepare_extension", ROOT / "package" / "extension.py")


class _FakeRegistrar:
    def __init__(self) -> None:
        self.handlers: list[tuple[str, object, dict, str]] = []

    def register_event_handler(self, event: str, handler, pattern: dict, level: str = "user") -> None:
        self.handlers.append((event, handler, pattern, level))


def _make_prepare_event(args: object) -> SimpleNamespace:
    return SimpleNamespace(event_input=SimpleNamespace(args=args))


def test_deterministic_zip(tmp_path: Path) -> None:
    first = builder.build(tmp_path / "first")
    second = builder.build(tmp_path / "second")
    assert first.name == "officeace.session-prepare-1.0.0.zip"
    assert first.read_bytes() == second.read_bytes()
    with ZipFile(first) as archive:
        assert archive.testzip() is None
        manifest = json.loads(archive.read("manifest.json"))
        assert manifest["package_type"] == "extension"
        assert manifest["package"]["id"] == "officeace.session-prepare"
        assert manifest["package"]["version"] == "1.0.0"
        assert manifest["package"]["domain"] == "agentserver"
        assert manifest["requires"]["host"] == ">=0.2.0"
        assert manifest["enable"] is True
        expected = {"manifest.json", "extension.py"}
        assert set(archive.namelist()) == expected
        for name in expected:
            assert archive.read(name) == (ROOT / "package" / name).read_bytes()
    assert (ROOT / "README.md").read_text(encoding="utf-8").strip()
    assert (ROOT / "README_EN.md").read_text(encoding="utf-8").strip()


def test_extension_has_zero_host_imports() -> None:
    source = (ROOT / "package" / "extension.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert not alias.name.startswith(("jiuwenswarm", "openjiuwen", "agent_gateway"))
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            assert not mod.startswith(("jiuwenswarm", "openjiuwen", "agent_gateway"))


def test_register_subscribes_only_request_method() -> None:
    ext = ext_mod.create_extension()
    registrar = _FakeRegistrar()
    ext.register(registrar)
    assert [(ev, pat, lvl) for ev, _fn, pat, lvl in registrar.handlers] == [
        ("request.method", {"method": "session.prepare"}, "user"),
    ]
    assert not hasattr(ext, "on_evict_check")
    assert not hasattr(ext, "on_idle")


def test_only_the_relay_channel_is_granted() -> None:
    async def run() -> None:
        ext = ext_mod.create_extension()
        passed_on: list[object] = []

        async def next_handler(event):
            channel_id = event.event_input.args.get("channel_id")
            passed_on.append(channel_id)
            return {"value": {"decided_by": "next policy"}}

        for channel_id in ("web", "", None):
            result = await ext.on_prepare(_make_prepare_event({"channel_id": channel_id}), None, next_handler)
            assert result == {"value": {"decided_by": "next policy"}}
        assert passed_on == ["web", "", None]

        for channel_id in ("officeclaw", " OfficeClaw "):
            args = {"channel_id": channel_id, "session_id": "s1", "mode": "agent.plan"}
            result = await ext.on_prepare(_make_prepare_event(args), None, next_handler)
            assert result == {"value": {"allow_prepare": True}}
        assert len(passed_on) == 3

    asyncio.run(run())
