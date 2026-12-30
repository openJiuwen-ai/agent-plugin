# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.
"""Exercise the packaged extension without a running AgentServer or a real bank."""
import asyncio
import importlib.util
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import AsyncMock, Mock
from zipfile import ZipFile

import pytest

ROOT = Path(__file__).resolve().parents[3] / "extensions" / "team-ttse"


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def builder():
    return _load("build_team_ttse", ROOT / "build.py")


def test_package_is_reproducible_and_contains_only_distribution_files(builder, tmp_path):
    archive = builder.build(tmp_path)
    assert archive.name == "team-ttse-1.0.1.zip"
    assert archive.read_bytes() == builder.build(tmp_path / "again").read_bytes()
    with ZipFile(archive) as z:
        assert sorted(z.namelist()) == ["README.md", "README_EN.md", "config.json", "extension.py", "manifest.json"]
        manifest = json.loads(z.read("manifest.json"))
        assert manifest["package"] == {"id": "team-ttse", "domain": "agentserver", "version": "1.0.1"}
        assert manifest["extensions"] == [{"id": "main", "runtime": "backend", "module": "extension.py"}]
        for field in ("name", "description"):
            assert all(manifest["display"][field][lang] for lang in ("zh", "en"))


@pytest.fixture
def plugin(builder, tmp_path, monkeypatch):
    with ZipFile(builder.build(tmp_path)) as z:
        z.extractall(tmp_path / "unpacked")
    host = ModuleType("jiuwenswarm.extensions_v2")
    host.team_runtime = Mock()
    monkeypatch.setitem(sys.modules, host.__name__, host)
    module = _load("team_ttse", tmp_path / "unpacked" / "extension.py")
    return module.create_extension()


def _event():
    return SimpleNamespace(event_input=SimpleNamespace(
        round_id="r", session_id="s", team_name="t", accepted=True, snapshot_id="snap",
    ))


def _item(name, role, tool):
    return SimpleNamespace(
        team_role=role, member_name=name, subject_id=name, sequence=0,
        message={"role": "assistant", "tool_calls": [{"id": "same", "function": {"name": tool}}]},
    )


def test_registration_and_snapshot_failure_do_not_change_team_result(plugin):
    registrar = Mock()
    plugin.register(registrar)
    assert {c.args[0] for c in registrar.register_event_handler.call_args_list} == {
        "team.completed", "team.build_policy", "turn.start", "prompt.compose", "session.end", "server.end",
    }
    event = _event()
    ops = SimpleNamespace(team=SimpleNamespace(trajectory=AsyncMock(side_effect=PermissionError())))
    downstream = AsyncMock(return_value="delivered")
    assert asyncio.run(plugin.completed(event, ops, downstream)) == "delivered"
    event.event_input.accepted = False
    assert asyncio.run(plugin.completed(event, ops, downstream)) == "delivered"
    ops.team.trajectory.assert_awaited_once()
    assert not plugin.tasks


def test_pages_grouped_by_subject_and_shutdown_cancels_learning(plugin):
    async def run():
        pages = [
            SimpleNamespace(items=[_item("lead", "leader", "create_task")], next_cursor="next"),
            SimpleNamespace(items=[_item("a", "member", "bash")], next_cursor=None),
        ]
        ops = SimpleNamespace(team=SimpleNamespace(trajectory=AsyncMock(side_effect=pages)))
        plugin.learn = AsyncMock()
        downstream = AsyncMock(return_value="done")
        event = _event()
        assert await plugin.completed(event, ops, downstream) == "done"
        task, = plugin.tasks.values()
        assert await plugin.completed(event, ops, downstream) == "done"
        assert [call.kwargs["cursor"] for call in ops.team.trajectory.await_args_list] == [None, "next"]
        groups = plugin.learn.call_args.args[2]
        assert list(groups) == ["lead", "a"]
        assert [items[0].member_name for items in groups.values()] == ["lead", "a"]
        await plugin.close()
        assert task.cancelled()

    asyncio.run(run())


