import re

from PyQt6.QtCore import QDateTime, Qt
from PyQt6.QtGui import (QBrush, QColor, QLinearGradient, QPainter, QPen)
from PyQt6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox,
                             QDateTimeEdit, QDialog, QHBoxLayout, QLabel,
                             QLineEdit, QListWidget, QListWidgetItem,
                             QPushButton, QSpinBox, QVBoxLayout)

from todo_app.core.timeparse import parse_natural_time
from todo_app.services.theme import css_color, palette


def _contrast_text(color: QColor) -> str:
    return "#202020" if color.lightness() > 140 else "#FFFFFF"


def _luminance(color: QColor) -> float:
    return 0.299 * color.red() + 0.587 * color.green() + 0.114 * color.blue()


def _ensure_readable(fg: QColor, bg: QColor) -> QColor:
    """前景与背景亮度过于接近时，换成黑/白保证可读（防止自定义字体色看不清）。"""
    if abs(_luminance(fg) - _luminance(bg)) >= 70:
        return QColor(fg)
    return QColor("#FFFFFF") if _luminance(bg) < 140 else QColor("#1A1A1A")


class InputDialog(QDialog):
    """主题化文本输入框：替代系统 QInputDialog，避免黑字/小输入框/风格不统一。"""

    def __init__(self, parent=None, title="", label="", text="",
                 colors=None, font_size=14):
        super().__init__(parent)
        base = dict(colors or palette("dark"))
        base["text"] = _ensure_readable(base["text"], base["bg"])
        self.colors = base
        c = self.colors
        edit_text = _ensure_readable(c["text"], c["menu_bg"]).name()
        self._drag_pos = None
        self.setWindowTitle(title)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.Dialog
            | Qt.WindowType.WindowStaysOnTopHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setMinimumWidth(400)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 18, 18, 16)
        layout.setSpacing(12)

        lab = QLabel(label)
        lab.setStyleSheet(
            f"color: {c['text'].name()}; font-size: {max(13, font_size)}px;"
        )
        layout.addWidget(lab)

        self.edit = QLineEdit(text)
        self.edit.setMinimumHeight(44)
        self.edit.setStyleSheet(
            f"QLineEdit {{ background: {c['menu_bg'].name()}; color: {edit_text};"
            f" border: 1px solid {c['border'].name()}; border-radius: 8px;"
            f" padding: 8px 12px; font-size: {max(15, font_size + 1)}px;"
            f" selection-background-color: {css_color(c['card_selected'])}; }}"
            f"QLineEdit:focus {{ border: 1px solid {c['accent'].name()}; }}"
        )
        layout.addWidget(self.edit)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        cancel_btn = QPushButton("取消")
        ok_btn = QPushButton("确定")
        base_btn = (
            f"QPushButton {{ border-radius: 6px; padding: 7px 20px;"
            f" font-size: {max(12, font_size - 1)}px; }}"
        )
        cancel_btn.setStyleSheet(
            base_btn
            + f"QPushButton {{ background: {c['menu_bg'].name()}; color: {c['text'].name()};"
            f" border: 1px solid {c['border'].name()}; }}"
            f"QPushButton:hover {{ border: 1px solid {c['accent'].name()}; }}"
        )
        ok_btn.setStyleSheet(
            base_btn
            + f"QPushButton {{ background: {c['accent'].name()};"
            f" color: {_contrast_text(c['accent'])}; border: none; }}"
            "QPushButton:hover { opacity: 0.9; }"
        )
        cancel_btn.clicked.connect(self.reject)
        ok_btn.clicked.connect(self.accept)
        btn_row.addWidget(cancel_btn)
        btn_row.addWidget(ok_btn)
        layout.addLayout(btn_row)

        self.edit.returnPressed.connect(self.accept)
        self.edit.setFocus()
        self.edit.selectAll()

    @staticmethod
    def get_text(parent, title, label, text="", colors=None, font_size=14):
        dlg = InputDialog(parent, title, label, text, colors, font_size)
        accepted = dlg.exec() == QDialog.DialogCode.Accepted
        return dlg.edit.text(), accepted

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = self.rect().adjusted(1, 1, -1, -1)
        bg = self.colors["bg"]
        top = QColor(bg).lighter(118) if bg.lightness() < 128 else QColor(bg).darker(104)
        grad = QLinearGradient(rect.topLeft(), rect.bottomLeft())
        grad.setColorAt(0, top)
        grad.setColorAt(1, bg)
        painter.setBrush(QBrush(grad))
        painter.setPen(QPen(self.colors["border"], 1))
        painter.drawRoundedRect(rect, 12, 12)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()

    def mouseMoveEvent(self, event):
        if self._drag_pos is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_pos)
            event.accept()

    def mouseReleaseEvent(self, event):
        self._drag_pos = None

