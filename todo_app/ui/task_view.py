import datetime

from PyQt6.QtCore import QPoint, QRect, Qt
from PyQt6.QtGui import QBrush, QColor, QDrag, QPainter, QPen, QPixmap
from PyQt6.QtWidgets import (QAbstractItemView, QListView, QStyle,
                             QStyledItemDelegate)

from todo_app.core.models import TaskModel


def _countdown(remind_time_str: str, is_done: bool):
    if not remind_time_str or is_done:
        return None, None
    try:
        remind_time = datetime.datetime.strptime(remind_time_str, "%Y-%m-%d %H:%M")
    except ValueError:
        return None, None
    now = datetime.datetime.now()
    diff = remind_time - now
    if diff.total_seconds() <= 0:
        return "已到期", QColor(255, 77, 79)
    if diff.days > 0:
        return f"还有 {diff.days} 天", QColor(250, 173, 20)
    if diff.seconds >= 3600:
        return f"还有 {diff.seconds // 3600} 小时", QColor(255, 122, 69)
    return f"还有 {diff.seconds // 60} 分钟", QColor(255, 77, 79)


class TaskDelegate(QStyledItemDelegate):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.colors = {}
        self.font_size = 14
        self.animator = None

    def set_style(self, colors: dict, font_size: int) -> None:
        self.colors = colors
        self.font_size = font_size

    def sizeHint(self, option, index):
        size = super().sizeHint(option, index)
        base = max(38, self.font_size + 22)
        if self.animator is not None:
            task_id = index.data(TaskModel.IdRole)
            if task_id is not None and self.animator.kind(task_id) == "remove":
                e = self.animator.eased(task_id) or 0.0
                base = int(base * (1.0 - e))
        size.setHeight(max(0, base))
        return size

    def paint(self, painter: QPainter, option, index):
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        colors = self.colors
        fs = self.font_size

        kind = index.data(TaskModel.KindRole) or "task"
        depth = int(index.data(TaskModel.DepthRole) or 0)
        is_task = kind == "task"

        rect = option.rect.adjusted(4, 3, -4, -3)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        card = colors.get("card_selected") if selected else (
            colors.get("hover") if hovered else colors.get("card")
        )
        painter.setPen(Qt.PenStyle.NoPen)
        if card is not None:
            painter.setBrush(QBrush(card))
            painter.drawRoundedRect(rect, 6, 6)

        done = bool(index.data(TaskModel.DoneRole))
        # ---- 行动画：透明度 / 位移 / 勾选颜色渐变 ----
        if self.animator is not None:
            task_id = index.data(TaskModel.IdRole)
            if task_id is not None:
                anim_kind = self.animator.kind(task_id)
                e = self.animator.eased(task_id)
                if e is not None:
                    if anim_kind == "insert":
                        painter.setOpacity(e)
                        painter.translate(0, (1.0 - e) * 8)
                    elif anim_kind == "remove":
                        painter.setOpacity(1.0 - e)
                    elif anim_kind == "check":
                        start_c = colors.get("text") if done else colors.get("done")
                        end_c = colors.get("done") if done else colors.get("text")
                        colors = dict(colors)
                        lerp = QColor(
                            int(start_c.red() + (end_c.red() - start_c.red()) * e),
                            int(start_c.green() + (end_c.green() - start_c.green()) * e),
                            int(start_c.blue() + (end_c.blue() - start_c.blue()) * e),
                        )
                        colors["done"] = lerp
                        colors["text"] = lerp
        center_y = rect.center().y()
        indent = 18
        left = rect.left() + 6 + depth * indent

        # 展开箭头（仅顶层任务且含子任务）
        subtotal = int(index.data(TaskModel.SubtotalRole) or 0)
        if is_task and subtotal > 0:
            expanded = bool(index.data(TaskModel.ExpandedRole))
            painter.save()
            af = painter.font()
            af.setPointSize(max(8, fs - 4))
            painter.setFont(af)
            painter.setPen(colors.get("sub", QColor(150, 150, 150)))
            painter.drawText(
                QRect(left, rect.top(), 14, rect.height()),
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignHCenter,
                "▼" if expanded else "▶",
            )
            painter.restore()
            left += 16

        accent = colors.get("accent", QColor(255, 215, 0))
        sub_c = colors.get("sub", QColor(150, 150, 150))
        circle = QRect(left, center_y - fs // 2 - 1, fs + 2, fs + 2)
        circle_pen = accent if done else (sub_c if is_task else QColor(180, 180, 180))
        painter.setPen(QPen(circle_pen, 1.5))
        painter.setBrush(QBrush(accent) if done else Qt.BrushStyle.NoBrush)
        painter.drawEllipse(circle)

        font = painter.font()
        font.setPointSize(max(9, fs - 1))
        font.setStrikeOut(done)
        painter.setFont(font)
        painter.setPen(colors.get("done") if done else colors.get("text"))

        tag = index.data(TaskModel.TagRole) or ""
        time_text = index.data(TaskModel.TimeRole) or ""
        cd_text, cd_color = _countdown(time_text, done) if is_task else (None, None)
        repeat_type = (index.data(TaskModel.RepeatRole) or "none") if is_task else "none"
        right_parts = []
        if is_task and repeat_type and repeat_type != "none":
            right_parts.append(("↻", accent))
        if tag:
            right_parts.append((f"[{tag}]", colors.get("tag")))
        if cd_text:
            right_parts.append((cd_text, cd_color))

        fm = painter.fontMetrics()
        right_width = 0
        for t, _ in right_parts:
            right_width += fm.horizontalAdvance(t) + 8
        right_width = max(0, right_width - 8)

        # 进度胶囊（仅顶层任务含子任务）
        cap_w = 0
        cap_x = rect.right()
        if is_task and subtotal > 0:
            subdone = int(index.data(TaskModel.SubdoneRole) or 0)
            cap_text = f"{subdone}/{subtotal}"
            cap_w = fm.horizontalAdvance(cap_text) + 14
            cap_h = fs + 4
            cap_x = rect.right() - 10 - right_width - cap_w
            if right_width > 0:
                cap_x -= 8
            cap_rect = QRect(cap_x, center_y - cap_h // 2, cap_w, cap_h)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QBrush(colors.get("hover", QColor(60, 60, 60))))
            painter.drawRoundedRect(cap_rect, cap_h // 2, cap_h // 2)
            painter.setPen(accent if (subdone == subtotal and subtotal > 0) else colors.get("text"))
            painter.drawText(
                cap_rect,
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignHCenter,
                cap_text,
            )

        reserved_right = right_width + (cap_w + 8 if cap_w else 0) + 12
        text_rect = QRect(
            circle.right() + 10,
            rect.top(),
            max(20, rect.width() - (circle.right() + 10 - rect.left()) - reserved_right),
            rect.height(),
        )
        text = fm.elidedText(
            str(index.data(Qt.ItemDataRole.DisplayRole)),
            Qt.TextElideMode.ElideRight,
            text_rect.width(),
        )
        painter.drawText(
            text_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, text
        )

        x = rect.right() - 10
        for t, c in reversed(right_parts):
            w = fm.horizontalAdvance(t)
            if c is not None:
                painter.setPen(c)
            painter.drawText(
                QRect(x - w, rect.top(), w, rect.height()),
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
                t,
            )
            x -= w + 8
        painter.restore()


class TaskListView(QListView):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(True)
        self.setDragDropOverwriteMode(False)
        self.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setAutoScroll(True)
        self.setSpacing(2)
        self.setUniformItemSizes(False)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)

    def startDrag(self, supportedActions):
        index = self.currentIndex()
        if not index.isValid():
            return
        drag = QDrag(self)
        drag.setMimeData(self.model().mimeData(self.selectedIndexes()))
        rect = self.visualRect(index)
        if rect.isValid():
            pix = self.viewport().grab(
                QRect(rect.x(), rect.y(), rect.width(), rect.height())
            )
            drag.setPixmap(pix)
            drag.setHotSpot(QPoint(rect.width() // 2, rect.height() // 2))
        drag.exec(supportedActions)