def test_each_actor_has_own_evidence_and_at_most_one_retry(plugin):
    module = SimpleNamespace(induce_from_external_snapshot=AsyncMock(
        side_effect=[TimeoutError(), OSError(), None, None],
    ))
    resources = SimpleNamespace(active=lambda: True)
    for name, role, tool in (("l", "leader", "create_task"), ("a", "member", "bash"), ("b", "member", "read_file")):
        asyncio.run(plugin.induce(module, resources, _event().event_input, [_item(name, role, tool)], "en"))
    attempts = [call.args[0] for call in module.induce_from_external_snapshot.await_args_list]
    assert [s["ttse_capabilities"] for s in attempts] == ["create_task", "create_task", "bash", "read_file"]
    assert len({s["ttse_receipt"] for s in attempts}) == 3
    assert "leader" in attempts[0]["ttse_role_note"]
    assert "member" in attempts[-1]["ttse_role_note"]
    asyncio.run(plugin.close())
    assert not attempts[0]["ttse_active"]()


def test_packaging_rejects_redirected_files(builder, tmp_path):
    package = tmp_path / "package"
    package.mkdir()
    outside = tmp_path / "other.json"
    outside.write_text("{}", encoding="utf-8")
    for name in ("../other.json", str(outside)):
        with pytest.raises(ValueError, match="redirected"):
            builder.build_extension(package, tmp_path, "team-ttse", (name,))
    try:
        (package / "manifest.json").symlink_to(outside)
    except OSError:
        pytest.skip("Creating symlinks is not supported in this environment")
    with pytest.raises(ValueError, match="redirected"):
        builder.build_extension(package, tmp_path, "team-ttse", ("manifest.json",))


def test_malformed_evidence_cannot_hide_valid_calls_or_mutate_snapshot(plugin):
    module = SimpleNamespace(induce_from_external_snapshot=AsyncMock())
    resources = SimpleNamespace(active=lambda: True)
    items = []
    invalid = [None, {}, {"function": None}, {"function": {"name": []}}, {"function": "bad"}]
    for message in (None, "bad", {"tool_calls": None}, {"tool_calls": 42}, {"tool_calls": invalid}):
        item = _item("member", "member", "")
        item.message = message
        items.append(item)
    data = _event().event_input
    assert asyncio.run(plugin.induce(module, resources, data, items, "cn"))
    module.induce_from_external_snapshot.assert_not_awaited()
    valid = _item("member", "member", "read_file")
    valid.message["tool_calls"].extend(invalid)
    items.append(valid)
    assert asyncio.run(plugin.induce(module, resources, data, items, "cn"))
    snapshot = module.induce_from_external_snapshot.await_args.args[0]
    assert snapshot["ttse_capabilities"] == "read_file"
    assert [m["tool_calls"] for m in snapshot["messages"]] == [[], [], [], [valid.message["tool_calls"][0]]]
    assert len(valid.message["tool_calls"]) == 1 + len(invalid)


def test_duplicate_completion_during_read_after_failure_and_after_success(plugin):
    async def run():
        page = SimpleNamespace(items=[_item("lead", "leader", "create_task")], next_cursor=None)
        started = asyncio.Event()
        resume = asyncio.Event()

        async def trajectory(snapshot_id, cursor, limit):
            started.set()
            await resume.wait()
            return page

        ops = SimpleNamespace(team=SimpleNamespace(trajectory=AsyncMock(side_effect=trajectory)))
        host = sys.modules["jiuwenswarm.extensions_v2"].team_runtime
        resources = host.completion_resources.return_value
        resources.root = "tenant-A"
        plugin.learn = AsyncMock(side_effect=[False, True, True])
        downstream = AsyncMock(return_value="done")
        event = _event()
        first = asyncio.create_task(plugin.completed(event, ops, downstream))
        await asyncio.wait_for(started.wait(), 1)
        await plugin.completed(event, ops, downstream)
        resume.set()
        await first
        await asyncio.sleep(0)
        assert not plugin.tasks and not plugin.processed
        for tenant in ("tenant-A", "tenant-A", "tenant-B"):
            resources.root = tenant
            await plugin.completed(event, ops, downstream)
            await asyncio.gather(*plugin.tasks.values())
        assert len(plugin.processed) == 2
        assert plugin.learn.await_count == ops.team.trajectory.await_count == 3
        await plugin.close()

    asyncio.run(run())


