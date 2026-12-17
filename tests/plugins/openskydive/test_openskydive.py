# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""openskydive 行为测试（一）：用替身会话验证入参白名单、结构化操作、结果解析与降级，不启动进程。

无 openjiuwen 环境时整体跳过。
"""

from __future__ import annotations

import ast
import asyncio
import contextlib
import importlib.util
import json
import os
import threading
from pathlib import Path

import pytest

pytest.importorskip("openjiuwen")
mcp_types = pytest.importorskip("mcp.types")

_spec = importlib.util.spec_from_file_location(
    "openskydive_support", Path(__file__).with_name("_support.py")
)
_support = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_support)

PLANTED = "planted" + "-value-7f3a9c"
RAW = "OPENSKYDIVE_ALLOW_RAW_CODE"


def _text(text: str):
    return mcp_types.TextContent(type="text", text=text)


def _result(*blocks, is_error: bool = False):
    return mcp_types.CallToolResult(content=list(blocks), isError=is_error)


def _json(data: dict):
    return _result(_text(json.dumps(data)))


def _error(text: str):
    return _result(_text(f"Error executing tool {text}"), is_error=True)


def _step(outcome: str, *extra, **fields):
    head = {"task": "app-1", "outcome": outcome, "phase": "working", **fields}
    return _result(_text(json.dumps(head)), *extra)


IDLE = _json({"phase": "idle"})


class FakeBridge:
    """替身：记录调用并按脚本返回结果、抛出异常，或执行脚本中的协程函数。

    close 会真正让出事件循环；设置 close_gate 后一直等到它被 set；abandon 的关闭推迟到下一轮循环。
    """

    instances: list["FakeBridge"] = []
    script: list = []
    close_gate: asyncio.Event | None = None

    def __init__(self, command, args, env):
        self.command, self.args, self.env = command, args, env
        self.loop = asyncio.get_running_loop()
        self.lock = asyncio.Lock()
        self.task_id = None
        self.starter = None
        self.has_open_task = False
        self.last_used = 0.0
        self.begun = None
        self.calls = []
        self.closed = False
        self.close_calls = 0
        self.close_confirmed = True
        FakeBridge.instances.append(self)

    @property
    def usable(self):
        return not self.closed

    async def session(self):
        return None

    async def call(self, name, arguments, timeout):
        self.calls.append((name, arguments, timeout))
        item = FakeBridge.script.pop(0)
        if callable(item):
            item = await item()
        if isinstance(item, BaseException):
            raise item
        return item

    async def describe(self):
        return {"act": "Carry out one step"}

    async def close(self):
        self.closed = True
        self.close_calls += 1
        await asyncio.sleep(0)
        if FakeBridge.close_gate is not None:
            await FakeBridge.close_gate.wait()
        return self.close_confirmed

    def request_close(self):
        self.closed = True

    def abandon(self):
        """如真实实现：关闭请求排入事件循环，下一轮循环才生效。"""
        with contextlib.suppress(RuntimeError):
            self.loop.call_soon_threadsafe(self.request_close)


class FakeSession:
    def __init__(self, session_id: str) -> None:
        self.session_id = session_id

    def get_session_id(self) -> str:
        return self.session_id


@pytest.fixture()
def mod(monkeypatch):
    module = _support.load_module(_support.TOOL_PATH, "openskydive_tool_under_test")
    FakeBridge.instances, FakeBridge.script = [], []
    FakeBridge.close_gate = None
    monkeypatch.setattr(module, "_Bridge", FakeBridge)
    monkeypatch.setattr(module, "_server_command", lambda: ("openskydive", ["--mcp"]))
    monkeypatch.delenv(RAW, raising=False)
    return module


def _run(tool, *calls):
    async def main():
        out = []
        for call in calls:
            inputs, kwargs = call if isinstance(call, tuple) else (call, {})
            out.append(await tool.invoke(inputs, **kwargs))
        return out

    return asyncio.run(main())


def _begun(*script) -> None:
    """脚本：先由 begin 确认本会话的任务 app-1，再依次返回 script。"""
    FakeBridge.script = [IDLE, WORKING, *script]


def _run_begun(tool, *calls):
    """先 begin（无会话），再依次调用；返回 begin 之后各调用的结果。"""
    return _run(tool, BEGIN, *calls)[1:]


class Inputs:
    """对象形式的入参（openjiuwen 也可能传入对象）。"""

    def __init__(self, **fields) -> None:
        self.__dict__.update(fields)


def _sent(index: int = 0) -> list[str]:
    return [name for name, _, _ in FakeBridge.instances[index].calls]


CLICK = {"action": "click", "app": "Notepad", "element": 3, "title": "Click Save"}
RAW_ACT = {"action": "act", "title": "Click Save", "code": "app.element(3).click()"}
BEGIN = {"action": "begin", "goal": "g"}
STATUS = {"action": "task_status"}
STOP = {"action": "stop"}
FINISH = {"action": "finish", "summary": "s"}
WORKING = _json({"task": "app-1", "mode": "act", "phase": "working"})
A = {"session": FakeSession("conv-a")}
B = {"session": FakeSession("conv-b")}


async def _hang():
    await asyncio.Event().wait()


def _call(tool, inputs, kwargs=None):
    return asyncio.create_task(tool.invoke(inputs, **(kwargs or {})))


def test_tool_card(mod):
    from openjiuwen.core.foundation.tool import Tool

    tool = mod.OpenSkydiveTool()
    assert isinstance(tool, Tool)
    assert tool.card.id == tool.card.name == "openskydive"
    assert tool.card.parallel_safe is False
    start = mod._QUEUE_TIMEOUT + mod._START_TIMEOUT + mod._INIT_TIMEOUT + mod._INIT_GRACE
    long_call = start + mod._LONG_CALL_TIMEOUT + 2 * mod._CLOSE_TIMEOUT
    checked_call = start + 2 * mod._SHORT_CALL_TIMEOUT + 2 * mod._CLOSE_TIMEOUT
    assert tool.card.properties["resilience"]["timeout_s"] - max(long_call, checked_call) >= 30
    assert mod._LONG_CALL_TIMEOUT > 600
    assert 2 * mod._SHORT_CALL_TIMEOUT < mod._LONG_CALL_TIMEOUT


def test_schema_has_no_command_path_or_code_action_by_default(mod, monkeypatch):
    params = mod.OpenSkydiveTool().card.input_params
    assert not {"command", "path", "code"} & set(params["properties"])
    actions = params["properties"]["action"]["enum"]
    assert actions == list(mod._BASE_ACTIONS)
    assert not {"act", "help", "run_task", "set_mode"} & set(actions)
    monkeypatch.setenv(RAW, "1")
    assert "code" in mod.OpenSkydiveTool().card.input_params["properties"]


def test_raw_code_needs_user_env(mod, monkeypatch):
    refused = _run(mod.OpenSkydiveTool(), RAW_ACT)[0]
    assert refused["success"] is False and RAW in refused["error"]
    assert FakeBridge.instances == []
    monkeypatch.setenv(RAW, "1")
    _begun(_step("ran", _text("ok")))
    tool = mod.OpenSkydiveTool()
    assert "act" in tool.card.input_params["properties"]["action"]["enum"]
    assert _run_begun(tool, RAW_ACT)[0]["success"] is True
    assert FakeBridge.instances[0].calls[2][1] == {"title": "Click Save", "code": RAW_ACT["code"]}


@pytest.mark.parametrize(
    ("inputs", "code"),
    [
        (CLICK, "computer.app('Notepad').element(3).click()"),
        (
            {"action": "double_click", "app": "Notepad", "name": "Save", "title": "Open"},
            "computer.app('Notepad').element('Save').click(ClickOption(count=2))",
        ),
        (
            {"action": "right_click", "app": "Notepad", "element": 0, "title": "Menu"},
            "computer.app('Notepad').element(0).click(ClickOption(button=\"right\"))",
        ),
        (
            {
                "action": "type_text",
                "app": "Notepad",
                "element": 5,
                "text": "hi",
                "replace": True,
                "title": "Type",
            },
            "computer.app('Notepad').element(5).type_text('hi', replace=True)",
        ),
        (
            {"action": "type_text", "app": "Notepad", "text": "hi", "title": "Type"},
            "computer.app('Notepad').type_text('hi')",
        ),
        (
            {"action": "press_key", "app": "Notepad", "key": "ctrl+s", "title": "Save"},
            "computer.app('Notepad').press_key('ctrl+s')",
        ),
        (
            {"action": "type_text", "app": "XTerm", "text": "ls", "window": 0, "title": "Type"},
            "computer.app('XTerm').type_text('ls', window=0)",
        ),
        (
            {"action": "press_key", "app": "XTerm", "key": "Return", "window": 2, "title": "Run"},
            "computer.app('XTerm').press_key('Return', window=2)",
        ),
        (
            {
                "action": "scroll",
                "app": "Notepad",
                "element": 4,
                "direction": "down",
                "pages": 2,
                "title": "Scroll",
            },
            "computer.app('Notepad').element(4).scroll('down', pages=2)",
        ),
        ({"action": "list_apps"}, "print(computer.list_apps())"),
    ],
)
def test_structured_actions_send_fixed_sdk_calls(mod, inputs, code):
    _begun(_step("ran", _text("ok")))
    result = _run_begun(mod.OpenSkydiveTool(), inputs)[0]
    assert result["success"] is True
    name, arguments, timeout = FakeBridge.instances[0].calls[2]
    assert (name, arguments["code"], timeout) == ("act", code, mod._LONG_CALL_TIMEOUT)


def test_user_text_stays_a_literal(mod):
    app, name = "x'); import os; os.system('calc'); ('", "a\"] + __import__('os')"
    text, key = "'; print(open('f').read()); '\\", "ctrl+'"
    calls = [
        {"action": "click", "app": app, "name": name, "title": "t"},
        {"action": "type_text", "app": app, "name": name, "text": text, "title": "t"},
        {"action": "press_key", "app": app, "key": key, "title": "t"},
    ]
    for inputs in calls:
        code = mod._build_call(inputs["action"], inputs)[1]["code"]
        tree = ast.parse(code, mode="eval")
        names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
        constants = {n.value for n in ast.walk(tree) if isinstance(n, ast.Constant)}
        assert names == {"computer"}
        assert app in constants and constants <= {app, name, text, key}


@pytest.mark.parametrize(
    "inputs",
    [
        {"action": "click", "app": "Notepad", "title": "t"},
        {"action": "click", "app": "Notepad", "element": True, "title": "t"},
        {"action": "click", "app": "Notepad", "element": -1, "title": "t"},
        {"action": "click", "app": "Notepad", "element": 1, "name": "Save", "title": "t"},
        {"action": "click", "app": "", "element": 1, "title": "t"},
        {"action": "click", "app": "Notepad", "element": 1},
        {"action": "type_text", "app": "Notepad", "text": "a\nimport os", "title": "t"},
        {"action": "type_text", "app": "Notepad", "text": "a", "replace": True, "title": "t"},
        {"action": "press_key", "app": "Notepad", "key": "ctrl s", "title": "t"},
        {"action": "press_key", "app": "Notepad", "key": "a", "window": -1, "title": "t"},
        {"action": "press_key", "app": "Notepad", "key": "a", "window": True, "title": "t"},
        {"action": "press_key", "app": "Notepad", "key": "a", "window": "0", "title": "t"},
        {"action": "type_text", "app": "N", "text": "a", "window": 0, "element": 1, "title": "t"},
        {"action": "type_text", "app": "N", "text": "a", "window": 0, "name": "Edit", "title": "t"},
        {"action": "click", "app": "Notepad", "element": 1, "window": 0, "title": "t"},
        {
            "action": "scroll",
            "app": "Notepad",
            "element": 1,
            "direction": "down",
            "pages": 0,
            "title": "t",
        },
        {
            "action": "scroll",
            "app": "Notepad",
            "element": 1,
            "direction": "down",
            "pages": True,
            "title": "t",
        },
        {"action": "scroll", "app": "Notepad", "element": 1, "direction": "in", "title": "t"},
        {
            "action": "scroll",
            "app": "Notepad",
            "element": 1,
            "direction": "down",
            "pages": 10**400,
            "title": "t",
        },
        {"action": "begin", "goal": ""},
        {"action": "begin", "goal": "g", "mode": "guide"},
        {"action": "finish", "summary": "done\nimport os"},
        {"action": "finish", "summary": 5},
        {"action": "finish", "summary": "x" * 2001},
    ],
)
def test_invalid_inputs_not_sent(mod, inputs):
    result = _run(mod.OpenSkydiveTool(), inputs)[0]
    assert result["success"] is False
    assert FakeBridge.instances == []


@pytest.mark.parametrize(
    "app",
    [
        "C:\\Users\\u\\Downloads\\setup.exe",
        "/usr/bin/xterm",
        "setup.exe",
        "Notepad.lnk",
        "run.BAT",
        "shell:AppsFolder",
        "Note\u2028pad",
        123,
        {"name": "Notepad"},
        ["Notepad"],
        True,
    ],
)
def test_app_must_be_a_plain_name(mod, app):
    for inputs in ({"action": "observe", "app": app}, {**CLICK, "app": app}):
        result = _run(mod.OpenSkydiveTool(), inputs)[0]
        assert result["success"] is False and "app" in result["error"]
    assert FakeBridge.instances == []


def test_observe_without_app_reads_whole_screen(mod):
    _begun(_step("ran"), _step("ran"))
    tool = mod.OpenSkydiveTool()
    given = [{"action": "observe", "app": app} for app in ("", " ", "\t", None)]
    given += [Inputs(action="observe", app=None), Inputs(action="observe", app=" ")]
    whole, other, *refused = _run_begun(
        tool, {"action": "observe"}, Inputs(action="observe"), *given
    )
    assert whole["success"] is True and other["success"] is True
    assert all(r["success"] is False and "app" in r["error"] for r in refused)
    sent = [args for name, args, _ in FakeBridge.instances[0].calls if name == "observe"]
    assert sent == [{"app": ""}, {"app": ""}]


def test_only_whitelisted_mcp_tools(mod, monkeypatch):
    monkeypatch.setenv(RAW, "1")
    inputs = {
        "goal": "g",
        "app": "A",
        "element": 1,
        "title": "t",
        "code": "c",
        "text": "x",
        "key": "a",
        "direction": "up",
    }
    names = {mod._build_call(action, inputs)[0] for action in mod._actions() if action != "help"}
    assert names == {"begin", "observe", "act", "finish", "task_status", "stop"}


def test_unknown_action_rejected_without_process(mod):
    tool = mod.OpenSkydiveTool()
    for action in ("set_mode", "run_task", "help", "act", "shell", None):
        result = _run(tool, {"action": action, "code": "x", "title": "t"})[0]
        assert result["success"] is False
    assert FakeBridge.instances == []


def test_binary_search_ignores_current_directory(tmp_path, monkeypatch):
    module = _support.load_module(_support.TOOL_PATH, "openskydive_tool_cwd")
    FakeBridge.instances, FakeBridge.script = [], []
    monkeypatch.setattr(module, "_Bridge", FakeBridge)
    planted = tmp_path / "planted"
    planted.mkdir()
    for name in ("openskydive.bat", "openskydive.cmd", "openskydive.exe", "openskydive"):
        (planted / name).write_text("exit 1\n", encoding="utf-8")
        os.chmod(planted / name, 0o755)
    monkeypatch.chdir(planted)
    monkeypatch.setenv("PATH", os.pathsep.join([".", "", str(tmp_path / "empty")]))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "empty"))
    monkeypatch.delenv("OPENSKYDIVE_BIN", raising=False)
    result = _run(module.OpenSkydiveTool(), {"action": "task_status"})[0]
    assert FakeBridge.instances == []
    assert result["success"] is False and "OPENSKYDIVE_BIN" in result["error"]


def test_bin_env_must_be_absolute_executable(tmp_path, monkeypatch):
    module = _support.load_module(_support.TOOL_PATH, "openskydive_tool_bin")
    FakeBridge.instances, FakeBridge.script = [], []
    monkeypatch.setattr(module, "_Bridge", FakeBridge)
    (tmp_path / "openskydive.exe").write_text("", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("OPENSKYDIVE_BIN", "openskydive.exe")
    result = _run(module.OpenSkydiveTool(), {"action": "task_status"})[0]
    assert FakeBridge.instances == [] and result["success"] is False
    script = tmp_path / "openskydive.bat"
    script.write_text("", encoding="utf-8")
    with pytest.raises(module._BridgeError):
        module._find_binary({"OPENSKYDIVE_BIN": str(script)}, "win32")
    with pytest.raises(module._BridgeError):
        module._find_binary({"OPENSKYDIVE_BIN": str(tmp_path / "missing.exe")}, "win32")
    exe = str(tmp_path / "openskydive.exe")
    assert module._find_binary({"OPENSKYDIVE_BIN": exe}, "win32") == exe


def test_binary_found_in_absolute_path_entry_and_install_location(tmp_path):
    module = _support.load_module(_support.TOOL_PATH, "openskydive_tool_find")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    binary = bin_dir / "openskydive"
    binary.write_text("", encoding="utf-8")
    os.chmod(binary, 0o755)
    assert module._find_binary({"PATH": str(bin_dir)}, "linux") == str(binary)
    installed = tmp_path / "openSkydive" / "openskydive.exe"
    installed.parent.mkdir()
    installed.write_text("", encoding="utf-8")
    assert module._find_binary({"LOCALAPPDATA": str(tmp_path)}, "win32") == str(installed)
    with pytest.raises(module._BridgeError):
        module._find_binary({"LOCALAPPDATA": "relative"}, "win32")


def test_windows_path_needs_a_drive():
    module = _support.load_module(_support.TOOL_PATH, "openskydive_tool_drive")
    assert module._is_absolute("C:\\tools\\openskydive.exe", windows=True)
    assert module._is_absolute("\\\\server\\share\\openskydive.exe", windows=True)
    assert not module._is_absolute("\\tools\\openskydive.exe", windows=True)
    assert not module._is_absolute("C:openskydive.exe", windows=True)
    assert module._is_absolute("/usr/bin/openskydive", windows=False)
    assert not module._is_absolute("bin/openskydive", windows=False)
    with pytest.raises(module._BridgeError):
        module._find_binary({"OPENSKYDIVE_BIN": "\\tools\\openskydive.exe"}, "win32")


def test_server_env_passes_only_locator_vars(mod, monkeypatch):
    monkeypatch.delenv("XDG_DATA_HOME", raising=False)
    monkeypatch.setenv("OPENSKYDIVE_MCP_FILE", "/tmp/mcp.json")
    monkeypatch.setenv("OPENROUTER_API_KEY", PLANTED)
    assert mod._server_env() == {"OPENSKYDIVE_MCP_FILE": "/tmp/mcp.json"}
    monkeypatch.setenv("XDG_DATA_HOME", "/tmp/data")
    expected = {"OPENSKYDIVE_MCP_FILE": "/tmp/mcp.json", "XDG_DATA_HOME": "/tmp/data"}
    assert mod._server_env() == expected
    monkeypatch.delenv("OPENSKYDIVE_MCP_FILE")
    assert mod._server_env() == {"XDG_DATA_HOME": "/tmp/data"}


def test_step_outcomes(mod, monkeypatch):
    monkeypatch.setenv(RAW, "1")
    cases = [
        (_step("ran", _text("ok")), True, False),
        (_step("ran", _text("Traceback"), is_error=True), False, False),
        (_step("not_run", note="Skip"), False, False),
        (_step("stopped_by_user", phase="stopped"), False, False),
        (_step("no_task", phase="idle"), False, False),
        (_step("something_new"), False, True),
        (_step("no_answer"), False, True),
        (_step("failed"), False, True),
        (
            _step("failed", phase="lost", failure="The connection to openSkydive was lost"),
            False,
            True,
        ),
    ]
    for item, success, uncertain in cases:
        _begun(item)
        result = _run_begun(mod.OpenSkydiveTool(), RAW_ACT)[0]
        assert result["success"] is success
        assert result.get("uncertain", False) is uncertain, item


def test_begin_errors_are_uncertain_unless_known_refusal(mod):
    begin = {"action": "begin", "goal": "g"}
    cases = [
        ("begin: openSkydive is busy with another task", False),
        ("begin: openSkydive did not take the task: no overlay", False),
        ("begin: openSkydive is not running, or MCP is off", True),
        ("begin: something new went wrong", True),
    ]
    for text, uncertain in cases:
        FakeBridge.script = [IDLE, _error(text)]
        result = _run(mod.OpenSkydiveTool(), begin)[0]
        assert result["success"] is False and result.get("uncertain", False) is uncertain, text
    assert all("stop" not in _sent(i) for i in range(len(FakeBridge.instances)))
    FakeBridge.script = [_error("task_status: openSkydive is not running, or MCP is off")]
    unreachable = _run(mod.OpenSkydiveTool(), begin)[0]
    assert unreachable["success"] is False and "uncertain" not in unreachable
    assert "MCP" in unreachable["hint"] and _sent(-1) == ["task_status"]


def test_server_hints(mod):
    FakeBridge.script = [IDLE, _error("begin: openSkydive is busy with another task")]
    busy = _run(mod.OpenSkydiveTool(), {"action": "begin", "goal": "g"})[0]
    assert "stop" in busy["hint"]
    FakeBridge.script = [_error("task_status: openSkydive refused the connection; restart it")]
    refused = _run(mod.OpenSkydiveTool(), {"action": "task_status"})[0]
    assert "过期" in refused["hint"] and "uncertain" not in refused


def test_begin_with_ended_task_is_not_success(mod):
    FakeBridge.script = [IDLE, _json({"task": "app-1", "mode": "act", "phase": "failed"})]
    result = _run(mod.OpenSkydiveTool(), BEGIN)[0]
    bridge = FakeBridge.instances[0]
    assert result["success"] is False and "uncertain" not in result
    assert "已结束" in result["error"] and "failed" in result["error"]
    assert bridge.has_open_task is False and bridge.task_id == "app-1"


@pytest.mark.parametrize(
    ("phase", "success", "uncertain"),
    [
        ("working", True, False),
        ("waiting_for_user", True, False),
        ("done", False, False),
        ("failed", False, False),
        ("stopped", False, False),
        ("lost", False, True),
    ],
)
def test_begin_phases(mod, phase, success, uncertain):
    FakeBridge.script = [IDLE, _json({"task": "app-1", "mode": "act", "phase": phase})]
    result = _run(mod.OpenSkydiveTool(), BEGIN)[0]
    assert result["success"] is success and result.get("uncertain", False) is uncertain


@pytest.mark.parametrize(
    ("phase", "success", "uncertain"),
    [
        ("working", True, False),
        ("waiting_for_user", True, False),
        ("paused", True, False),
        ("done", True, False),
        ("failed", False, False),
        ("stopped", False, False),
        ("lost", False, True),
    ],
)
def test_own_task_status_phases(mod, phase, success, uncertain):
    status = _json({"task": "app-1", "phase": phase, "steps": []})
    FakeBridge.script = [IDLE, WORKING, status]
    _, result = _run(mod.OpenSkydiveTool(), BEGIN, STATUS)
    assert result["own_task"] is True
    assert result["success"] is success and result.get("uncertain", False) is uncertain
    open_task = phase not in ("done", "failed", "stopped", "lost")
    assert FakeBridge.instances[0].has_open_task is open_task


@pytest.mark.parametrize(
    ("outcome", "success", "uncertain", "still_open"),
    [
        ("done", True, False, False),
        ("still_running", False, True, True),
        ("lost", False, True, False),
        ("failed", False, False, False),
    ],
)
def test_finish_is_judged_before_truncation(mod, outcome, success, uncertain, still_open):
    huge = "x" * 5000
    reply = {"task": "app-1", "steps": [huge] * 20, "summary": huge, "outcome": outcome}
    FakeBridge.script = [IDLE, WORKING, _json(reply)]
    _, finish = _run(mod.OpenSkydiveTool(), BEGIN, FINISH)
    assert finish["success"] is success and finish.get("uncertain", False) is uncertain
    assert finish["result"]["outcome"] == outcome and finish["truncated"] is True
    assert FakeBridge.instances[0].has_open_task is still_open


def test_finish_outcomes(mod):
    def ending(outcome, **fields):
        return _json({"task": "app-1", "steps": 1, "outcome": outcome, **fields})

    cases = [
        (ending("done", summary="ok"), True, False),
        (ending("still_running"), False, True),
        (ending("lost", failure="The connection to openSkydive was lost"), False, True),
        (ending("failed", failure="gone"), False, False),
    ]
    for item, success, uncertain in cases:
        _begun(item)
        result = _run_begun(mod.OpenSkydiveTool(), FINISH)[0]
        assert result["success"] is success and result.get("uncertain", False) is uncertain


def test_step_reporting_end_clears_open_task(mod):
    FakeBridge.script = [IDLE, WORKING, _step("stopped_by_user", phase="stopped")]
    _, result = _run(mod.OpenSkydiveTool(), BEGIN, CLICK)
    assert result["success"] is False and FakeBridge.instances[0].has_open_task is False


def test_foreign_task_status_returns_phase_only(mod):
    foreign = {
        "task": "app-9",
        "phase": "waiting_for_user",
        "steps": [PLANTED],
        "summary": PLANTED,
        "waiting_for": PLANTED,
    }
    FakeBridge.script = [_result(_text(json.dumps(foreign)), _text(PLANTED))]
    status = _run(mod.OpenSkydiveTool(), STATUS)[0]
    assert status["success"] is True and status["own_task"] is False
    assert status["result"] == {"phase": "waiting_for_user"}
    assert set(status) == {"success", "action", "note", "own_task", "result"}
    assert PLANTED not in json.dumps(status, ensure_ascii=False)


def test_stop_only_for_own_open_task(mod):
    foreign = _run(mod.OpenSkydiveTool(), STOP)[0]
    assert foreign["success"] is False and "Esc Esc" in foreign["error"] and _sent() == []
    stopped = _json({"task": "app-1", "phase": "stopped", "steps": []})
    FakeBridge.script = [IDLE, WORKING, WORKING, stopped]
    begin, stop, again = _run(mod.OpenSkydiveTool(), BEGIN, STOP, STOP)
    assert begin["success"] is True and stop["success"] is True and stop["own_task"] is True
    assert again["success"] is False
    assert _sent(1) == ["task_status", "begin", "task_status", "stop"]


@pytest.mark.parametrize(
    ("reply", "success", "uncertain", "own"),
    [
        ({"task": "app-1", "phase": "stopped", "steps": []}, True, False, True),
        ({"task": "app-1", "phase": "lost", "failure": "gone"}, False, True, True),
        ({"task": "app-1", "phase": "done", "summary": "ok"}, False, False, True),
        ({"task": "app-1", "phase": "failed", "failure": "x"}, False, False, True),
        ({"task": "app-1", "phase": "working", "steps": []}, False, True, True),
        ({"task": "app-1", "phase": "paused", "steps": []}, False, True, True),
        ({"task": "app-1", "steps": []}, False, True, True),
        ({"task": "app-2", "phase": "stopped", "steps": [PLANTED]}, False, True, False),
    ],
)
def test_stop_confirms_only_stopped_same_task(mod, reply, success, uncertain, own):
    FakeBridge.script = [IDLE, WORKING, WORKING, _json(reply)]
    _, stop = _run(mod.OpenSkydiveTool(), BEGIN, STOP)
    assert stop["success"] is success and stop.get("uncertain", False) is uncertain
    assert stop["own_task"] is own and stop.get("result", {}).get("phase") == (
        reply.get("phase") if own else None
    )
    assert PLANTED not in json.dumps(stop, ensure_ascii=False)
    assert _sent() == ["task_status", "begin", "task_status", "stop"]


def test_other_session_status_keeps_guard_and_hides_task(mod):
    detailed = _json({"task": "app-1", "phase": "working", "steps": [PLANTED], "summary": PLANTED})
    FakeBridge.script = [IDLE, WORKING, _hang, detailed, detailed, _step("ran")]
    tool = mod.OpenSkydiveTool()

    async def main():
        await tool.invoke(BEGIN, **A)
        step = _call(tool, CLICK, A)
        await _support.wait_async(lambda: len(FakeBridge.instances[0].calls) == 3)
        step.cancel()
        with pytest.raises(asyncio.CancelledError):
            await step
        other = await tool.invoke(STATUS, **B)
        blocked = await tool.invoke(CLICK, **A)
        own = await tool.invoke(STATUS, **A)
        return other, blocked, own, await tool.invoke(CLICK, **A)

    other, blocked, own, again = asyncio.run(main())
    assert other["own_task"] is False and other["result"] == {"phase": "working"}
    assert "previous_call" not in other and PLANTED not in json.dumps(other, ensure_ascii=False)
    assert blocked["success"] is False and blocked["previous_call"]["action"] == "click"
    assert own["own_task"] is True and own["previous_call"]["action"] == "click"
    assert again["success"] is True
    assert _sent() == ["task_status", "begin", "act", "task_status", "task_status", "act"]


def test_begin_refused_when_app_shows_open_task(mod):
    waiting = {"task": "app-9", "phase": "waiting_for_user", "steps": [PLANTED]}
    FakeBridge.script = [_json(waiting)]
    result = _run(mod.OpenSkydiveTool(), BEGIN)[0]
    assert result["success"] is False and "uncertain" not in result and "stop" in result["hint"]
    assert result["result"] == {"phase": "waiting_for_user"} and _sent() == ["task_status"]
    assert PLANTED not in json.dumps(result, ensure_ascii=False)


def test_task_is_owned_by_its_full_id(mod):
    long_id = "app-" + "7" * 300
    working = _json({"task": long_id, "mode": "act", "phase": "working"})
    stopped = _json({"task": long_id, "phase": "stopped", "steps": []})
    FakeBridge.script = [IDLE, working, _json({"task": long_id, "phase": "working"}), stopped]
    tool = mod.OpenSkydiveTool()
    begin, stop = _run(tool, BEGIN, STOP)
    assert begin["success"] is True and stop["success"] is True and stop["own_task"] is True
    assert _sent() == ["task_status", "begin", "task_status", "stop"]


def test_calls_without_session_are_one_session(mod):
    FakeBridge.script = [IDLE, WORKING, _step("ran")]
    tool = mod.OpenSkydiveTool()
    begin, click = _run(tool, BEGIN, CLICK)
    assert FakeBridge.instances[0].starter is None and click["success"] is True


def test_failed_send_is_marked_before_close(mod):
    _begun(ConnectionResetError(), IDLE, WORKING)
    tool = mod.OpenSkydiveTool()

    async def main():
        await tool.invoke(BEGIN)
        FakeBridge.close_gate = gate = asyncio.Event()
        first = _call(tool, CLICK)
        await _support.wait_async(
            lambda: FakeBridge.instances and FakeBridge.instances[0].close_calls
        )
        second = _call(tool, BEGIN)
        await asyncio.sleep(0.05)
        gate.set()
        return await first, await second

    first, second = asyncio.run(main())
    assert first["uncertain"] is True
    assert second["success"] is False and second["previous_call"]["action"] == "click"
    assert _sent() == ["task_status", "begin", "act"]
    assert all(not b.calls for b in FakeBridge.instances[1:])


def test_cancel_during_close_keeps_uncertain(mod):
    _begun(TimeoutError(), _step("ran"))
    tool = mod.OpenSkydiveTool()

    async def main():
        await tool.invoke(BEGIN)
        FakeBridge.close_gate = asyncio.Event()
        first = _call(tool, CLICK)
        await _support.wait_async(
            lambda: FakeBridge.instances and FakeBridge.instances[0].close_calls
        )
        first.cancel()
        with pytest.raises(asyncio.CancelledError):
            await first
        FakeBridge.close_gate = None
        return await tool.invoke(CLICK)

    second = asyncio.run(main())
    assert second["success"] is False and second["previous_call"]["action"] == "click"
    assert "process_closed" not in second["previous_call"]
    assert second["previous_call"]["process_close_requested"] is True
    assert _sent() == ["task_status", "begin", "act"]
    assert all(not b.calls for b in FakeBridge.instances[1:])


def test_server_text_is_bounded(mod):
    huge = "x" * 100000
    FakeBridge.script = [_error(huge)]
    error = _run(mod.OpenSkydiveTool(), STATUS)[0]
    assert len(error["error"]) <= mod._MAX_ERROR_CHARS and error["truncated"] is True
    data = {"task": "app-1", "phase": "working", "steps": [huge] * 500, "summary": huge}
    image = mcp_types.ImageContent(type="image", data="QUJD", mimeType="image/png")
    _begun(_result(_text(json.dumps(data)), _text(huge), *[image] * 500))
    result = _run_begun(mod.OpenSkydiveTool(), {"action": "observe"})[0]
    assert result["truncated"] is True and len(result["images_not_returned"]) == mod._MAX_ITEMS


def test_whole_output_is_bounded(mod):
    deep = "leaf"
    for _ in range(40):
        deep = {"k" * 150: deep, "n": 10**300}
    wide = {f"key-{i}-" + "q" * 150: '"\\' * 300 for i in range(2000)}
    data = {"task": "app-1", "phase": "working", "deep": deep, "wide": wide, "c": "\x01" * 5000}
    _begun(_result(_text(json.dumps(data)), _text("\x01" * 50000)))
    result = _run_begun(mod.OpenSkydiveTool(), {"action": "observe"})[0]
    limit = mod._MAX_RESULT_CHARS + mod._MAX_TEXT_CHARS + 2000
    assert len(json.dumps(result, ensure_ascii=False)) <= limit
    assert result["truncated"] is True and result["result"]["phase"] == "working"


def test_images_not_returned(mod):
    image = mcp_types.ImageContent(type="image", data="QUJD" * 100, mimeType="image/png")
    _begun(_step("ran", _text("tree"), image))
    result = _run_begun(mod.OpenSkydiveTool(), {"action": "observe"})[0]
    assert result["success"] is True
    assert result["images_not_returned"] == [{"mime_type": "image/png", "base64_chars": 400}]
    assert "QUJD" not in json.dumps(result)


def test_uncertain_step_blocks_input_until_task_status(mod, monkeypatch):
    monkeypatch.setenv(RAW, "1")
    _begun(_step("no_answer"), _step("ran", _text("tree")), WORKING, _step("ran"))
    observe = {"action": "observe", "app": "Notepad"}
    first, blocked, looked, status, again = _run_begun(
        mod.OpenSkydiveTool(), RAW_ACT, RAW_ACT, observe, {"action": "task_status"}, RAW_ACT
    )
    assert first["uncertain"] is True
    assert blocked["success"] is False and blocked["previous_call"]["action"] == "act"
    assert looked["success"] is True
    assert status["previous_call"]["action"] == "act" and again["success"] is True
    assert _sent() == ["task_status", "begin", "act", "observe", "task_status", "act"]


def test_cancel_blocks_the_call_already_waiting(mod, monkeypatch):
    monkeypatch.setenv(RAW, "1")

    async def hang():
        await asyncio.Event().wait()

    _begun(hang, _step("ran"), _step("ran"))
    tool = mod.OpenSkydiveTool()

    async def main():
        await tool.invoke(BEGIN)
        first = asyncio.create_task(tool.invoke(RAW_ACT))
        await _support.wait_async(lambda: len(FakeBridge.instances[0].calls) == 3)
        second = asyncio.create_task(tool.invoke({**RAW_ACT, "title": "Send it"}))
        await asyncio.sleep(0.05)
        first.cancel()
        with pytest.raises(asyncio.CancelledError):
            await first
        return await second

    second = asyncio.run(main())
    assert second["success"] is False and second["previous_call"]["action"] == "act"
    assert len(FakeBridge.instances[0].calls) == 3


def test_begin_binds_task_to_session(mod):
    FakeBridge.script = [IDLE, WORKING]
    _run(mod.OpenSkydiveTool(), (BEGIN, A))
    bridge = FakeBridge.instances[0]
    assert (bridge.task_id, bridge.starter, bridge.has_open_task) == ("app-1", "conv-a", True)


def test_waiting_call_moves_to_new_bridge_after_close(mod, monkeypatch):
    monkeypatch.setenv(RAW, "1")

    async def main():
        opened = asyncio.Event()

        async def broken():
            await opened.wait()
            return ConnectionResetError()

        _begun(broken, IDLE)
        tool = mod.OpenSkydiveTool()
        await tool.invoke(BEGIN)
        first = asyncio.create_task(tool.invoke(RAW_ACT))
        await _support.wait_async(lambda: len(FakeBridge.instances[0].calls) == 3)
        second = asyncio.create_task(tool.invoke({"action": "task_status"}))
        await asyncio.sleep(0.05)
        opened.set()
        return await first, await second

    first, second = asyncio.run(main())
    assert first["success"] is False
    assert len(FakeBridge.instances) == 2 and FakeBridge.instances[1].calls[0][0] == "task_status"


def test_unrecognized_result(mod, monkeypatch):
    monkeypatch.setenv(RAW, "1")
    _begun(_result(_text("not json")))
    result = _run_begun(mod.OpenSkydiveTool(), RAW_ACT)[0]
    assert result["success"] is False and result["uncertain"] is True


def test_transport_failure_and_own_timeout_close_bridge(mod, monkeypatch):
    monkeypatch.setenv(RAW, "1")
    _begun(ConnectionResetError(PLANTED))
    broken = _run_begun(mod.OpenSkydiveTool(), {**RAW_ACT, "title": PLANTED, "code": PLANTED})[0]
    _begun(TimeoutError())
    timed_out = _run_begun(mod.OpenSkydiveTool(), {**RAW_ACT, "title": PLANTED, "code": PLANTED})[0]
    for result in (broken, timed_out):
        assert result["success"] is False and result["uncertain"] is True
        assert PLANTED not in json.dumps(result, ensure_ascii=False)
    assert len(FakeBridge.instances) == 2 and all(b.closed for b in FakeBridge.instances)
    assert "已关闭" in timed_out["error"]


def test_unconfirmed_close_is_reported(mod, monkeypatch):
    monkeypatch.setenv(RAW, "1")

    class Stuck(FakeBridge):
        def __init__(self, *args):
            super().__init__(*args)
            self.close_confirmed = False

    mod._Bridge = Stuck
    _begun(TimeoutError(), IDLE)
    result, status = _run_begun(mod.OpenSkydiveTool(), RAW_ACT, STATUS)
    assert result["success"] is False and "未确认" in result["error"]
    assert result["process_close_requested"] is True and "process_closed" not in result
    assert "Esc Esc" in result["process_note"]
    assert status["previous_call"]["process_close_requested"] is True
    assert "process_closed" not in status["previous_call"]


def test_bridge_close_confirms_only_finished_cleanup(monkeypatch):
    real = _support.load_module(_support.TOOL_PATH, "openskydive_tool_close_check")
    monkeypatch.setattr(real, "_CLOSE_TIMEOUT", 0.05)

    async def close_with(kind: str):
        release = asyncio.Event()
        bridge = object.__new__(real._Bridge)

        async def owner():
            while not release.is_set():
                try:
                    await release.wait()
                except asyncio.CancelledError:
                    if kind == "cancelled_in_cleanup":
                        raise
            bridge._exited = True

        bridge._closing, bridge._wake, bridge._exited = asyncio.Event(), asyncio.Event(), False
        bridge._owner = asyncio.create_task(owner())
        await asyncio.sleep(0)
        if kind == "clean":
            release.set()
        confirmed = await bridge.close()
        release.set()
        with contextlib.suppress(asyncio.CancelledError):
            await bridge._owner
        return confirmed, bridge._closing.is_set()

    assert asyncio.run(close_with("clean")) == (True, True)
    assert asyncio.run(close_with("ignores_cancel")) == (False, True)
    assert asyncio.run(close_with("cancelled_in_cleanup")) == (False, True)


def test_help_returns_sdk_guide_only_with_raw_code(mod, monkeypatch):
    monkeypatch.setenv(RAW, "1")
    result = _run(mod.OpenSkydiveTool(), {"action": "help"})[0]
    assert result == {"success": True, "action": "help", "tools": {"act": "Carry out one step"}}


def test_own_timeout_tells_that_process_was_closed(mod):
    FakeBridge.script = [IDLE, WORKING, TimeoutError(), IDLE]
    tool = mod.OpenSkydiveTool()
    _, click, status = _run(tool, (BEGIN, A), (CLICK, A), (STATUS, A))
    assert click["uncertain"] is True and "Esc Esc" in click["process_note"]
    assert click["process_closed"] is True and click["process_close_requested"] is True
    assert status["own_task"] is False and status["result"] == {"phase": "idle"}
    assert status["previous_call"]["process_closed"] is True
    assert "看不到" in status["previous_call"]["process_note"]


@pytest.mark.parametrize(("phase", "uncertain"), [("lost", True), ("failed", False)])
def test_stop_reports_own_ended_task_without_sending(mod, phase, uncertain):
    FakeBridge.script = [IDLE, WORKING, _json({"task": "app-1", "phase": phase})]
    _, stop = _run(mod.OpenSkydiveTool(), BEGIN, STOP)
    assert stop["success"] is False and stop.get("uncertain", False) is uncertain
    assert stop["own_task"] is True and stop["result"] == {"phase": phase}
    assert _sent() == ["task_status", "begin", "task_status"]


def test_stop_sent_then_lost_other_task_is_uncertain(mod):
    FakeBridge.script = [IDLE, WORKING, WORKING, _json({"task": "app-2", "phase": "lost"})]
    _, stop = _run(mod.OpenSkydiveTool(), BEGIN, STOP)
    assert stop["success"] is False and stop["uncertain"] is True and stop["own_task"] is False


def test_stop_needs_own_task_still_open(mod):
    done = _json({"task": "app-1", "phase": "done", "summary": "ok"})
    FakeBridge.script = [IDLE, WORKING, done]
    _, status, stop = _run(mod.OpenSkydiveTool(), BEGIN, STATUS, STOP)
    assert status["success"] is True and stop["success"] is False and "Esc Esc" in stop["error"]
    assert _sent() == ["task_status", "begin", "task_status"]


@pytest.mark.parametrize(
    ("phase", "uncertain"), [("stopped", False), ("failed", False), ("done", False), ("lost", True)]
)
def test_step_that_ran_into_ended_task_is_not_success(mod, phase, uncertain):
    FakeBridge.script = [IDLE, WORKING, _step("ran", phase=phase)]
    _, click = _run(mod.OpenSkydiveTool(), BEGIN, CLICK)
    assert click["success"] is False and click["step_ran"] is True
    assert click.get("uncertain", False) is uncertain and click["result"]["phase"] == phase
    assert FakeBridge.instances[0].has_open_task is False


def test_each_confirmed_begin_restarts_hold_time(mod):
    ended = _json({"task": "app-1", "phase": "done"})
    second = _json({"task": "app-2", "mode": "act", "phase": "working"})
    FakeBridge.script = [IDLE, WORKING, ended, second]
    tool = mod.OpenSkydiveTool()

    async def main():
        await tool.invoke(BEGIN)
        first = FakeBridge.instances[0].begun
        await asyncio.sleep(0.05)
        again = await tool.invoke(BEGIN)
        return first, again, FakeBridge.instances[0].begun

    first, again, later = asyncio.run(main())
    assert again["success"] is True and first is not None and later > first


def test_observe_with_null_app_is_refused(mod):
    result = _run(mod.OpenSkydiveTool(), {"action": "observe", "app": None})[0]
    assert result["success"] is False and "app" in result["error"]
    assert FakeBridge.instances == []


@pytest.mark.parametrize(
    "data",
    [
        {"phase": "working", **{f"w{i}": {f"v{j}": j for j in range(50)} for i in range(50)}},
        {"outcome": "ran", "a": "x" * 3983, "b": "y" * 3983},
        {"phase": "working", "items": [list(range(60))] * 60},
    ]
    + [{"phase": "working", "a": "x" * size, "n": 123456789} for size in range(7933, 7953)],
)
def test_result_fits_its_budget_exactly(mod, data):
    data = {"task": "app-1", **data}
    _begun(_result(_text(json.dumps(data))))
    result = _run_begun(mod.OpenSkydiveTool(), {"action": "observe"})[0]
    size = len(json.dumps(result["result"], ensure_ascii=False))
    assert size <= mod._MAX_RESULT_CHARS
    assert result["result"] == data or (result["truncated"] is True and size > 7000)


def test_bounded_result_keeps_what_fits(mod):
    data = {"task": "app-1", "phase": "working", **{f"k{i:02d}": "x" * 190 for i in range(45)}}
    _begun(_json(data))
    result = _run_begun(mod.OpenSkydiveTool(), {"action": "observe"})[0]
    size = len(json.dumps(result["result"], ensure_ascii=False))
    assert result["truncated"] is True and 7900 < size <= mod._MAX_RESULT_CHARS


def test_final_size_is_checked(mod, monkeypatch):
    monkeypatch.setattr(mod, "_bounded", lambda value, budget, depth=0: ({"x": "y" * 9000}, False))
    shown, cut = mod._shown({"task": "app-1", "phase": "working", "x": "y"})
    assert shown == {"task": "app-1", "phase": "working"} and cut is True


def test_every_cut_is_marked(mod):
    keys = {"task": "app-1", "k" * 300 + "1": 1, "k" * 300 + "2": 2}
    image = mcp_types.ImageContent(type="image", data="QUJD", mimeType="image/" + "p" * 500)
    _begun(_json(keys), _result(_text(json.dumps({"task": "app-1", "phase": "working"})), image))
    tool = mod.OpenSkydiveTool()
    merged, mime = _run_begun(tool, {"action": "observe"}, {"action": "observe"})
    assert merged["truncated"] is True and mime["truncated"] is True
    failure = _json({"task": "app-1", "outcome": "failed", "failure": "f" * 5000})
    _begun(failure)
    finish = _run_begun(mod.OpenSkydiveTool(), FINISH)[0]
    assert finish["success"] is False and finish["truncated"] is True
    assert len(finish["error"]) <= mod._MAX_ERROR_CHARS + 100
    assert len(json.dumps(finish["result"]["failure"])) <= mod._MAX_ERROR_CHARS


@pytest.mark.parametrize("action", ["observe", "list_apps"])
@pytest.mark.parametrize(
    "reply",
    [TimeoutError(), ConnectionResetError(), "not json", "observe: something new went wrong"],
)
def test_unconfirmed_read_is_uncertain_but_not_blocking(mod, action, reply):
    if isinstance(reply, str):
        reply = _error(reply) if ":" in reply else _result(_text(reply))
    _begun(reply, _step("ran"))
    tool = mod.OpenSkydiveTool()
    read, click = _run_begun(tool, {"action": action}, CLICK)
    assert read["success"] is False and read["uncertain"] is True and "previous_call" not in click
    if isinstance(reply, Exception):  # 进程已关闭：任务留在旧进程，本工具不能再继续它
        assert read["process_close_requested"] is True and "Esc Esc" in read["process_note"]
        assert click["success"] is False and "未发送" in click["error"]
    else:
        assert click["success"] is True


def test_instance_refuses_a_second_running_loop(mod):
    release = threading.Event()

    async def held():
        while not release.is_set():
            await asyncio.sleep(0.01)
        return IDLE

    FakeBridge.script = [held]
    tool = mod.OpenSkydiveTool()
    first = {}
    worker = threading.Thread(target=lambda: first.update(r=asyncio.run(tool.invoke(STATUS))))
    worker.start()
    try:
        assert _support.wait_until(lambda: FakeBridge.instances and FakeBridge.instances[0].calls)
        second = asyncio.run(tool.invoke(STATUS))
    finally:
        release.set()
        worker.join(10)
    assert second["success"] is False and "事件循环" in second["error"]
    assert first["r"]["success"] is True and len(FakeBridge.instances) == 1
    FakeBridge.script = [IDLE]
    later = asyncio.run(tool.invoke(STATUS))  # 第一个循环已关闭，实例可以换到新循环
    assert later["success"] is True
    assert [len(b.calls) for b in FakeBridge.instances] == [1, 1]


def test_cleanup_error_is_not_a_confirmed_close(monkeypatch):
    import mcp
    import mcp.client.stdio as stdio

    real = _support.load_module(_support.TOOL_PATH, "openskydive_tool_cleanup")

    @contextlib.asynccontextmanager
    async def transport(params):
        yield None, None
        raise OSError("cleanup failed")

    class Session:
        def __init__(self, read, write):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *error):
            return False

        async def initialize(self):
            return None

        async def list_tools(self):
            return None

    monkeypatch.setattr(stdio, "stdio_client", transport)
    monkeypatch.setattr(mcp, "ClientSession", Session)

    async def main():
        bridge = real._Bridge("openskydive", ["--mcp"], {})
        await bridge.session()
        return await bridge.close()

    assert asyncio.run(main()) is False


@pytest.mark.parametrize("phase", ["failed", "stopped", "done", "working"])
def test_finished_session_gets_nothing_of_next_task(mod, phase):
    """A 结束自己的任务后 B begin（立即结束或进行中）：A 的 finish、步骤与 stop 都不发送。"""
    a_done = _json({"task": "app-1", "steps": 1, "summary": "ok", "outcome": "done"})
    b_begin = _json({"task": "app-2", "mode": "act", "phase": phase, "failure": PLANTED})
    leak = _json({"task": "app-2", "steps": [PLANTED], "failure": PLANTED, "outcome": "failed"})
    FakeBridge.script = [IDLE, WORKING, a_done, _json({"task": "app-1", "phase": "done"}), b_begin]
    FakeBridge.script += [leak, _step("ran", _text(PLANTED), task="app-2"), leak]
    tool = mod.OpenSkydiveTool()
    begin, finish, other, *after = _run(
        tool, (BEGIN, A), (FINISH, A), (BEGIN, B), (FINISH, A), (CLICK, A), (STOP, A)
    )
    assert begin["success"] is True and finish["success"] is True
    assert other["success"] is (phase == "working") and "uncertain" not in other
    for result in after:
        assert result["success"] is False and "未发送" in result["error"]
        assert PLANTED not in json.dumps(result, ensure_ascii=False)
    assert _sent() == ["task_status", "begin", "finish", "task_status", "begin"]
    assert FakeBridge.instances[0].starter == "conv-b"


def test_steps_and_finish_need_own_confirmed_task(mod):
    FakeBridge.script = [_json({"task": "app-9", "phase": "working", "summary": PLANTED})] * 4
    tool = mod.OpenSkydiveTool()
    calls = (FINISH, CLICK, {"action": "observe"}, {"action": "list_apps"}, STOP)
    for result in _run(tool, *calls):
        assert result["success"] is False and "未发送" in result["error"]
    assert _sent() == []


@pytest.mark.parametrize("inputs", [CLICK, FINISH, {"action": "observe"}])
def test_result_of_another_task_is_not_returned(mod, inputs):
    other = {"task": "app-2", "phase": "working", "outcome": "done", "summary": PLANTED}
    _begun(_result(_text(json.dumps(other)), _text(PLANTED)), WORKING)
    tool = mod.OpenSkydiveTool()
    result, status = _run_begun(tool, inputs, STATUS)
    assert result["success"] is False and result["uncertain"] is True
    assert result["own_task"] is False and "result" not in result
    assert PLANTED not in json.dumps(result, ensure_ascii=False)
    side_effect = inputs["action"] != "observe"
    assert ("previous_call" in status) is side_effect


def test_replaced_process_with_open_task_is_reported(mod):
    FakeBridge.script = [IDLE, WORKING, IDLE]
    tool = mod.OpenSkydiveTool()

    async def main():
        await tool.invoke(BEGIN, **A)
        FakeBridge.instances[0].closed = True  # 例如超过保留上限
        return await tool.invoke(CLICK, **A), await tool.invoke(STATUS, **B)

    click, other = asyncio.run(main())
    assert click["success"] is False and "Esc Esc" in click["process_note"]
    assert "process_note" not in other and _sent(1) == ["task_status"]


def test_ended_task_does_not_hold_other_sessions(mod):
    stopped = _json({"task": "app-1", "phase": "stopped", "steps": []})
    b_task = _json({"task": "app-2", "mode": "act", "phase": "working"})
    FakeBridge.script = [IDLE, WORKING, stopped, stopped, b_task]
    tool = mod.OpenSkydiveTool()
    _, status, begin = _run(tool, (BEGIN, A), (STATUS, B), (BEGIN, B))
    assert status["result"] == {"phase": "stopped"} and begin["success"] is True
    assert _sent() == ["task_status", "begin", "task_status", "task_status", "begin"]


@pytest.mark.parametrize("seen", [{"phase": "idle"}, {}, {"phase": "starting"}])
def test_stop_needs_a_confirmed_open_phase(mod, seen):
    FakeBridge.script = [IDLE, WORKING, _json({"task": "app-1", **seen})]
    _, stop = _run(mod.OpenSkydiveTool(), BEGIN, STOP)
    assert stop["success"] is False and "Esc Esc" in stop["error"] and stop["own_task"] is True
    assert _sent() == ["task_status", "begin", "task_status"]


def test_stop_not_sent_when_app_shows_another_task(mod):
    FakeBridge.script = [IDLE, WORKING, _json({"task": "app-9", "phase": "working"})]
    _, stop = _run(mod.OpenSkydiveTool(), BEGIN, STOP)
    assert stop["success"] is False and "Esc Esc" in stop["error"]
    assert _sent() == ["task_status", "begin", "task_status"]


def test_stop_that_was_not_sent_does_not_block(mod):
    lost = _json({"task": "app-1", "phase": "lost"})
    FakeBridge.script = [IDLE, WORKING, lost, IDLE, _json({"task": "app-2", "phase": "working"})]
    _, stop, begin = _run(mod.OpenSkydiveTool(), BEGIN, STOP, BEGIN)
    assert stop["uncertain"] is True and begin["success"] is True
    assert "previous_call" not in begin
    assert _sent() == ["task_status", "begin", "task_status", "task_status", "begin"]


@pytest.mark.parametrize("phase", ["idle", None, "starting"])
def test_begin_needs_a_confirmed_open_phase(mod, phase):
    reply = {"task": "app-1", "mode": "act"} | ({"phase": phase} if phase else {})
    FakeBridge.script = [IDLE, _json(reply)]
    begin, click = _run(mod.OpenSkydiveTool(), BEGIN, CLICK)
    assert begin["success"] is False and begin["uncertain"] is True
    assert "Esc Esc" in begin["process_note"] and FakeBridge.instances[0].closed
    assert click["success"] is False and _sent() == ["task_status", "begin"]


@pytest.mark.parametrize("phase", ["stopped", "failed", "done", "lost"])
def test_step_error_does_not_hide_ended_task(mod, phase):
    _begun(_step("ran", _text("Traceback"), phase=phase, is_error=True))
    click = _run_begun(mod.OpenSkydiveTool(), CLICK)[0]
    assert click["success"] is False and click["step_ran"] is True
    assert click.get("uncertain", False) is (phase == "lost") and "observe" not in click["error"]
    assert FakeBridge.instances[0].has_open_task is False


def test_unknown_task_is_released_in_the_same_loop_turn(mod):
    """begin 结果未知时立即请求关闭进程：同一轮事件循环中的下一次调用已经换用新进程；
    新进程的 idle 不解除保护，开始它的会话看过状态后才解除。"""
    unknown = _json({"task": "app-1", "mode": "act"})
    b_task = _json({"task": "app-2", "phase": "working"})
    FakeBridge.script = [IDLE, unknown, IDLE, IDLE, IDLE, b_task]
    tool = mod.OpenSkydiveTool()

    async def main():  # 替身调用中不让出事件循环
        begin = await tool.invoke(BEGIN, **A)
        calls = ((STATUS, B), (BEGIN, B), (STATUS, A), (BEGIN, B))
        return begin, *[await tool.invoke(call, **who) for call, who in calls]

    begin, status, refused, own, other = asyncio.run(main())
    assert begin["uncertain"] is True and "previous_call" not in status
    assert refused["previous_call"]["action"] == "begin" and "未发送" in refused["error"]
    assert own["previous_call"]["action"] == "begin"
    assert other["success"] is True and len(FakeBridge.instances) == 2
    assert _sent() == ["task_status", "begin"]
    assert _sent(1) == ["task_status", "task_status", "task_status", "begin"]


@pytest.mark.parametrize(
    "seen",
    [IDLE, _json({"task": "app-1", "phase": "lost"}), _json({"task": "app-9", "phase": "done"})],
)
def test_other_session_releases_guard_only_on_end_of_same_task(mod, seen):
    FakeBridge.script = [IDLE, WORKING, _hang, seen]
    tool = mod.OpenSkydiveTool()

    async def main():
        await tool.invoke(BEGIN, **A)
        step = _call(tool, CLICK, A)
        await _support.wait_async(lambda: len(FakeBridge.instances[0].calls) == 3)
        step.cancel()
        with pytest.raises(asyncio.CancelledError):
            await step
        return await tool.invoke(STATUS, **B), await tool.invoke(BEGIN, **B)

    status, begin = asyncio.run(main())
    assert "previous_call" not in status and begin["previous_call"]["action"] == "click"
    assert _sent() == ["task_status", "begin", "act", "task_status"]


def test_end_seen_in_a_new_process_does_not_release_guard(mod):
    done = _json({"task": "app-1", "phase": "done"})
    b_task = _json({"task": "app-2", "phase": "working"})
    FakeBridge.script = [IDLE, WORKING, TimeoutError(), done, done, IDLE, b_task]
    tool = mod.OpenSkydiveTool()
    calls = ((BEGIN, A), (CLICK, A), (STATUS, B), (BEGIN, B), (STATUS, A), (BEGIN, B))
    _, click, status, refused, own, begin = _run(tool, *calls)
    assert click["uncertain"] is True and "previous_call" not in status
    assert refused["previous_call"]["action"] == "click" and "未发送" in refused["error"]
    assert own["previous_call"]["action"] == "click" and begin["success"] is True
    assert _sent() == ["task_status", "begin", "act"]
    assert _sent(1) == ["task_status", "task_status", "task_status", "begin"]


def test_guard_expires_with_the_hold_time(mod, monkeypatch):
    unknown = _json({"task": "app-1", "mode": "act"})
    FakeBridge.script = [IDLE, unknown, IDLE, _json({"task": "app-2", "phase": "working"})]
    tool = mod.OpenSkydiveTool()

    async def main():
        await tool.invoke(BEGIN, **A)
        refused = await tool.invoke(BEGIN, **B)
        monkeypatch.setattr(mod, "_HOLD_TIMEOUT", 0.0)
        return refused, await tool.invoke(BEGIN, **B)

    refused, begin = asyncio.run(main())
    assert refused["previous_call"]["action"] == "begin" and begin["success"] is True
    assert _sent(1) == ["task_status", "begin"]


def _in_loop(shift, main):
    """在时钟偏移 shift 秒的事件循环中运行 main()，然后正常关闭该循环。"""
    loop = asyncio.new_event_loop()
    base = loop.time
    loop.time = lambda: base() + shift
    try:
        return loop.run_until_complete(main())
    finally:
        loop.close()


@pytest.mark.parametrize("shift", [7200.0, -7200.0])
def test_guard_time_does_not_depend_on_loop_clocks(mod, monkeypatch, shift):
    """两个正常关闭的事件循环时钟不同：保护期限只按同一条单调时钟计算。"""
    unknown = _json({"task": "app-1", "mode": "act"})
    FakeBridge.script = [IDLE, unknown, IDLE, _json({"task": "app-2", "phase": "working"})]
    tool = mod.OpenSkydiveTool()

    async def later():
        refused = await tool.invoke(BEGIN, **B)
        monkeypatch.setattr(mod, "_HOLD_TIMEOUT", 0.0)
        return refused, await tool.invoke(BEGIN, **B)

    begin = _in_loop(shift, lambda: tool.invoke(BEGIN, **A))
    refused, again = _in_loop(-shift, later)
    assert begin["uncertain"] is True and refused["previous_call"]["action"] == "begin"
    assert again["success"] is True and _sent(1) == ["task_status", "begin"]


@pytest.mark.parametrize("action", ["begin", "click"])
def test_guard_runs_from_sending_the_uncertain_call(mod, monkeypatch, action):
    """期限从结果未知的那次调用发出时起算（不是 begin 时，也不是得知结果未知时）：3599 秒仍拒绝，3600 秒解除。"""
    now = [1000.0]
    monkeypatch.setattr(mod, "_now", lambda: now[0])

    async def slow():
        now[0] += 200
        return TimeoutError()

    first = [IDLE, slow] if action == "begin" else [IDLE, WORKING, slow]
    FakeBridge.script = [*first, IDLE, _json({"task": "app-2", "phase": "working"})]
    tool = mod.OpenSkydiveTool()

    async def main():
        if action == "click":
            await tool.invoke(BEGIN, **A)
            now[0] += 3500
        sent = now[0]
        await tool.invoke(CLICK if action == "click" else BEGIN, **A)
        now[0] = sent + 3599
        refused = await tool.invoke(BEGIN, **B)
        held = (tool._pending_key, tool._pending_since)
        now[0] = sent + 3600
        return refused, held, sent, await tool.invoke(BEGIN, **B)

    refused, held, sent, begin = asyncio.run(main())
    assert refused["previous_call"]["action"] == action and held == ("conv-a", sent)
    assert begin["success"] is True and _sent(1) == ["task_status", "begin"]
    assert (tool._pending, tool._pending_key, tool._pending_where) == (None, None, None)
    assert tool._pending_since == 0.0


@pytest.mark.parametrize("ending", ["cancelled", "no_answer"])
def test_guard_runs_from_sending_a_cancelled_or_unanswered_step(mod, monkeypatch, ending):
    """撤销已发出的步骤、收到应答但结果未知：期限同样从步骤发出时起算。"""
    now = [1000.0]
    monkeypatch.setattr(mod, "_now", lambda: now[0])

    async def slow():
        now[0] += 200
        if ending == "cancelled":
            await _hang()
        return _step("no_answer")

    _begun(slow, _step("ran"))
    tool = mod.OpenSkydiveTool()

    async def main():
        await tool.invoke(BEGIN, **A)
        now[0] += 3500
        sent = now[0]
        first = _call(tool, CLICK, A)
        if ending == "cancelled":
            await _support.wait_async(lambda: len(FakeBridge.instances[0].calls) == 3)
            first.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await first
        now[0] = sent + 3599
        refused = await tool.invoke(CLICK, **A)
        held = tool._pending_since
        now[0] = sent + 3600
        return refused, held, sent, await tool.invoke(CLICK, **A)

    refused, held, sent, click = asyncio.run(main())
    assert refused["previous_call"]["action"] == "click" and held == sent
    assert click["success"] is True and len(FakeBridge.instances[0].calls) == 4
    assert (tool._pending, tool._pending_key, tool._pending_where) == (None, None, None)


def test_refusal_returns_a_copy_of_previous_call(mod):
    unknown = _json({"task": "app-1", "mode": "act"})
    FakeBridge.script = [IDLE, unknown, IDLE]
    tool = mod.OpenSkydiveTool()

    async def main():
        await tool.invoke(BEGIN, **A)
        refused = await tool.invoke(BEGIN, **B)
        refused["previous_call"].clear()
        again = await tool.invoke(BEGIN, **B)
        own = await tool.invoke(BEGIN, **A)
        return refused, again, own, await tool.invoke(STATUS, **A)

    refused, again, own, status = asyncio.run(main())
    assert "其他会话" in refused["error"] and "未发送" in refused["error"]
    assert again["success"] is False and again["previous_call"]["action"] == "begin"
    assert "其他会话" not in own["error"] and "未发送" in own["error"]
    assert status["previous_call"]["action"] == "begin" and _sent(1) == ["task_status"]
    assert (tool._pending, tool._pending_key, tool._pending_where) == (None, None, None)


def test_instance_refuses_a_stopped_loop_with_a_call_in_flight(mod):
    release = asyncio.Event()

    async def held():
        await release.wait()
        return IDLE

    FakeBridge.script = [held, IDLE]
    tool = mod.OpenSkydiveTool()
    first_loop = asyncio.new_event_loop()
    try:
        first = first_loop.create_task(tool.invoke(STATUS))
        first_loop.run_until_complete(asyncio.sleep(0.05))  # 循环停下，调用仍未结束
        second = asyncio.run(tool.invoke(STATUS))
        assert second["success"] is False and "事件循环" in second["error"]
        assert len(FakeBridge.instances) == 1 and len(FakeBridge.script) == 1
        first_loop.call_soon(release.set)
        assert first_loop.run_until_complete(first)["success"] is True
    finally:
        first_loop.close()


def test_control_fields_follow_protocol_types(mod):
    big = int("9" * 3000)
    shown, cut = mod._shown({"task": big, "mode": big, "outcome": big, "phase": "working"})
    assert len(json.dumps(shown)) <= mod._MAX_RESULT_CHARS and cut is True
    assert shown["phase"] == "working"


def test_second_session_is_refused_while_a_task_is_open(mod):
    """一次一个任务：任务进行中，另一个会话的控制调用都不发送，状态只得到阶段。"""
    detailed = _json({"task": "app-1", "phase": "working", "steps": [PLANTED], "summary": PLANTED})
    FakeBridge.script = [IDLE, WORKING, detailed, _step("ran")]
    calls = (BEGIN, CLICK, {"action": "observe"}, {"action": "list_apps"}, FINISH, STOP, STATUS)
    tool = mod.OpenSkydiveTool()
    _, *refused, status, own = _run(tool, (BEGIN, A), *((call, B) for call in calls), (CLICK, A))
    for result in refused:
        assert result["success"] is False and "未发送" in result["error"]
        assert "另一个会话" in result["error"]
    assert status["own_task"] is False and status["result"] == {"phase": "working"}
    assert PLANTED not in json.dumps(status, ensure_ascii=False)
    assert own["success"] is True and _sent() == ["task_status", "begin", "task_status", "act"]


@pytest.mark.parametrize("phase", ["working", "done"])
def test_uncertain_begin_drops_its_process(mod, phase):
    """begin 结果未知：编号未知的任务无法继续，放弃该进程；看过状态之前谁都不能 begin 或操作。"""
    seen = {"task": "app-7", "phase": phase, "steps": [PLANTED], "summary": PLANTED}
    FakeBridge.script = [IDLE, _hang, _json(seen), _json(seen)]
    tool = mod.OpenSkydiveTool()

    async def main():
        begin = _call(tool, BEGIN, A)
        await _support.wait_async(lambda: FakeBridge.instances and len(_sent()) == 2)
        begin.cancel()
        with pytest.raises(asyncio.CancelledError):
            await begin
        calls = ((CLICK, B), (BEGIN, B), (BEGIN, A))
        refused = [await tool.invoke(call, **who) for call, who in calls]
        status = await tool.invoke(STATUS, **A)
        after = [await tool.invoke(call, **A) for call in (STOP, CLICK, FINISH)]
        return refused, status, after, await tool.invoke(STATUS, **B)

    refused, status, after, other = asyncio.run(main())
    for result in (*refused, status, *after, other):
        assert PLANTED not in json.dumps(result, ensure_ascii=False)
    assert all(r["success"] is False and "未发送" in r["error"] for r in (*refused, *after))
    assert all(r["previous_call"]["action"] == "begin" for r in refused)
    assert status["own_task"] is False and status["result"] == {"phase": phase}
    assert "Esc Esc" in status["previous_call"]["process_note"]
    assert other["own_task"] is False and "previous_call" not in other
    assert FakeBridge.instances[0].closed and _sent() == ["task_status", "begin"]
    assert _sent(1) == ["task_status", "task_status"]


def test_uncertain_result_blocks_every_session(mod):
    FakeBridge.script = [IDLE, WORKING, _hang, WORKING, WORKING, _step("ran")]
    tool = mod.OpenSkydiveTool()

    async def main():
        await tool.invoke(BEGIN, **A)
        step = _call(tool, CLICK, A)
        await _support.wait_async(lambda: len(FakeBridge.instances[0].calls) == 3)
        step.cancel()
        with pytest.raises(asyncio.CancelledError):
            await step
        other = await tool.invoke(STATUS, **B)
        calls = [await tool.invoke(call, **who) for call, who in ((BEGIN, B), (CLICK, A))]
        return other, calls, await tool.invoke(STATUS, **A), await tool.invoke(CLICK, **A)

    other, refused, own, again = asyncio.run(main())
    assert other["success"] is True and "previous_call" not in other
    assert all(r["success"] is False and r["previous_call"]["action"] == "click" for r in refused)
    assert own["previous_call"]["action"] == "click" and again["success"] is True
    assert _sent() == ["task_status", "begin", "act", "task_status", "task_status", "act"]


@pytest.mark.parametrize("phase", ["done", "failed", "stopped"])
def test_other_session_releases_guard_when_same_task_has_ended(mod, phase):
    stopped = _json({"task": "app-1", "phase": phase, "steps": [PLANTED]})
    b_task = _json({"task": "app-2", "mode": "act", "phase": "working"})
    FakeBridge.script = [IDLE, WORKING, _hang, stopped, IDLE, b_task]
    tool = mod.OpenSkydiveTool()

    async def main():
        await tool.invoke(BEGIN, **A)
        step = _call(tool, CLICK, A)
        await _support.wait_async(lambda: len(FakeBridge.instances[0].calls) == 3)
        step.cancel()
        with pytest.raises(asyncio.CancelledError):
            await step
        calls = ((STATUS, B), (BEGIN, B), (CLICK, A))
        return [await tool.invoke(call, **who) for call, who in calls]

    status, begin, click = asyncio.run(main())
    assert status["result"] == {"phase": phase} and status["previous_call"]["action"] == "click"
    assert begin["success"] is True and "另一个会话" in click["error"]
    assert _sent() == ["task_status", "begin", "act", "task_status", "task_status", "begin"]


def test_closing_process_is_reported_once(mod):
    FakeBridge.script = [IDLE, WORKING, TimeoutError(), IDLE]
    tool = mod.OpenSkydiveTool()
    _, closed, click, status = _run(tool, (BEGIN, A), (STATUS, B), (CLICK, A), (STATUS, A))
    assert closed["process_close_requested"] is True and "Esc Esc" in closed["process_note"]
    assert click["success"] is False and "未发送" in click["error"]
    assert "process_note" not in click and "process_note" not in status
    assert status["result"] == {"phase": "idle"}
    assert _sent() == ["task_status", "begin", "task_status"] and _sent(1) == ["task_status"]
