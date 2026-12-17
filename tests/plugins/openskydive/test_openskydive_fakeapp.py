# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""openskydive 集成测试（可选）：真实的 openSkydive MCP 服务 + openSkydive 自带的应用替身 FakeApp。

需设置环境变量 OPENSKYDIVE_BRIDGE_DIR，指向 openSkydive 源码中已安装依赖的 ``bridge`` 目录
（含 ``.venv`` 与 ``tests/fake_app.py``）；未设置时跳过。连接文件写在临时目录，不读取真实应用的
mcp.json，不调用任何模型。
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import os
import socket
import sys
from pathlib import Path

import pytest

pytest.importorskip("openjiuwen")

BRIDGE_DIR = os.environ.get("OPENSKYDIVE_BRIDGE_DIR", "")
if not BRIDGE_DIR:
    pytest.skip("未设置 OPENSKYDIVE_BRIDGE_DIR，跳过 openSkydive 集成测试", allow_module_level=True)

_spec = importlib.util.spec_from_file_location(
    "openskydive_support", Path(__file__).with_name("_support.py")
)
_support = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_support)

BRIDGE = Path(BRIDGE_DIR)
VENV_PYTHON = "Scripts/python.exe" if sys.platform == "win32" else "bin/python"
BRIDGE_PYTHON = BRIDGE / ".venv" / VENV_PYTHON
PIXEL = (
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk"
    "+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
)
PLANTED = "planted" + "-title-5d1e"
RAW = "OPENSKYDIVE_ALLOW_RAW_CODE"
BEGIN = {"action": "begin", "goal": "Save the note"}
RAW_ACT = {"action": "act", "title": "Click Save", "code": "x()"}
WRAPPER = """import sys
sys.argv = [a for a in sys.argv if a != "--mcp"]
from openskydive_bridge.mcp_server import main
main()
"""


def _load_fake_app():
    keep = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    try:
        return _support.load_module(BRIDGE / "tests" / "fake_app.py", "openskydive_fake_app")
    finally:
        sys.dont_write_bytecode = keep


fake_app = _load_fake_app()


@pytest.fixture()
def setup(tmp_path, monkeypatch):
    """tool 模块 + 把连接文件指向某个端口与令牌的函数；服务经 ``--mcp`` 入口启动。"""
    module = _support.load_module(_support.TOOL_PATH, "openskydive_tool_fakeapp")
    wrapper = tmp_path / "openskydive_mcp.py"
    wrapper.write_text(WRAPPER, encoding="utf-8")
    command = (str(BRIDGE_PYTHON), ["-B", str(wrapper), "--mcp"])
    monkeypatch.setattr(module, "_server_command", lambda: command)
    monkeypatch.delenv(RAW, raising=False)

    def point(port: int, token: str = fake_app.TOKEN) -> None:
        path = tmp_path / "mcp.json"
        path.write_text(json.dumps({"port": port, "token": token}), encoding="utf-8")
        monkeypatch.setenv("OPENSKYDIVE_MCP_FILE", str(path))

    return module, point


async def _answer_next(app, index: int, **reply) -> None:
    assert await _support.wait_async(lambda: len(app.steps()) > index, 20)
    await app.answer_step(app.steps()[index][0], **reply)


def _types(app) -> list[str]:
    return [m.get("type") for m in app.received]


