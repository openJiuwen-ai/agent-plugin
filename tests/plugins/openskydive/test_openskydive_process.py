# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""openskydive 行为测试（二）：用假 ``openskydive --mcp`` 子进程验证进程生命周期与清理。

在父进程仍存活时统计子进程：成功、自身超时、外部取消、服务崩溃、服务在空闲时退出、初始化超时、
启动挂起、启动中取消、父进程被强制结束、空闲与保留上限、工具实例被回收。无 openjiuwen 环境时整体跳过。
"""

from __future__ import annotations

import asyncio
import contextlib
import gc
import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import pytest

pytest.importorskip("openjiuwen")
pytest.importorskip("mcp.server.fastmcp")

_spec = importlib.util.spec_from_file_location(
    "openskydive_support", Path(__file__).with_name("_support.py")
)
_support = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_support)

BEGIN = {"action": "begin", "goal": "Save the file"}
STATUS = {"action": "task_status"}
RAW = "OPENSKYDIVE_ALLOW_RAW_CODE"


def _click(title: str = "Click Save") -> dict:
    return {"action": "click", "app": "Notepad", "element": 3, "title": title}


def _raw(title: str) -> dict:
    return {"action": "act", "title": title, "code": "pass"}


@pytest.fixture()
def server(tmp_path, monkeypatch):
    """返回 (tool 模块, 读取服务 PID 的函数, 设置服务参数的函数)。"""
    module = _support.load_module(_support.TOOL_PATH, "openskydive_tool_process")
    pid_file = tmp_path / "server.pid"
    extra: list[str] = []

    def command():
        args = [str(_support.FAKE_SERVER), "--pid-file", str(pid_file), *extra, "--mcp"]
        return sys.executable, args

    def configure(*args):
        extra[:] = list(args)

    def pid():
        return int(pid_file.read_text(encoding="utf-8"))

    monkeypatch.setattr(module, "_server_command", command)
    monkeypatch.setenv(RAW, "1")
    return module, pid, configure


def _new_children(before: set[int]) -> set[int]:
    return _support.children(os.getpid()) - before


def test_process_count_is_stable_without_server():
    first = _support.children(os.getpid())
    second = _support.children(os.getpid())
    assert first == second
    assert _support.parse_ps("10 1 S\n20 10 R\n30 10 Z\n", exclude=20) == {10: 1}


def test_success_reuses_one_process_then_cleans_up(server):
    module, pid, _ = server
    before = _support.children(os.getpid())
    tool = module.OpenSkydiveTool()

    async def main():
        begin = await tool.invoke(BEGIN)
        first = pid()
        observe = await tool.invoke({"action": "observe", "app": "Notepad"})
        click = await tool.invoke(_click())
        finish = await tool.invoke({"action": "finish", "summary": "saved"})
        assert pid() == first and _support.alive(first)
        assert len(_new_children(before)) >= 1
        return begin, observe, click, finish

    begin, observe, click, finish = asyncio.run(main())
    assert all(r["success"] for r in (begin, observe, click, finish))
    assert observe["images_not_returned"][0]["mime_type"] == "image/png"
    assert click["text"] == "computer.app('Notepad').element(3).click()"
    assert _support.wait_until(lambda: not _new_children(before))


def test_own_timeout_closes_process(server, monkeypatch):
    module, _, _ = server
    monkeypatch.setattr(module, "_LONG_CALL_TIMEOUT", 1.0)
    before = _support.children(os.getpid())
    tool = module.OpenSkydiveTool()

    async def main():
        await tool.invoke(BEGIN)
        result = await tool.invoke(_raw("sleep"))
        return result, _new_children(before)

    result, left = asyncio.run(main())
    assert result["success"] is False and result["uncertain"] is True
    assert "已关闭" in result["error"] and left == set()


def test_external_cancel_blocks_until_status(server):
    module, pid, _ = server
    before = _support.children(os.getpid())
    tool = module.OpenSkydiveTool()

    async def main():
        await tool.invoke(BEGIN)
        first = pid()
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(tool.invoke(_raw("sleep")), 1.0)
        blocked = await tool.invoke(_raw("Click Save"))
        status = await tool.invoke(STATUS)
        return first, blocked, status, _support.alive(first), pid()

    first, blocked, status, still_alive, second = asyncio.run(main())
    assert still_alive and first == second
    assert blocked["success"] is False and blocked["previous_call"]["action"] == "act"
    assert status["success"] is True and status["previous_call"]["action"] == "act"
    assert _support.wait_until(lambda: not _new_children(before))


def test_server_crash_is_reported_and_replaced(server):
    module, pid, _ = server
    before = _support.children(os.getpid())
    tool = module.OpenSkydiveTool()

    async def main():
        await tool.invoke(BEGIN)
        first = pid()
        crashed = await tool.invoke(_raw("crash"))
        gone = await _support.wait_async(lambda: not _new_children(before), 10)
        again = await tool.invoke(STATUS)
        return first, crashed, gone, again, pid()

    first, crashed, gone, again, second = asyncio.run(main())
    assert crashed["success"] is False and crashed["uncertain"] is True
    assert gone and again["success"] is True and second != first
    assert _support.wait_until(lambda: not _new_children(before))


def test_server_exit_while_idle_is_not_uncertain(server):
    module, pid, _ = server
    before = _support.children(os.getpid())
    tool = module.OpenSkydiveTool()

    async def main():
        await tool.invoke(BEGIN)
        first = pid()
        await tool.invoke(_raw("exit-later"))
        gone = await _support.wait_async(lambda: not _support.alive(first), 10)
        after = await tool.invoke(_raw("Click Save"))
        return gone, after

    gone, after = asyncio.run(main())
    assert gone and after["success"] is False and "uncertain" not in after
    assert "未发送" in after["error"]
    assert _support.wait_until(lambda: not _new_children(before))


def test_init_timeout_cleans_up(server, monkeypatch):
    module, _, configure = server
    configure("--hang")
    monkeypatch.setattr(module, "_INIT_TIMEOUT", 1.0)
    before = _support.children(os.getpid())

    async def main():
        result = await module.OpenSkydiveTool().invoke(BEGIN)
        return result, await _support.wait_async(lambda: not _new_children(before), 10)

    result, gone = asyncio.run(main())
    assert result["success"] is False and "初始化" in result["error"]
    assert gone


def test_cancel_during_hung_start_abandons_start(server, monkeypatch):
    module, _, _ = server
    import mcp.client.stdio as stdio

    @contextlib.asynccontextmanager
    async def hanging(params):
        await asyncio.sleep(3600)
        yield None, None

    monkeypatch.setattr(stdio, "stdio_client", hanging)
    tool = module.OpenSkydiveTool()

    async def main():
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(tool.invoke(STATUS), 0.5)
        return await _support.wait_async(tool._bridge._owner.done, 5)

    assert asyncio.run(main())


def test_cancel_during_start_closes_late_process(server):
    module, _, configure = server
    configure("--start-delay", "2")
    before = _support.children(os.getpid())
    tool = module.OpenSkydiveTool()

    async def main():
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(tool.invoke(BEGIN), 0.5)
        started = bool(_new_children(before))
        closed = await _support.wait_async(lambda: not _new_children(before), 15)
        return started, closed

    started, closed = asyncio.run(main())
    assert started and closed


HOLDER = """
import asyncio, importlib.util, sys
spec = importlib.util.spec_from_file_location("holder_tool", sys.argv[1])
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
module._server_command = lambda: (sys.executable, [sys.argv[2], "--pid-file", sys.argv[3], "--mcp"])

