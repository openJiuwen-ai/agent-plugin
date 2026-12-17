# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""测试用的假 ``openskydive --mcp``：stdio MCP 服务，结果形状与 openSkydive 0.1.0 相同。

参数：``--pid-file`` 记录本进程 PID；``--start-delay`` 秒后才开始应答；``--hang`` 永不应答；
``--log-file`` 按顺序记录收到的请求（list_tools 与工具名）。
act 的 title 控制行为：``sleep`` 不答复，``crash`` 立即退出，``exit-later`` 答复后退出，
``error`` 返回 ran + is_error，``esc`` 返回用户已停止；其余返回 ran 并回显 code。
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import time
from pathlib import Path

from mcp.server.fastmcp import FastMCP
from mcp.types import ImageContent, TextContent

PIXEL = (
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk"
    "+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
)


class _LoggedServer(FastMCP):
    log_file: str | None = None

    def note(self, name: str) -> None:
        if self.log_file:
            with open(self.log_file, "a", encoding="utf-8") as log:
                log.write(name + "\n")

    async def list_tools(self):
        self.note("list_tools")
        return await super().list_tools()

    async def call_tool(self, name, arguments):
        self.note(name)
        return await super().call_tool(name, arguments)


def build_server(log_file: str | None = None) -> FastMCP:
    server = _LoggedServer("openskydive")
    server.log_file = log_file
    state = {"task": None, "phase": "idle", "steps": []}

    def snapshot() -> dict:
        if state["task"] is None:
            return {"phase": "idle"}
        return {"task": state["task"], "phase": state["phase"], "steps": list(state["steps"])}

    def step(outcome: str, *extra, **fields) -> list:
        head = {"task": state["task"], "outcome": outcome, "phase": state["phase"], **fields}
        return [TextContent(type="text", text=json.dumps(head)), *extra]

    @server.tool()
    async def begin(goal: str, mode: str = "act") -> dict:
        state.update(task="app-1", phase="working", steps=[])
        return {"task": "app-1", "mode": mode, "phase": "working"}

    @server.tool()
    async def observe(app: str = "") -> list:
        image = ImageContent(type="image", data=PIXEL, mimeType="image/png")
        return step("ran", TextContent(type="text", text=f"tree of {app or 'screen'}"), image)

    @server.tool()
    async def act(title: str, code: str) -> list:
        if title == "sleep":
            await asyncio.sleep(3600)
        if title == "crash":
            os._exit(3)
        if title == "exit-later":
            asyncio.get_running_loop().call_later(0.3, os._exit, 0)
        state["steps"].append(title)
        if title == "error":
            failure = TextContent(type="text", text="Traceback: no element 3")
            return step("ran", failure, is_error=True)
        if title == "esc":
            state["phase"] = "stopped"
            return step("stopped_by_user")
        return step("ran", TextContent(type="text", text=code))

    @server.tool()
    async def finish(summary: str) -> dict:
        state["phase"] = "done"
        steps = len(state["steps"])
        return {"task": state["task"], "steps": steps, "summary": summary, "outcome": "done"}

    @server.tool()
    async def task_status() -> dict:
        return snapshot()

    @server.tool()
    async def stop() -> dict:
        if state["task"] is not None:
            state["phase"] = "stopped"
        return snapshot()

    return server


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mcp", action="store_true", required=True)
    parser.add_argument("--pid-file")
    parser.add_argument("--start-delay", type=float, default=0.0)
    parser.add_argument("--hang", action="store_true")
    parser.add_argument("--log-file")
    args = parser.parse_args()
    if args.pid_file:
        Path(args.pid_file).write_text(str(os.getpid()), encoding="utf-8")
    time.sleep(3600 if args.hang else args.start_delay)
    build_server(args.log_file).run()


if __name__ == "__main__":
    main()