def test_drive_cycle_with_structured_actions(setup):
    module, point = setup
    before = _support.children(os.getpid())
    tool = module.OpenSkydiveTool()

    async def main():
        async with fake_app.FakeApp() as app:
            point(app.port)
            out = {"begin": await tool.invoke(BEGIN)}
            pending = asyncio.create_task(tool.invoke({"action": "observe", "app": "Notepad"}))
            image = {"type": "image", "data": PIXEL, "mimeType": "image/png"}
            await _answer_next(app, 0, content=[{"type": "text", "text": "tree"}, image])
            out["observe"] = await pending
            click = {"action": "click", "app": "Notepad", "element": 3, "title": "Click Save"}
            pending = asyncio.create_task(tool.invoke(click))
            await _answer_next(
                app, 1, content=[{"type": "text", "text": "Traceback"}], is_error=True
            )
            out["click_error"] = await pending
            typing = {
                "action": "type_text",
                "app": "Notepad",
                "element": 5,
                "text": "Hello",
                "title": "Type",
            }
            pending = asyncio.create_task(tool.invoke(typing))
            await _answer_next(app, 2, content=[{"type": "text", "text": "typed"}])
            out["type_ok"] = await pending
            pending = asyncio.create_task(tool.invoke({"action": "finish", "summary": "Saved"}))
            assert await _support.wait_async(lambda: "finish" in _types(app), 20)
            await app.done("Saved", steps=3)
            out["finish"] = await pending
            return out, _types(app), [code for _, _, code in app.steps()]

    out, sent, codes = asyncio.run(main())
    assert out["begin"]["success"] is True and out["begin"]["result"]["task"] == "app-1"
    assert out["observe"]["success"] is True and out["observe"]["text"] == "tree"
    assert out["observe"]["images_not_returned"][0]["mime_type"] == "image/png"
    assert PIXEL not in json.dumps(out["observe"])
    assert (
        out["click_error"]["success"] is False and out["click_error"]["result"]["is_error"] is True
    )
    assert "uncertain" not in out["click_error"]
    assert out["type_ok"]["success"] is True
    assert out["finish"]["success"] is True and out["finish"]["result"]["outcome"] == "done"
    assert sent == ["begin", "step", "step", "step", "finish"]
    assert codes == [
        "computer.app('Notepad').read()",
        "computer.app('Notepad').element(3).click()",
        "computer.app('Notepad').element(5).type_text('Hello')",
    ]
    assert _support.wait_until(lambda: not (_support.children(os.getpid()) - before))


def test_busy_app_is_reported_without_stop(setup):
    module, point = setup

    async def main():
        async with fake_app.FakeApp() as app:
            await app.begin()
            point(app.port)
            result = await module.OpenSkydiveTool().invoke({"action": "begin", "goal": "g"})
            return result, _types(app)

    result, sent = asyncio.run(main())
    assert result["success"] is False and "busy" in result["error"] and "stop" in result["hint"]
    assert "uncertain" not in result and "stop" not in sent


def test_begin_without_answer_is_uncertain(setup):
    module, point = setup

    async def main():
        async with fake_app.FakeApp(answers=False) as app:
            point(app.port)
            result = await module.OpenSkydiveTool().invoke({"action": "begin", "goal": "g"})
            return result, _types(app)

    result, sent = asyncio.run(main())
    assert result["success"] is False and result["uncertain"] is True
    assert sent == ["begin"]


def test_link_drop_after_begin_is_uncertain_and_blocks_retry(setup):
    module, point = setup
    tool = module.OpenSkydiveTool()

    async def main():
        async with fake_app.FakeApp(answers=False) as app:
            point(app.port)
            pending = asyncio.create_task(tool.invoke(BEGIN))
            assert await _support.wait_async(lambda: "begin" in _types(app), 20)
            await app.drop_clients()
            first = await pending
            retry = await tool.invoke(BEGIN)
            return first, retry, _types(app)

    first, retry, sent = asyncio.run(main())
    assert first["success"] is False and first["uncertain"] is True
    assert retry["success"] is False and retry["previous_call"]["action"] == "begin"
    assert sent.count("begin") == 1 and "stop" not in sent


def test_link_drop_during_step_is_uncertain(setup, monkeypatch):
    module, point = setup
    monkeypatch.setenv(RAW, "1")
    tool = module.OpenSkydiveTool()

    async def main():
        async with fake_app.FakeApp() as app:
            point(app.port)
            await tool.invoke(BEGIN)
            pending = asyncio.create_task(tool.invoke(RAW_ACT))
            assert await _support.wait_async(lambda: len(app.steps()) == 1, 20)
            await app.drop_clients()
            return await pending, _types(app)

    result, sent = asyncio.run(main())
    assert result["success"] is False and result["uncertain"] is True
    assert result["result"]["phase"] == "lost" and "stop" not in sent


