import time

from PyQt6.QtCore import QObject, QTimer, pyqtSignal


def ease_out_cubic(p: float) -> float:
    p = min(1.0, max(0.0, p))
    return 1.0 - (1.0 - p) ** 3


class RowAnimator(QObject):
    """按 task_id 维护行级动画进度，驱动委托重绘。

    支持三种动画：
      - insert: 透明度 0→1 + 轻微上移
      - remove: 高度收缩 + 淡出，结束后由外部真正删除行
      - check:  勾选颜色在 text/done 之间渐变
    """

    progressChanged = pyqtSignal()
    finished = pyqtSignal(int, str)  # task_id, kind

    def __init__(self, parent=None):
        super().__init__(parent)
        self._anims: dict[int, dict] = {}
        self._timer = QTimer(self)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._tick)

    def _now(self) -> float:
        return time.monotonic() * 1000.0

    def play(self, task_id: int, kind: str, duration: int = 220) -> None:
        self._anims[task_id] = {"kind": kind, "start": self._now(), "duration": duration}
        if not self._timer.isActive():
            self._timer.start()

    def cancel(self, task_id: int) -> None:
        self._anims.pop(task_id, None)

    def progress(self, task_id: int) -> float | None:
        anim = self._anims.get(task_id)
        if not anim:
            return None
        p = (self._now() - anim["start"]) / anim["duration"]
        return min(1.0, max(0.0, p))

    def eased(self, task_id: int) -> float | None:
        p = self.progress(task_id)
        return ease_out_cubic(p) if p is not None else None

    def kind(self, task_id: int) -> str | None:
        anim = self._anims.get(task_id)
        return anim["kind"] if anim else None

    def _tick(self) -> None:
        now = self._now()
        done = [
            (tid, anim["kind"])
            for tid, anim in self._anims.items()
            if now - anim["start"] >= anim["duration"]
        ]
        for tid, kind in done:
            self._anims.pop(tid, None)
            self.finished.emit(tid, kind)
        if not self._anims:
            self._timer.stop()
        self.progressChanged.emit()