async def main():
    tool = module.OpenSkydiveTool()
    result = await tool.invoke({"action": "begin", "goal": "g"})
    print("ready" if result["success"] else "failed", flush=True)
    await asyncio.sleep(3600)

asyncio.run(main())
"""


def test_forced_parent_exit_takes_server_down(tmp_path):
    holder = tmp_path / "holder.py"
    holder.write_text(HOLDER, encoding="utf-8")
    pid_file = tmp_path / "server.pid"
    args = [sys.executable, str(holder), str(_support.TOOL_PATH), str(_support.FAKE_SERVER)]
    args.append(str(pid_file))
    proc = subprocess.Popen(args, stdout=subprocess.PIPE, text=True)
    try:
        assert _support.read_marker(proc.stdout, ("ready", "failed"), 60) == "ready"
        server_pid = int(pid_file.read_text(encoding="utf-8"))
        assert _support.alive(server_pid)
    finally:
        proc.kill()
        proc.wait(10)
    assert _support.wait_until(lambda: not _support.alive(server_pid))


def test_idle_close_counts_from_last_call(server, monkeypatch):
    module, _, _ = server
    monkeypatch.setattr(module, "_IDLE_TIMEOUT", 6.0)

    async def main():
        tool = module.OpenSkydiveTool()
        await tool.invoke(STATUS)
        bridge = tool._bridge
        await asyncio.sleep(3.5)
        await tool.invoke(STATUS)
        await asyncio.sleep(3.5)
        usable_after_first_limit = bridge.usable
        closed_later = await _support.wait_async(lambda: not bridge.usable, 15)
        return usable_after_first_limit, closed_later

    assert asyncio.run(main()) == (True, True)


def test_finish_wakes_close_timer(server, monkeypatch):
    module, _, _ = server
    monkeypatch.setattr(module, "_IDLE_TIMEOUT", 1.0)
    monkeypatch.setattr(module, "_HOLD_TIMEOUT", 120.0)
    before = _support.children(os.getpid())

    async def main():
        tool = module.OpenSkydiveTool()
        await tool.invoke(BEGIN)
        await asyncio.sleep(1.5)
        finish = await tool.invoke({"action": "finish", "summary": "saved"})
        return finish, await _support.wait_async(lambda: not _new_children(before), 20)

    finish, released = asyncio.run(main())
    assert finish["success"] is True and released


def test_status_polling_does_not_hold_open_task(server, monkeypatch):
    module, pid, _ = server
    monkeypatch.setattr(module, "_IDLE_TIMEOUT", 60.0)
    monkeypatch.setattr(module, "_HOLD_TIMEOUT", 4.0)
    before = _support.children(os.getpid())

    async def main():
        tool = module.OpenSkydiveTool()
        await tool.invoke(BEGIN)
        server_pid = pid()
        deadline = asyncio.get_running_loop().time() + 25
        while _support.alive(server_pid) and asyncio.get_running_loop().time() < deadline:
            await tool.invoke(STATUS)
            await asyncio.sleep(0.5)
        return not _support.alive(server_pid)

    assert asyncio.run(main())
    assert _support.wait_until(lambda: not _new_children(before))


def test_tools_are_listed_once_before_first_call(server, tmp_path):
    module, _, configure = server
    log = tmp_path / "requests.log"
    configure("--log-file", str(log))

    async def main():
        tool = module.OpenSkydiveTool()
        await tool.invoke(BEGIN)
        await tool.invoke(_raw("Click Save"))
        await tool.invoke(STATUS)

    asyncio.run(main())
    expected = ["list_tools", "task_status", "begin", "act", "task_status"]
    assert log.read_text(encoding="utf-8").split() == expected


def test_open_task_is_released_after_hold_limit(server, monkeypatch):
    module, pid, _ = server
    monkeypatch.setattr(module, "_IDLE_TIMEOUT", 1.0)
    monkeypatch.setattr(module, "_HOLD_TIMEOUT", 3.0, raising=False)
    before = _support.children(os.getpid())

    async def main():
        tool = module.OpenSkydiveTool()
        await tool.invoke(BEGIN)
        await asyncio.sleep(2.0)
        held = _support.alive(pid())
        released = await _support.wait_async(lambda: not _new_children(before), 8)
        return held, released

    assert asyncio.run(main()) == (True, True)


def test_step_that_ends_task_releases_process(server, monkeypatch):
    module, pid, _ = server
    monkeypatch.setattr(module, "_IDLE_TIMEOUT", 1.0)
    before = _support.children(os.getpid())

    async def main():
        tool = module.OpenSkydiveTool()
        await tool.invoke(BEGIN)
        ended = await tool.invoke(_raw("esc"))
        return ended, await _support.wait_async(lambda: not _new_children(before), 8)

    ended, released = asyncio.run(main())
    assert ended["success"] is False and ended["result"]["outcome"] == "stopped_by_user"
    assert released


def _release_openjiuwen_caches() -> None:
    """openjiuwen 的签名缓存（lru_cache，4096 项）持有调用过的工具实例；清空它，模拟缓存项被淘汰。"""
    from openjiuwen.core.runner.callback import decorator, framework

    for module in (decorator, framework):
        for value in list(vars(module).values()):
            if callable(getattr(value, "cache_clear", None)):
                value.cache_clear()


def test_dropped_tool_after_begin_closes_process(server):
    module, pid, _ = server
    before = _support.children(os.getpid())

    async def main():
        tool = module.OpenSkydiveTool()
        await tool.invoke(BEGIN)
        server_pid = pid()
        del tool
        _release_openjiuwen_caches()
        gc.collect()
        gone = await _support.wait_async(lambda: not _support.alive(server_pid), 10)
        return gone, _new_children(before)

    gone, left = asyncio.run(main())
    assert gone and left == set()


def test_hold_limit_applies_to_back_to_back_calls(server, monkeypatch):
    module, pid, _ = server
    monkeypatch.setattr(module, "_IDLE_TIMEOUT", 60.0)
    monkeypatch.setattr(module, "_HOLD_TIMEOUT", 3.0)
    before = _support.children(os.getpid())

    async def main():
        tool = module.OpenSkydiveTool()
        await tool.invoke(BEGIN)
        first = pid()
        loop = asyncio.get_running_loop()
        deadline = loop.time() + 8
        while pid() == first and loop.time() < deadline:
            await tool.invoke(STATUS)
        replaced = pid() != first
        return replaced, await _support.wait_async(lambda: not _support.alive(first), 15)

    assert asyncio.run(main()) == (True, True)
    assert _support.wait_until(lambda: not _new_children(before))