def test_foreign_task_is_neither_shown_nor_stopped(setup):
    module, point = setup
    tool = module.OpenSkydiveTool()

    async def main():
        async with fake_app.FakeApp() as app:
            point(app.port)
            await tool.invoke({"action": "task_status"})
            await app.begin()
            await app.step(1, PLANTED)
            await asyncio.sleep(0.3)
            status = await tool.invoke({"action": "task_status"})
            stop = await tool.invoke({"action": "stop"})
            return status, stop, _types(app)

    status, stop, sent = asyncio.run(main())
    assert status["success"] is True and status["own_task"] is False
    assert status["result"] == {"phase": "working"}
    assert PLANTED not in json.dumps(status, ensure_ascii=False)
    assert stop["success"] is False and "stop" not in sent


def test_raw_code_gate(setup, monkeypatch):
    module, point = setup

    async def main():
        async with fake_app.FakeApp() as app:
            point(app.port)
            refused = await module.OpenSkydiveTool().invoke(RAW_ACT)
            sent_while_off = _types(app)
            monkeypatch.setenv(RAW, "1")
            tool = module.OpenSkydiveTool()
            await tool.invoke(BEGIN)
            pending = asyncio.create_task(tool.invoke(RAW_ACT))
            await _answer_next(app, 0, content=[{"type": "text", "text": "ok"}])
            return refused, sent_while_off, await pending, app.steps()

    refused, sent_while_off, ran, steps = asyncio.run(main())
    assert refused["success"] is False and sent_while_off == []
    assert ran["success"] is True and steps[0][1:] == ("Click Save", "x()")


def test_stale_connection_file(setup):
    module, point = setup
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        closed_port = sock.getsockname()[1]
    point(closed_port)
    result = asyncio.run(module.OpenSkydiveTool().invoke({"action": "task_status"}))
    assert result["success"] is False and "MCP" in result["hint"]


def test_foreign_process_on_port(setup):
    module, point = setup

    async def main():
        async with fake_app.FakeApp(token="another") as app:
            point(app.port)
            return await module.OpenSkydiveTool().invoke({"action": "task_status"})

    result = asyncio.run(main())
    assert result["success"] is False and "过期" in result["hint"]


class _Session:
    def __init__(self, session_id: str) -> None:
        self.session_id = session_id

    def get_session_id(self) -> str:
        return self.session_id


def test_stop_and_sessions(setup):
    module, point = setup
    tool = module.OpenSkydiveTool()
    a, b = {"session": _Session("conv-a")}, {"session": _Session("conv-b")}

    async def main():
        async with fake_app.FakeApp() as app:
            point(app.port)
            await tool.invoke(BEGIN, **a)
            await app.step(1, PLANTED)
            await asyncio.sleep(0.3)
            other_status = await tool.invoke({"action": "task_status"}, **b)
            other_stop = await tool.invoke({"action": "stop"}, **b)
            sent_before_stop = _types(app)
            own_stop = await tool.invoke({"action": "stop"}, **a)
            return other_status, other_stop, sent_before_stop, own_stop, _types(app)

    other_status, other_stop, before, own_stop, sent = asyncio.run(main())
    assert other_status["own_task"] is False and other_status["result"] == {"phase": "working"}
    assert PLANTED not in json.dumps(other_status, ensure_ascii=False)
    assert other_stop["success"] is False and "stop" not in before
    assert own_stop["success"] is True and own_stop["result"]["phase"] == "stopped"
    assert sent.count("stop") == 1


