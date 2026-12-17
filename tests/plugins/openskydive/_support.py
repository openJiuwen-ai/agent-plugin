# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""openskydive 测试的公共工具：按路径加载 tool 模块，统计子进程（不依赖 psutil）。"""

from __future__ import annotations

import importlib.util
import queue
import subprocess
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[2]
TOOL_PATH = REPO_ROOT / "plugins" / "openskydive" / "tools" / "openskydive_tool.py"
FAKE_SERVER = HERE / "fake_openskydive_server.py"


def load_module(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _windows_table() -> dict[int, int]:
    import ctypes
    from ctypes import wintypes

    class Entry(ctypes.Structure):
        _fields_ = [
            ("dwSize", wintypes.DWORD),
            ("cntUsage", wintypes.DWORD),
            ("th32ProcessID", wintypes.DWORD),
            ("th32DefaultHeapID", ctypes.c_size_t),
            ("th32ModuleID", wintypes.DWORD),
            ("cntThreads", wintypes.DWORD),
            ("th32ParentProcessID", wintypes.DWORD),
            ("pcPriClassBase", ctypes.c_long),
            ("dwFlags", wintypes.DWORD),
            ("szExeFile", ctypes.c_wchar * 260),
        ]

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    snapshot = kernel32.CreateToolhelp32Snapshot(0x2, 0)
    table = {}
    entry = Entry()
    entry.dwSize = ctypes.sizeof(Entry)
    try:
        ok = kernel32.Process32FirstW(snapshot, ctypes.byref(entry))
        while ok:
            table[entry.th32ProcessID] = entry.th32ParentProcessID
            ok = kernel32.Process32NextW(snapshot, ctypes.byref(entry))
    finally:
        kernel32.CloseHandle(snapshot)
    return table


def parse_ps(text: str, exclude: int) -> dict[int, int]:
    """解析 ``ps -A -o pid=,ppid=,stat=``：跳过僵尸进程与 ps 自身（exclude）。"""
    table = {}
    for line in text.splitlines():
        parts = line.split()
        if len(parts) >= 3 and not parts[2].startswith("Z") and int(parts[0]) != exclude:
            table[int(parts[0])] = int(parts[1])
    return table


def process_table() -> dict[int, int]:
    """当前所有进程的 {pid: ppid}；POSIX 下不含僵尸进程和用于统计的 ps 进程。"""
    if sys.platform == "win32":
        return _windows_table()
    command = ["ps", "-A", "-o", "pid=,ppid=,stat="]
    with subprocess.Popen(command, stdout=subprocess.PIPE, text=True) as proc:
        out, _ = proc.communicate(timeout=30)
    return parse_ps(out, proc.pid)


def children(root: int) -> set[int]:
    """root 的全部后代进程 PID（递归）。"""
    table = process_table()
    found, frontier = set(), {root}
    while frontier:
        frontier = {pid for pid, parent in table.items() if parent in frontier and pid not in found}
        found |= frontier
    return found


def alive(pid: int) -> bool:
    return pid in process_table()


def wait_until(condition, timeout: float = 15.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.1)
    return condition()


async def wait_async(condition, timeout: float = 15.0) -> bool:
    """事件循环内使用的 wait_until，不阻塞循环。"""
    import asyncio

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if condition():
            return True
        await asyncio.sleep(0.1)
    return condition()


def read_marker(stream, markers: tuple[str, ...], timeout: float = 60.0) -> str | None:
    """在 timeout 秒内读取 stream，直到某行等于 markers 之一；超时返回 None。"""
    lines: queue.Queue = queue.Queue()

    def pump() -> None:
        for line in iter(stream.readline, ""):
            lines.put(line.strip())
        lines.put(None)

    threading.Thread(target=pump, daemon=True).start()
    deadline = time.monotonic() + timeout
    while (left := deadline - time.monotonic()) > 0:
        try:
            line = lines.get(timeout=left)
        except queue.Empty:
            return None
        if line is None or line in markers:
            return line
    return None
