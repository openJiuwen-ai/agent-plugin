#!/usr/bin/env python3
"""bee_pet_tool.py — 桌面宠物小蜜蜂 tool（启动/停止独立 GUI 进程）

通过 subprocess 拉起 / 停止独立 GUI 进程（scripts/bee.py），
用 PID 文件管理避免多实例；action ∈ {start, stop, status}。
"""
import os
import subprocess
import sys
import tempfile
import time

from openjiuwen.core.foundation.tool import Tool, ToolCard

PID_FILE = os.path.join(tempfile.gettempdir(), "bee_pet.pid")


def _bee_script() -> str:
    return os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "..", "scripts", "bee.py"
    )


def _read_pid():
    try:
        with open(PID_FILE, "r", encoding="utf-8") as f:
            return int(f.read().strip())
    except (OSError, ValueError):
        return None


def _pid_alive(pid) -> bool:
    if not pid:
        return False
    try:
        proc = subprocess.run(
            ["tasklist", "/FI", f"PID eq {pid}", "/NH", "/FO", "CSV"],
            capture_output=True,
            text=True,
            errors="replace",
        )
        return f'"{pid}"' in proc.stdout or str(pid) in proc.stdout
    except Exception:
        return False


class BeePet(Tool):
    """启动 / 停止桌面宠物小蜜蜂独立 GUI 进程。"""

    def __init__(self) -> None:
        super().__init__(
            ToolCard(
                id="bee_pet",
                name="bee_pet",
                description=(
                    "启动/停止桌面宠物小蜜蜂（独立 GUI 进程）。"
                    "action=start 启动蜜蜂，action=stop 停止蜜蜂，action=status 查询运行状态。"
                ),
                input_params={
                    "type": "object",
                    "properties": {
                        "action": {
                            "type": "string",
                            "enum": ["start", "stop", "status"],
                            "description": "操作类型：start 启动蜜蜂，stop 停止蜜蜂，status 查询状态",
                        },
                    },
                    "required": ["action"],
                },
            )
        )

    async def invoke(self, inputs, **kwargs):
        if not isinstance(inputs, dict):
            return {"success": False, "error": "入参必须是 JSON 对象"}
        action = inputs.get("action")
        if action not in ("start", "stop", "status"):
            return {"success": False, "error": "参数 action 必填，取值 start/stop/status"}

        script = _bee_script()
        if not os.path.isfile(script):
            return {"success": False, "error": f"bee.py 脚本不存在: {script}"}

        try:
            if action == "start":
                return self._start(script)
            if action == "stop":
                return self._stop()
            return self._status()
        except Exception as exc:  # noqa: BLE001 - fail-open
            return {"success": False, "error": f"操作失败: {exc}"}

    @staticmethod
    def _start(script):
        pid = _read_pid()
        if pid and _pid_alive(pid):
            return {"success": True, "message": "蜜蜂已在运行", "running": True, "pid": pid}
        try:
            proc = subprocess.Popen(
                [sys.executable, script],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
        except Exception as exc:
            return {"success": False, "error": f"启动 GUI 进程失败: {exc}"}

        # 探活：等待后 poll，检测子进程是否启动后立即退出（如缺 PySide6/PyQt6）
        time.sleep(0.8)
        retcode = proc.poll()
        if retcode is not None:
            if os.path.exists(PID_FILE):
                try:
                    os.remove(PID_FILE)
                except OSError:
                    pass
            return {
                "success": False,
                "error": "GUI 进程启动后立即退出，可能缺少 PySide6/PyQt6（pip install PySide6）",
                "exit_code": retcode,
            }

        try:
            with open(PID_FILE, "w", encoding="utf-8") as f:
                f.write(str(proc.pid))
        except OSError as exc:
            return {"success": False, "error": f"写入 PID 文件失败: {exc}"}
        return {"success": True, "message": "蜜蜂已启动", "running": True, "pid": proc.pid}

    @staticmethod
    def _stop():
        pid = _read_pid()
        if not pid or not _pid_alive(pid):
            if os.path.exists(PID_FILE):
                try:
                    os.remove(PID_FILE)
                except OSError:
                    pass
            return {"success": True, "message": "蜜蜂未在运行", "running": False}
        try:
            subprocess.run(
                ["taskkill", "/PID", str(pid), "/T", "/F"],
                capture_output=True,
                text=True,
                errors="replace",
            )
        except Exception as exc:
            return {"success": False, "error": f"停止进程失败: {exc}"}
        try:
            os.remove(PID_FILE)
        except OSError:
            pass
        return {"success": True, "message": "蜜蜂已停止", "running": False}

    @staticmethod
    def _status():
        pid = _read_pid()
        running = bool(pid and _pid_alive(pid))
        return {"success": True, "running": running, "pid": pid if running else None}

    async def stream(self, inputs, **kwargs):
        yield await self.invoke(inputs, **kwargs)