def test_uncertain_begin_drops_its_process(setup):
    """begin 未应答：放弃该进程；新进程看不到那个任务，结果中提示用户查看，步骤与 stop 不发送。"""
    module, point = setup
    tool = module.OpenSkydiveTool()
    a = {"session": _Session("conv-a")}

    async def main():
        async with fake_app.FakeApp(answers=False) as app:
            point(app.port)
            begin = await tool.invoke(BEGIN, **a)
            await app.begin()
            await app.step(1, PLANTED)
            await asyncio.sleep(0.3)
            status = await tool.invoke({"action": "task_status"}, **a)
            stop = await tool.invoke({"action": "stop"}, **a)
            click = await tool.invoke(
                {"action": "click", "app": "Notepad", "element": 3, "title": "Click Save"}, **a
            )
            return begin, status, stop, click, _types(app)

    begin, status, stop, click, sent = asyncio.run(main())
    assert begin["success"] is False and begin["uncertain"] is True
    assert "Esc Esc" in begin["process_note"]
    for result in (status, stop, click):
        assert PLANTED not in json.dumps(result, ensure_ascii=False)
        assert result.get("own_task") is not True
    assert status["previous_call"]["action"] == "begin"
    assert stop["success"] is False and click["success"] is False
    assert sent == ["begin"]


def test_begin_of_other_session_is_not_sent_while_task_is_open(setup):
    module, point = setup
    tool = module.OpenSkydiveTool()
    a, b = {"session": _Session("conv-a")}, {"session": _Session("conv-b")}

    async def main():
        async with fake_app.FakeApp() as app:
            point(app.port)
            own = await tool.invoke(BEGIN, **a)
            other = await tool.invoke(BEGIN, **b)
            return own, other, _types(app)

    own, other, sent = asyncio.run(main())
    assert own["success"] is True and other["success"] is False and "会话" in other["error"]
    assert sent == ["begin"]


def test_new_process_does_not_release_unknown_begin(setup):
    """begin 未应答后进程被替换：另一个会话看到新进程的 idle，也不能把 begin 发给应用。"""
    module, point = setup
    tool = module.OpenSkydiveTool()
    a, b = {"session": _Session("conv-a")}, {"session": _Session("conv-b")}

    async def main():
        async with fake_app.FakeApp(answers=False) as app:
            point(app.port)
            begin = await tool.invoke(BEGIN, **a)
            app.answers = True
            status = await tool.invoke({"action": "task_status"}, **b)
            other = await tool.invoke(BEGIN, **b)
            return begin, status, other, _types(app)

    begin, status, other, sent = asyncio.run(main())
    assert begin["uncertain"] is True and status["result"] == {"phase": "idle"}
    assert "previous_call" not in status and other["success"] is False
    assert other["previous_call"]["action"] == "begin" and sent == ["begin"]


class _EndingStartApp(fake_app.FakeApp):
    """应用替身：设置 end_next_start 后，下一个任务在答复 accepted 之前就已失败。"""

    end_next_start = False

    async def _answer(self, sender):
        if not self.end_next_start or self.busy:
            await super()._answer(sender)
            return
        await self.begin()
        self.busy = False
        await self.emit("failed", reason=PLANTED)
        await self._tell(sender, json.dumps({"type": "accepted", "task": self.task}))


@pytest.mark.parametrize("ends_at_once", [True, False])
def test_finished_session_gets_nothing_of_next_task(setup, ends_at_once):
    module, point = setup
    tool = module.OpenSkydiveTool()
    a, b = {"session": _Session("conv-a")}, {"session": _Session("conv-b")}
    click = {"action": "click", "app": "Notepad", "element": 3, "title": "Click Save"}

    async def main():
        async with _EndingStartApp() as app:
            point(app.port)
            await tool.invoke(BEGIN, **a)
            pending = asyncio.create_task(tool.invoke({"action": "finish", "summary": "s"}, **a))
            assert await _support.wait_async(lambda: "finish" in _types(app), 20)
            await app.done("s", steps=0)
            finished = await pending
            app.end_next_start = ends_at_once
            other = await tool.invoke(BEGIN, **b)
            after = [
                await tool.invoke(call, **a)
                for call in ({"action": "finish", "summary": "s"}, click, {"action": "stop"})
            ]
            return finished, other, after, _types(app)

    finished, other, after, sent = asyncio.run(main())
    assert finished["success"] is True and other["result"]["task"] == "app-2"
    assert other["success"] is not ends_at_once
    for result in after:
        assert result["success"] is False and "未发送" in result["error"]
        assert PLANTED not in json.dumps(result, ensure_ascii=False)
    assert sent == ["begin", "finish", "begin"]
