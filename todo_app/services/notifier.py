import logging
import os
import sys

from PyQt6.QtWidgets import QSystemTrayIcon

from todo_app.config import APP_DISPLAY_NAME, BASE_DIR

logger = logging.getLogger(__name__)

try:
    from winotify import Notification
    HAS_WINOTIFY = True
except Exception:  # pragma: no cover - 依赖缺失时走回退
    HAS_WINOTIFY = False
    Notification = None


def _ensure_powershell_on_path() -> None:
    """winotify 通过 PowerShell 发通知；打包后 PATH 可能不含 PowerShell 目录，
    导致 Popen 找不到 powershell.exe。这里补上，避免原生通知静默失败。"""
    root = os.environ.get("SystemRoot") or r"C:\Windows"
    ps_dir = os.path.join(root, "System32", "WindowsPowerShell", "v1.0")
    if not os.path.isdir(ps_dir):
        return
    path = os.environ.get("PATH", "")
    if ps_dir.lower() not in path.lower():
        os.environ["PATH"] = ps_dir + os.pathsep + path


class Notifier:
    """优先使用 winotify 系统原生通知，失败/缺失时回退到托盘气泡。"""

    def __init__(self, tray=None):
        self.tray = tray
        if HAS_WINOTIFY:
            _ensure_powershell_on_path()

    def _launch_cmd(self) -> str:
        if getattr(sys, "frozen", False):
            return f'"{sys.executable}"'
        python_dir = os.path.dirname(sys.executable)
        pythonw = os.path.join(python_dir, "pythonw.exe")
        runner = pythonw if os.path.exists(pythonw) else sys.executable
        return f'"{runner}" "{BASE_DIR / "app.py"}"'

    def notify(self, task: dict) -> None:
        text = str(task.get("text", ""))
        if HAS_WINOTIFY:
            try:
                notice = Notification(
                    app_id=APP_DISPLAY_NAME,
                    title="待办到期提醒",
                    msg=text,
                    duration="long",
                )
                notice.add_actions("打开待办", launch=self._launch_cmd())
                notice.show()
                logger.info("winotify 通知已发送: %s", text)
                return
            except Exception:
                logger.exception("winotify 通知失败，回退到托盘气泡")
        if self.tray is not None:
            self.tray.showMessage(
                "待办到期提醒", text,
                QSystemTrayIcon.MessageIcon.Information, 5000,
            )