def test_role_writers_have_separate_clients_and_serialize_members(plugin, monkeypatch):
    async def run():
        entered = asyncio.Event()
        writers = []
        clients = []
        active = set()

        class Writer:
            def __init__(self, llm, model, ttse_config, language):
                clients.append(llm)
                writers.append(self)
                self.tools = []
                self.aclose = AsyncMock()
                self.run_dream = AsyncMock()

            async def induce_from_external_snapshot(self, snapshot):
                assert self not in active
                active.add(self)
                self.tools.append(snapshot["ttse_capabilities"])
                if len(active) == 2:
                    entered.set()
                await asyncio.wait_for(entered.wait(), 1)
                active.remove(self)

        dream = Mock(return_value=(1, True))
        monkeypatch.setitem(sys.modules, "openjiuwen.harness.rails.evolution.manager.modules.ttse",
                            SimpleNamespace(TTSEEvolutionModule=Writer))
        monkeypatch.setitem(sys.modules, "openjiuwen.agent_evolving.ttse.dream",
                            SimpleNamespace(bump_dream_session_count=dream))
        resources = Mock()
        resources.bank_config.side_effect = Mock
        resources.model.side_effect = lambda: (object(), "local")
        groups = {
            "lead": [_item("lead", "leader", "create_task")],
            "a": [_item("a", "member", "read_file")],
            "b": [_item("b", "member", "bash")],
        }
        assert await plugin.learn(resources, _event().event_input, groups)
        assert len(set(clients)) == 2
        assert [m.tools for m in writers] == [["create_task"], ["read_file", "bash"]]
        assert dream.call_count == sum(m.run_dream.await_count for m in writers) == 1
        for writer in writers:
            writer.aclose.assert_awaited_once_with(timeout=3)

    asyncio.run(run())


def test_failed_leader_setup_still_processes_members_and_allows_replay(plugin, monkeypatch):
    resources = Mock()
    resources.model.side_effect = [RuntimeError("unavailable"), (object(), "local")]
    writer = Mock(induce_from_external_snapshot=AsyncMock(), aclose=AsyncMock())
    monkeypatch.setitem(sys.modules, "openjiuwen.harness.rails.evolution.manager.modules.ttse",
                        SimpleNamespace(TTSEEvolutionModule=Mock(return_value=writer)))
    monkeypatch.setitem(sys.modules, "openjiuwen.agent_evolving.ttse.dream",
                        SimpleNamespace(bump_dream_session_count=Mock()))
    plugin.dream = False
    groups = {
        "lead": [_item("lead", "leader", "create_task")],
        "a": [_item("a", "member", "read_file")],
    }
    assert not asyncio.run(plugin.learn(resources, _event().event_input, groups))
    snapshot = writer.induce_from_external_snapshot.await_args.args[0]
    assert snapshot["ttse_capabilities"] == "read_file"
    writer.aclose.assert_awaited_once_with(timeout=3)


@dataclass(frozen=True)
class _Prompt:
    sections: tuple = ("existing",)


@pytest.fixture
def runtime(monkeypatch):
    store = Mock()
    store.catalog_counts.return_value = {"files": 3}
    lookup = AsyncMock(return_value="TIP: verify the input delimiter")

    def make_tool(bank):
        params = {"properties": {"category": {}, "query": {}}}
        return SimpleNamespace(card=SimpleNamespace(id="default", name="ttse_consult", input_params=params))

    modules = {
        "agent_evolving.ttse.catalog": {"render_catalog_markdown": lambda counts: f"文件 ({counts['files']})"},
        "agent_evolving.ttse.consult": {"create_ttse_consult_tool": make_tool, "render_consult_result_async": lookup},
        "agent_evolving.ttse.stores": {"shared_store": lambda config: store},
        "core.events.builtins.event_types.tool_register": {"ToolRegisterSpec": SimpleNamespace},
        "core.events.builtins.event_types.prompt_compose": {"PromptSectionSpec": lambda *fields: fields},
        "core.foundation.tool": {"LocalFunction": SimpleNamespace},
        "harness.prompts.prompt_attachment_manager": {"PromptAttachmentKind": SimpleNamespace(TEXT="text")},
    }
    for path, attributes in modules.items():
        monkeypatch.setitem(sys.modules, f"openjiuwen.{path}", SimpleNamespace(**attributes))
    host = sys.modules["jiuwenswarm.extensions_v2"].team_runtime
    host.current_actor.side_effect = lambda ops, cleanup: (SimpleNamespace(
        ability_manager=ops.abilities, prompt_attachment_manager=ops.attachments,
    ), ops.resources)
    return store, lookup