REPEAT_OPTIONS = [
    ("none", "不重复"),
    ("daily", "每天"),
    ("weekdays", "工作日"),
    ("weekly", "每周"),
    ("monthly", "每月"),
    ("yearly", "每年"),
]


class TodoDialog(QDialog):
    def __init__(self, parent=None, bg_alpha=230, edit_mode=False,
                 old_text="", old_time=None, repeat_type="none",
                 repeat_interval=1, repeat_until="", subtasks=None):
        super().__init__(parent)
        self.bg_alpha = bg_alpha
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.Dialog
            | Qt.WindowType.WindowStaysOnTopHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setMinimumSize(340, 400)

        self.main_layout = QVBoxLayout(self)
        self.main_layout.setContentsMargins(20, 20, 20, 20)
        self.main_layout.setSpacing(10)

        self.input_edit = QLineEdit()
        self.input_edit.setPlaceholderText("要做什么？(支持: #标签 明天下午3点开会)")
        self.input_edit.setText(old_text)
        self.input_edit.setStyleSheet(
            "QLineEdit { background: rgba(50,50,50,200); color: #FFF; "
            "border: 1px solid #555; border-radius: 6px; padding: 8px; font-size: 13px; }"
        )
        self.main_layout.addWidget(self.input_edit)

        self.date_time_edit = QDateTimeEdit()
        if old_time:
            self.date_time_edit.setDateTime(QDateTime(old_time))
        else:
            self.date_time_edit.setDateTime(QDateTime.currentDateTime().addSecs(3600))
        self.date_time_edit.setCalendarPopup(True)
        self.date_time_edit.setDisplayFormat("yyyy-MM-dd HH:mm")
        self.date_time_edit.setStyleSheet(
            "QDateTimeEdit { background: rgba(50,50,50,200); color: #FFF; "
            "border: 1px solid #555; border-radius: 6px; padding: 8px; }"
        )
        self.main_layout.addWidget(self.date_time_edit)

        # ---- 重复规则 ----
        repeat_row = QHBoxLayout()
        repeat_row.addWidget(QLabel("重复"))
        self.repeat_combo = QComboBox()
        for value, label in REPEAT_OPTIONS:
            self.repeat_combo.addItem(label, value)
        idx = self.repeat_combo.findData(repeat_type)
        self.repeat_combo.setCurrentIndex(idx if idx >= 0 else 0)
        repeat_row.addWidget(self.repeat_combo)
        self.interval_spin = QSpinBox()
        self.interval_spin.setRange(1, 365)
        self.interval_spin.setValue(max(1, int(repeat_interval or 1)))
        repeat_row.addWidget(self.interval_spin)
        repeat_row.addWidget(QLabel("次"))
        self.until_check = QCheckBox("截止")
        self.until_edit = QDateTimeEdit()
        self.until_edit.setDisplayFormat("yyyy-MM-dd HH:mm")
        self.until_edit.setCalendarPopup(True)
        if repeat_until:
            try:
                self.until_edit.setDateTime(QDateTime.fromString(repeat_until, "yyyy-MM-dd HH:mm"))
                self.until_check.setChecked(True)
            except Exception:
                pass
        self.until_edit.setEnabled(self.until_check.isChecked())
        self.until_check.toggled.connect(self.until_edit.setEnabled)
        repeat_row.addWidget(self.until_check)
        repeat_row.addWidget(self.until_edit)
        repeat_row.addStretch()
        self.main_layout.addLayout(repeat_row)

        for w in (self.repeat_combo, self.interval_spin, self.until_edit):
            w.setStyleSheet(
                "QComboBox, QSpinBox, QDateTimeEdit { background: rgba(50,50,50,200); "
                "color: #FFF; border: 1px solid #555; border-radius: 4px; padding: 4px; }"
            )
        self.until_check.setStyleSheet("color: #CCC;")

        # ---- 子任务编辑 ----
        self.main_layout.addWidget(QLabel("子任务"))
        self.subtask_list = QListWidget()
        self.subtask_list.setStyleSheet(
            "QListWidget { background: rgba(40,40,40,200); color: #FFF; "
            "border: 1px solid #555; border-radius: 6px; padding: 4px; }"
        )
        self.subtask_list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.subtask_list.itemDoubleClicked.connect(self._rename_subtask)
        self.main_layout.addWidget(self.subtask_list, 1)
        for s in (subtasks or []):
            item = QListWidgetItem(s.get("text", ""))
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if s.get("is_done") else Qt.CheckState.Unchecked)
            item.setData(Qt.ItemDataRole.UserRole, s.get("id"))
            self.subtask_list.addItem(item)

        sub_btn_row = QHBoxLayout()
        add_btn = QPushButton("添加子任务")
        add_btn.clicked.connect(self._add_subtask)
        del_btn = QPushButton("删除选中")
        del_btn.clicked.connect(self._del_subtask)
        for b in (add_btn, del_btn):
            b.setStyleSheet(
                "QPushButton { background: #444; color: #FFF; border: none; "
                "border-radius: 4px; padding: 4px 10px; } QPushButton:hover { background: #555; }"
            )
        sub_btn_row.addWidget(add_btn)
        sub_btn_row.addWidget(del_btn)
        sub_btn_row.addStretch()
        self.main_layout.addLayout(sub_btn_row)

        if not edit_mode:
            self.parse_btn = QPushButton("✨ 智能识别时间")
            self.parse_btn.setStyleSheet(
                "color: #FFD700; background: transparent; border: none; text-align: left;"
            )
            self.parse_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            self.parse_btn.clicked.connect(self.auto_parse)
            self.main_layout.addWidget(self.parse_btn)

        btn_layout = QHBoxLayout()
        cancel_btn = QPushButton("取消")
        cancel_btn.clicked.connect(self.reject)
        ok_btn = QPushButton("保存")
        ok_btn.clicked.connect(self.accept)
        btn_style = (
            "QPushButton { background: #444; color: #FFF; border: none; "
            "border-radius: 4px; padding: 6px 18px; } QPushButton:hover { background: #555; }"
        )
        cancel_btn.setStyleSheet(btn_style)
        ok_btn.setStyleSheet(btn_style.replace("#444", "#FFD700").replace("#FFF", "#222"))
        btn_layout.addStretch()
        btn_layout.addWidget(cancel_btn)
        btn_layout.addWidget(ok_btn)
        self.main_layout.addLayout(btn_layout)

        self.input_edit.returnPressed.connect(self.accept)
        self.input_edit.setFocus()

    # ---- 子任务操作 ----
    def _parent_colors(self):
        parent = self.parent()
        manager = getattr(parent, "theme_mgr", None)
        if manager is not None:
            return manager.colors()
        return getattr(parent, "colors", None)

    def _add_subtask(self):
        text, ok = InputDialog.get_text(
            self, "添加子任务", "子任务内容：", colors=self._parent_colors()
        )
        if ok and text.strip():
            item = QListWidgetItem(text.strip())
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Unchecked)
            item.setData(Qt.ItemDataRole.UserRole, None)
            self.subtask_list.addItem(item)

    def _del_subtask(self):
        row = self.subtask_list.currentRow()
        if row >= 0:
            self.subtask_list.takeItem(row)

    def _rename_subtask(self, item):
        text, ok = InputDialog.get_text(
            self, "重命名子任务", "内容：", text=item.text(), colors=self._parent_colors()
        )
        if ok and text.strip():
            item.setText(text.strip())

    def auto_parse(self):
        text = self.input_edit.text()
        if not text:
            return
        clean_text, dt = parse_natural_time(text)
        self.input_edit.setText(clean_text)
        self.date_time_edit.setDateTime(QDateTime(dt))

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        base = QColor(30, 30, 30)
        base.setAlpha(self.bg_alpha + 25 if self.bg_alpha < 230 else 235)
        painter.setBrush(QBrush(base))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawRoundedRect(self.rect(), 10, 10)

    def get_data(self):
        text = self.input_edit.text().strip()
        tag = ""
        tag_match = re.search(r"#(\S+)", text)
        if tag_match:
            tag = tag_match.group(1)
            text = text.replace(tag_match.group(0), "").strip()
        time_str = self.date_time_edit.dateTime().toString("yyyy-MM-dd HH:mm")
        repeat_type = self.repeat_combo.currentData() or "none"
        repeat_interval = self.interval_spin.value()
        repeat_until = (self.until_edit.dateTime().toString("yyyy-MM-dd HH:mm")
                        if self.until_check.isChecked() else "")
        subtasks = []
        for i in range(self.subtask_list.count()):
            it = self.subtask_list.item(i)
            subtasks.append({
                "id": it.data(Qt.ItemDataRole.UserRole),
                "text": it.text(),
                "done": it.checkState() == Qt.CheckState.Checked,
            })
        return text, time_str, tag, repeat_type, repeat_interval, repeat_until, subtasks