def _actor(name, role, language):
    context = SimpleNamespace(member_name=name, team_id="t", session_id="s", mode="work", role=role, language=language)
    abilities = Mock()
    abilities.get.return_value = None
    attachments = Mock(add_section=AsyncMock(), remove_by_filter=AsyncMock())

    async def register(spec):
        assert spec.source.card.id.startswith("team-ttse-")
        spec.source.card.id = "ttse_consult_" + name
        abilities.get.return_value = spec.source.card

    return SimpleNamespace(
        resources=Mock(context=context, root="tenant"), session_context=context, abilities=abilities, attachments=attachments,
        team=SimpleNamespace(policy_context=AsyncMock(return_value=context)),
        tool=SimpleNamespace(register=AsyncMock(side_effect=register)),
    )


def test_policy_mount_prompt_and_read_only_consult_survive_new_wrappers(plugin, runtime):
    async def run():
        store, lookup = runtime
        downstream = AsyncMock(return_value="done")
        actors = [_actor("lead", "leader", "cn"), _actor("analyst", "member", "en")]
        for ops, guide, catalog in zip(actors, ("作为队长", "As a member"), ("文件 (3)", "`files` (3)")):
            ctx = ops.session_context
            event = SimpleNamespace(event_input=ctx)
            assert await plugin.policy(event, ops, downstream) == "done"
            assert guide in plugin.policies[ctx.role, ctx.language]
            assert await plugin.start(event, ops, downstream) == "done"
            assert await plugin.start(event, ops, downstream) == "done"
            ops.tool.register.assert_awaited_once()
            tool = ops.tool.register.await_args.args[0].source
            assert tool.card.id == "ttse_consult_" + ctx.member_name
            attachment = ops.attachments.add_section.await_args.kwargs
            assert attachment["session_id"] == "s" and attachment["source"] == "team-ttse"
            assert catalog in attachment["content"]
            output = await plugin.prompt(event, ops, AsyncMock(return_value=_Prompt()))
            assert output.sections[0] == "existing"
            assert guide in output.sections[1][1] and "ttse_consult" in output.sections[1][1]
            assert await tool.func(category="all", query="CSV") == lookup.return_value
            lookup.assert_awaited_with(store, category="all", query="CSV")
        assert len(plugin.tools) == 2
        actors[0].abilities.get.return_value = object()
        assert await plugin.prompt(None, actors[0], AsyncMock(return_value=_Prompt())) == _Prompt()
        actors[1].resources.active.return_value = False
        with pytest.raises(PermissionError):
            await tool.func()
        await plugin.close()
        assert not plugin.tools
        actors[0].abilities.remove_ability.assert_not_called()
        actors[1].abilities.remove_ability.assert_called_once_with("ttse_consult")
        for ops in actors:
            ops.attachments.remove_by_filter.assert_awaited_once_with(session_id="s", source="team-ttse")

    asyncio.run(run())


def test_failed_registration_never_advertises_a_tool(plugin, runtime):
    async def run():
        ops = _actor("analyst", "member", "cn")
        ops.tool.register.side_effect = None
        assert await plugin.start(None, ops, AsyncMock(return_value="done")) == "done"
        assert not plugin.tools
        ops.attachments.add_section.assert_not_awaited()
        assert await plugin.prompt(None, ops, AsyncMock(return_value=_Prompt())) == _Prompt()

    asyncio.run(run())


def test_rebinding_retires_the_previous_tool_and_session_end_revokes_the_new_one(plugin, runtime):
    async def run():
        first = _actor("a", "member", "cn")
        second = _actor("a", "member", "cn")
        for ops in (first, second):
            await plugin.start(None, ops, AsyncMock())
        assert len(plugin.tools) == 1
        first.abilities.remove_ability.assert_called_once_with("ttse_consult")
        with pytest.raises(PermissionError):
            await first.tool.register.await_args.args[0].source.func()
        await plugin.end(None, second, AsyncMock())
        assert not plugin.tools
        second.abilities.remove_ability.assert_called_once_with("ttse_consult")
        with pytest.raises(PermissionError):
            await second.tool.register.await_args.args[0].source.func()

    asyncio.run(run())
