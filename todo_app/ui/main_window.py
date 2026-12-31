import datetime
import logging
import os
import sys
import winreg

from PyQt6.QtCore import (QDateTime, QPoint, QPropertyAnimation, QRect,
                          QRectF, QTimer, Qt, pyqtSignal)
from PyQt6.QtGui import (QAction, QBrush, QColor, QCursor, QFont, QIcon,
                         QPainter, QPainterPath, QPixmap)
from PyQt6.QtWidgets import (QApplication, QColorDialog, QComboBox, QFileDialog,
                             QFontDialog, QGraphicsDropShadowEffect, QHBoxLayout,
                             QLabel, QLineEdit, QMenu, QPushButton,
                             QSystemTrayIcon, QVBoxLayout, QWidget)

from todo_app.config import (APP_DISPLAY_NAME, BASE_DIR, SETTINGS_PATH, Settings,
                             app_icon_path)
from todo_app.core.models import TaskModel
from todo_app.core.proxy import TaskFilterProxy
from todo_app.services.notifier import Notifier
from todo_app.services.theme import (THEME_LABELS, ThemeManager,
                                     build_stylesheet, css_color, palette)
from todo_app.ui.animations import RowAnimator
from todo_app.ui.dialogs import InputDialog, TodoDialog
from todo_app.ui.task_view import TaskDelegate, TaskListView

try:
    import keyboard
    HAS_KEYBOARD = True
except ImportError:
    HAS_KEYBOARD = False

logger = logging.getLogger(__name__)

WEEKDAYS_CN = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]
OPACITY_LEVELS = [
    ("完全透明 (仅背景)", 0),
    ("100% (完全)", 255),
    ("95%", 242),
    ("85%", 216),
    ("75%", 190),
    ("65%", 165),
    ("55%", 140),
    ("45%", 115),
    ("35%", 90),
    ("25% (很透)", 64),
    ("15% (仅文字)", 38),
]
FONT_SIZES = [("小 (12px)", 12), ("中 (14px)", 14), ("大 (16px)", 16),
              ("特大 (18px)", 18), ("超大 (22px)", 22)]
TITLE_SIZES = [("跟随界面字号", 0), ("14px", 14), ("18px", 18),
               ("22px", 22), ("26px", 26), ("32px", 32)]
# 字体颜色预设：空字符串表示跟随当前主题
TEXT_COLOR_PRESETS = [
    ("跟随主题", ""),
    ("纯白", "#FFFFFF"),
    ("纯黑", "#000000"),
    ("浅灰", "#B0B0B0"),
    ("金黄", "#FFD700"),
    ("天蓝", "#4FC3F7"),
    ("薄荷绿", "#69F0AE"),
    ("樱花粉", "#FF8FB1"),
    ("暖橙", "#FFA726"),
]
# 背景色预设：空字符串表示跟随深浅色主题
BG_COLOR_PRESETS = [
    ("跟随主题", ""),
    ("深灰", "#141414"),
    ("纯黑", "#000000"),
    ("墨蓝", "#101C2C"),
    ("深绿", "#0F1F17"),
    ("雅褐", "#1F1814"),
    ("暖白", "#F3EFE6"),
    ("浅灰", "#EDEDED"),
]


class DesktopWidget(QWidget):
    hotkey_add_requested = pyqtSignal()
    hotkey_click_through_requested = pyqtSignal()

    def __init__(self, db):
        super().__init__()
        self.db = db
        self.settings = Settings(SETTINGS_PATH)
        self.theme_mgr = ThemeManager(self.settings["theme"], self)
        self.theme_mgr.themeChanged.connect(self.on_system_theme_changed)
        logger.info("主题初始化 mode=%s effective=%s", self.settings["theme"], self.theme_mgr.effective())
        self.model = TaskModel(db)
        self.proxy = TaskFilterProxy(self)
        self.proxy.setSourceModel(self.model)

        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.Tool)
        # 透明背景必须在窗口首次 show() 之前设置，否则真实窗口上 paintEvent 的
        # alpha 会被忽略，表现为“调透明度没反应”。
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.apply_window_flags()
        self._restore_geometry()

        self.anim = QPropertyAnimation(self, b"pos")
        self.anim.setDuration(300)
        self.is_hidden = False
        self._resizing = False
        self._resize_dir = None
        self.PADDING = 8

        self.save_timer = QTimer(self)
        self.save_timer.setSingleShot(True)
        self.save_timer.timeout.connect(self._do_save_config)

        self.search_timer = QTimer(self)
        self.search_timer.setSingleShot(True)
        self.search_timer.setInterval(150)
        self.search_timer.timeout.connect(self._apply_search)

        self.animator = RowAnimator(self)
        self.animator.progressChanged.connect(self._on_anim_progress)
        self.animator.finished.connect(self._on_anim_finished)

        self.setup_ui()
        self.apply_theme_stylesheet()
        self.setup_tray()
        self.notifier = Notifier(self.tray)
        self.refresh_tags()

        QTimer(self, timeout=self.tick, interval=30000).start()
        QTimer(self, timeout=self.update_current_date, interval=60000).start()
        QTimer(self, timeout=self.check_edge_hide, interval=300).start()
        self.update_current_date()

        if self.settings["auto_start"]:
            self.set_auto_start(True)

        if HAS_KEYBOARD:
            self.hotkey_add_requested.connect(self.global_hotkey_add)
            self.hotkey_click_through_requested.connect(self.toggle_click_through)
            try:
                keyboard.add_hotkey("ctrl+alt+n", lambda: self.hotkey_add_requested.emit())
                keyboard.add_hotkey("ctrl+alt+p", lambda: self.hotkey_click_through_requested.emit())
            except Exception:
                logger.warning("全局快捷键注册失败")

    # ---------- 初始化 ----------
    def _effective_theme(self) -> str:
        return self.theme_mgr.effective()

    def apply_theme_stylesheet(self) -> None:
        app = QApplication.instance()
        if app is not None:
            app.setStyleSheet(build_stylesheet(self.theme_mgr.colors()))

    def on_system_theme_changed(self, theme: str) -> None:
        logger.info("主题变化: %s", theme)
        self.rebuild_ui()

    def rebuild_ui(self) -> None:
        self._clear_layout(self.main_layout)
        self.setup_ui()
        self.apply_theme_stylesheet()
        self.refresh_tags()
        self.repaint()

    def _restore_geometry(self):
        screen_geo = QApplication.primaryScreen().availableGeometry()
        x = max(screen_geo.left(), min(int(self.settings["x"]), screen_geo.right() - 200))
        y = max(screen_geo.top(), min(int(self.settings["y"]), screen_geo.bottom() - 100))
        self.setGeometry(x, y, int(self.settings["w"]), int(self.settings["h"]))

    def apply_window_flags(self):
        flags = Qt.WindowType.FramelessWindowHint | Qt.WindowType.Tool
        if self.settings["stays_on_bottom"]:
            flags |= Qt.WindowType.WindowStaysOnBottomHint
        current_geo = self.geometry()
        self.setWindowFlags(flags)
        # setWindowFlags 会重建原生窗口，透明背景需在重新 show 前再次声明
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setGeometry(current_geo)
        self.show()
        self.update()

    def setup_ui(self):
        colors = self.theme_mgr.colors()
        custom_text = self.settings.get("text_color") or ""
        if custom_text:
            tc = QColor(custom_text)
            if tc.isValid():
                colors = dict(colors)
                colors["text"] = tc
        self.colors = colors
        text_color = colors["text"].name()
        sub_color = colors["sub"].name()
        fsize = int(self.settings["font_size"])

        if getattr(self, "main_layout", None) is None:
            self.main_layout = QVBoxLayout(self)
            self.main_layout.setContentsMargins(15, 15, 15, 15)

        header = QHBoxLayout()
        title_text = str(self.settings.get("title_text") or "Todo")
        title_size = int(self.settings.get("title_size") or 0) or (fsize + 6)
        title_family = str(self.settings.get("title_family") or "").strip()
        family_css = f' font-family: "{title_family}";' if title_family else ""
        self.title_label = QLabel(title_text)
        self.title_label.setStyleSheet(
            f"color: {text_color}; font-size: {title_size}px; font-weight: bold;{family_css}"
        )
        header.addWidget(self.title_label)
        header.addStretch()

        self.filter_combo = QComboBox()
        self.filter_combo.addItem("全部标签")
        self.filter_combo.currentIndexChanged.connect(self.filter_tasks)
        self.filter_combo.setStyleSheet(
            f"QComboBox {{ color: {text_color}; background: transparent; "
            f"border: none; font-size: {fsize - 1}px; }}"
        )
        header.addWidget(self.filter_combo)

        self.date_label = QLabel()
        self.date_label.setStyleSheet(
            f"color: {sub_color}; font-size: {fsize - 1}px; margin-right: 10px;"
        )
        header.addWidget(self.date_label)

        self.setting_btn = QPushButton("⚙")
        self.setting_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setting_btn.setStyleSheet(
            f"QPushButton {{ background: transparent; color: {sub_color}; "
            f"font-size: {fsize + 2}px; border: none; }} "
            f"QPushButton:hover {{ color: {text_color}; }}"
        )
        self.setting_btn.clicked.connect(self.show_settings_menu)
        header.addWidget(self.setting_btn)
        self.main_layout.addLayout(header)

        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("搜索 (Ctrl+F)")
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.setStyleSheet(
            f"QLineEdit {{ color: {text_color}; background: {colors['card'].name()}; "
            f"border: 1px solid {colors['border'].name()}; border-radius: 6px; "
            f"padding: 4px 8px; font-size: {fsize - 1}px; }}"
        )
        self.search_edit.textChanged.connect(lambda: self.search_timer.start())
        self.main_layout.addWidget(self.search_edit)

        self.view = TaskListView()
        self.delegate = TaskDelegate(self.view)
        self.delegate.set_style(colors, fsize)
        self.delegate.animator = self.animator
        self.view.setItemDelegate(self.delegate)
        self.view.setModel(self.proxy)
        accent = colors["accent"].name()
        self.view.setStyleSheet(
            "QListView { background: transparent; border: none; outline: none; }"
            f"QListView::item:drop-indicator {{ height: 2px; background: {accent}; border-radius: 1px; }}"
        )
        self.view.clicked.connect(self.on_row_clicked)
        self.view.doubleClicked.connect(self.on_row_double_clicked)
        self.view.customContextMenuRequested.connect(self.show_item_menu)
        self.view.viewport().installEventFilter(self)
        self.main_layout.addWidget(self.view)

        self.hint_label = QLabel("点击空白处添加 | 单击勾选 · 双击编辑 · 拖动排序")
        self.hint_label.setStyleSheet(f"color: {sub_color}; font-size: {fsize - 2}px;")
        self.hint_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.main_layout.addWidget(self.hint_label)

    # ---------- 事件/交互 ----------
    def keyPressEvent(self, event):
        if event.modifiers() == Qt.KeyboardModifier.ControlModifier and event.key() == Qt.Key.Key_F:
            self.search_edit.setFocus()
            self.search_edit.selectAll()
            return
        if event.key() == Qt.Key.Key_Escape and self.search_edit.hasFocus():
            self.search_edit.clear()
            self.view.setFocus()
            return
        super().keyPressEvent(event)

    def eventFilter(self, obj, event):
        if obj is self.view.viewport():
            if event.type() == event.Type.MouseButtonRelease:
                if event.button() == Qt.MouseButton.LeftButton:
                    if not self.view.indexAt(event.position().toPoint()).isValid():
                        self.add_new_todo()
                        return True
        return super().eventFilter(obj, event)

    def _to_source(self, proxy_index):
        return self.proxy.mapToSource(proxy_index)

    def on_row_clicked(self, proxy_index):
        src = self._to_source(proxy_index)
        if not src.isValid():
            return
        row = src.row()
        if self._try_toggle_expand(row, proxy_index):
            return
        if not 0 <= row < len(self.model.rows):
            return
        r = self.model.rows[row]
        self.model.set_done(row, not r.is_done)
        if self.settings.get("animations", True):
            self.animator.play(r.id, "check", 180)

    def on_row_double_clicked(self, proxy_index):
        src = self._to_source(proxy_index)
        if not src.isValid():
            return
        row = src.row()
        if not 0 <= row < len(self.model.rows):
            return
        r = self.model.rows[row]
        if r.kind == "task":
            self.edit_todo(r.id)
        else:
            text, ok = InputDialog.get_text(
                self, "重命名子任务", "内容：", text=r.text,
                colors=self.theme_mgr.colors(), font_size=int(self.settings["font_size"]),
            )
            if ok and text.strip():
                self.model.rename_subtask(row, text.strip())

    # ---------- 动画辅助 ----------
    def _on_anim_progress(self):
        view = getattr(self, "view", None)
        if view is not None:
            view.viewport().update()

    def _on_anim_finished(self, task_id, kind):
        if kind == "remove":
            row = self.model.row_for_own_id(task_id)
            if row >= 0:
                self.model.remove_row(row)
            self.refresh_tags()

    def request_remove(self, row):
        if not 0 <= row < len(self.model.rows):
            return
        own_id = self.model.rows[row].id
        if self.settings.get("animations", True):
            self.animator.play(own_id, "remove", 200)
        else:
            self.model.remove_row(row)
            self.refresh_tags()

    def _try_toggle_expand(self, row, proxy_index):
        if not 0 <= row < len(self.model.rows):
            return False
        r = self.model.rows[row]
        if r.kind != "task" or r.subtotal == 0:
            return False
        rect = self.view.visualRect(proxy_index)
        if not rect.isValid():
            return False
        pos = self.view.viewport().mapFromGlobal(QCursor.pos())
        # 与 delegate 保持一致：箭头位于行左侧 +6 起宽 16px
        arrow_left = rect.left() + 6
        if arrow_left <= pos.x() <= arrow_left + 16:
            self.model.toggle_expand(row)
            return True
        return False

    def add_new_todo(self):
        dialog = TodoDialog(self, bg_alpha=int(self.settings["bg_alpha"]))
        dialog.move(self.geometry().center() - dialog.rect().center())
        if dialog.exec():
            text, time_str, tag, rtype, rint, runtil, subs = dialog.get_data()
            if text:
                task_id = self.model.add_task(text, tag, time_str, rtype, rint, runtil)
                for s in subs:
                    if s["text"].strip():
                        self.model.add_subtask(task_id, s["text"].strip())
                        if s["done"]:
                            self.db.set_subtask_done(
                                self._last_subtask_id(task_id), True
                            )
                self.refresh_tags()
                if self.settings.get("animations", True):
                    self.animator.play(task_id, "insert", 220)

    def _last_subtask_id(self, task_id: int) -> int:
        subs = [s for s in self.db.fetch_all_subtasks() if s["task_id"] == task_id]
        return subs[-1]["id"] if subs else -1

    def edit_todo(self, task_id):
        row = self.model.row_for_id(task_id)
        if row < 0:
            return
        r = self.model.rows[row]
        cur_subs = [s for s in self.db.fetch_all_subtasks() if s["task_id"] == task_id]
        old_time = QDateTime.fromString(r.remind_time, "yyyy-MM-dd HH:mm") if r.remind_time else None
        dialog = TodoDialog(
            self, bg_alpha=int(self.settings["bg_alpha"]), edit_mode=True,
            old_text=r.text, old_time=old_time,
            repeat_type=r.repeat_type, repeat_interval=r.repeat_interval,
            repeat_until=r.repeat_until,
            subtasks=[{"id": s["id"], "text": s["text"], "is_done": bool(s["is_done"])}
                      for s in cur_subs],
        )
        dialog.move(self.geometry().center() - dialog.rect().center())
        if dialog.exec():
            text, time_str, tag, rtype, rint, runtil, subs = dialog.get_data()
            if text:
                self.model.update_row(row, text, tag, time_str, rtype, rint, runtil)
                self._reconcile_subtasks(task_id, cur_subs, subs)
                self.refresh_tags()

    def _reconcile_subtasks(self, task_id, old_subs, new_subs):
        old_by_id = {s["id"]: s for s in old_subs}
        keep_ids = set()
        for s in new_subs:
            if not s["text"].strip():
                continue
            if s["id"] is not None and s["id"] in old_by_id:
                keep_ids.add(s["id"])
                old = old_by_id[s["id"]]
                if old["text"] != s["text"]:
                    self.db.update_subtask(s["id"], s["text"])
                if bool(old["is_done"]) != bool(s["done"]):
                    self.db.set_subtask_done(s["id"], s["done"])
            else:
                sid = self.db.add_subtask(task_id, s["text"].strip())
                keep_ids.add(sid)
                if s["done"]:
                    self.db.set_subtask_done(sid, True)
        for old in old_subs:
            if old["id"] not in keep_ids:
                self.db.delete_subtask(old["id"])
        self.model.reload()

    def show_item_menu(self, pos):
        proxy_index = self.view.indexAt(pos)
        src = self._to_source(proxy_index)
        if not src.isValid():
            return
        row = src.row()
        if not 0 <= row < len(self.model.rows):
            return
        r = self.model.rows[row]
        menu = QMenu(self)
        menu.setStyleSheet(self._menu_stylesheet())
        if r.kind == "task":
            menu.addAction("编辑", lambda: self.edit_todo(r.id))
            menu.addAction("添加子任务", lambda: self._quick_add_subtask(r.id))
            if r.subtotal > 0:
                menu.addAction("收起/展开子任务", lambda: self.model.toggle_expand(row))
            task_idx = self.model._task_index_at_flat(row + 1) - 1
            if task_idx > 0:
                menu.addAction("上移", lambda: self.move_row(row, -1))
            if task_idx < len(self.model.tasks) - 1:
                menu.addAction("下移", lambda: self.move_row(row, 1))
            menu.addSeparator()
            menu.addAction("删除", lambda: self.request_remove(row))
        else:
            menu.addAction("重命名", lambda: self._quick_rename_subtask(row))
            menu.addSeparator()
            menu.addAction("删除", lambda: self.request_remove(row))
        menu.exec(self.view.mapToGlobal(pos))

    def _quick_add_subtask(self, task_id):
        text, ok = InputDialog.get_text(
            self, "添加子任务", "子任务内容：",
            colors=self.theme_mgr.colors(), font_size=int(self.settings["font_size"]),
        )
        if ok and text.strip():
            self.model.add_subtask(task_id, text.strip())

    def _quick_rename_subtask(self, row):
        if not 0 <= row < len(self.model.rows):
            return
        r = self.model.rows[row]
        text, ok = InputDialog.get_text(
            self, "重命名子任务", "内容：", text=r.text,
            colors=self.theme_mgr.colors(), font_size=int(self.settings["font_size"]),
        )
        if ok and text.strip():
            self.model.rename_subtask(row, text.strip())

    def move_row(self, row, delta):
        if self.model.move_task(row, delta):
            self.refresh_tags()

    def filter_tasks(self):
        selected = self.filter_combo.currentText()
        tag = "全部标签" if selected == "全部标签" else selected.strip("[]")
        self.proxy.set_tag_filter(tag)

    def refresh_tags(self):
        current = self.filter_combo.currentText()
        self.filter_combo.blockSignals(True)
        self.filter_combo.clear()
        self.filter_combo.addItem("全部标签")
        for tag in self.model.tags():
            self.filter_combo.addItem(f"[{tag}]")
        idx = self.filter_combo.findText(current)
        self.filter_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self.filter_combo.blockSignals(False)
        self.filter_tasks()

    def _apply_search(self):
        self.proxy.set_search(self.search_edit.text())

    # ---------- 定时任务 ----------
    def tick(self):
        self.model.refresh_countdowns()
        self.check_reminders()

    def check_reminders(self):
        if not self.settings.get("notify", True):
            return
        now = datetime.datetime.now()
        for task in self.model.tasks:
            if task["is_done"] or not task["remind_time"] or task.get("last_notified_at"):
                continue
            try:
                due = datetime.datetime.strptime(task["remind_time"], "%Y-%m-%d %H:%M")
            except ValueError:
                continue
            if now >= due:
                self.db.mark_notified(task["id"])
                task["last_notified_at"] = now.isoformat()
                self.notifier.notify(task)

    def update_current_date(self):
        now = datetime.datetime.now()
        self.date_label.setText(f"{now.month}月{now.day}日 {WEEKDAYS_CN[now.weekday()]}")

    def check_edge_hide(self):
        if self.settings["click_through"]:
            return
        cursor_pos = QCursor.pos()
        geo = self.geometry()
        screen = QApplication.primaryScreen().geometry()
        in_window = geo.contains(cursor_pos)
        if self.is_hidden:
            near_left = 0 <= cursor_pos.x() <= 10 and geo.y() <= cursor_pos.y() <= geo.y() + geo.height()
            if near_left or in_window:
                self.slide_in()
        elif not in_window:
            if geo.x() < 10:
                self.slide_out(hide_left=True)
            elif geo.right() > screen.width() - 10:
                self.slide_out(hide_left=False)

    def slide_out(self, hide_left=True):
        if self.is_hidden:
            return
        self.is_hidden = True
        geo = self.geometry()
        screen = QApplication.primaryScreen().geometry()
        target_x = -geo.width() + 5 if hide_left else screen.width() - 5
        self.anim.setEndValue(QPoint(target_x, geo.y()))
        self.anim.start()

    def slide_in(self):
        if not self.is_hidden:
            return
        self.is_hidden = False
        geo = self.geometry()
        screen = QApplication.primaryScreen().geometry()
        target_x = 0 if geo.x() < 0 else screen.width() - geo.width()
        self.anim.setEndValue(QPoint(target_x, geo.y()))
        self.anim.start()

    def global_hotkey_add(self):
        if self.is_hidden:
            self.slide_in()
        self.show()
        self.raise_()
        self.activateWindow()
        self.add_new_todo()

    # ---------- 托盘 ----------
    def setup_tray(self):
        icon_file = app_icon_path()
        if icon_file:
            tray_icon = QIcon(icon_file)
        else:
            pixmap = QPixmap(64, 64)
            pixmap.fill(Qt.GlobalColor.transparent)
            painter = QPainter(pixmap)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setBrush(QColor(255, 215, 0))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRoundedRect(4, 4, 56, 56, 16, 16)
            painter.end()
            tray_icon = QIcon(pixmap)
        self.tray = QSystemTrayIcon(tray_icon, self)
        self.tray.setToolTip(APP_DISPLAY_NAME)
        self.tray_menu = QMenu()
        self.tray_menu.addAction("显示 / 隐藏", self.toggle_visibility)
        self.tray_menu.addAction("快速添加待办", self.global_hotkey_add)
        self.tray_menu.addSeparator()
        self.through_action = QAction("开启鼠标穿透", self)
        self.through_action.triggered.connect(self.toggle_click_through)
        self.tray_menu.addAction(self.through_action)
        self.tray_menu.addAction("导出为 Markdown", self.export_markdown)
        self.tray_menu.addSeparator()
        self.tray_menu.addAction("退出", QApplication.quit)
        self.tray.setContextMenu(self.tray_menu)
        self.tray.activated.connect(
            lambda r: self.toggle_visibility() if r == QSystemTrayIcon.ActivationReason.Trigger else None
        )
        self.tray.show()

    def toggle_visibility(self):
        if self.isVisible():
            self.hide()
        else:
            self.show()

    def toggle_click_through(self):
        self.settings["click_through"] = not self.settings["click_through"]
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, self.settings["click_through"])
        self.through_action.setText("关闭鼠标穿透" if self.settings["click_through"] else "开启鼠标穿透")
        self.save_timer.start(500)

    def export_markdown(self):
        path = BASE_DIR / "todo_export.md"
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write("# 我的待办列表\n\n| 状态 | 标签 | 事项 | 提醒时间 |\n|---|---|---|---|\n")
                for task in self.model.tasks:
                    status = "✅" if task["is_done"] else "⬜"
                    f.write(f"| {status} | {task['tag']} | {task['text']} | {task['remind_time']} |\n")
            self.tray.showMessage(
                "导出成功", f"已保存到 {path}",
                QSystemTrayIcon.MessageIcon.Information, 3000,
            )
        except Exception as exc:
            logger.exception("导出失败")
            self.tray.showMessage("导出失败", str(exc), QSystemTrayIcon.MessageIcon.Warning, 3000)

    def set_auto_start(self, enable):
        key_path = r"Software\Microsoft\Windows\CurrentVersion\Run"
        try:
            key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_ALL_ACCESS)
            if enable:
                cmd = f'"{sys.executable}" "{os.path.abspath(sys.argv[0])}"'
                winreg.SetValueEx(key, "DesktopTodo", 0, winreg.REG_SZ, cmd)
            else:
                try:
                    winreg.DeleteValue(key, "DesktopTodo")
                except FileNotFoundError:
                    pass
            winreg.CloseKey(key)
        except Exception:
            logger.warning("设置开机启动失败")

    # ---------- 设置菜单 ----------
    def _menu_stylesheet(self):
        # 菜单固定用主题色，避免自定义字体色导致菜单文字看不清
        c = self.theme_mgr.colors()
        return (
            f"QMenu {{ background-color: {c['menu_bg'].name()}; color: {c['text'].name()};"
            f" border: 1px solid {c['border'].name()}; padding: 4px; }}"
            f"QMenu::item {{ padding: 5px 22px 5px 22px; border-radius: 4px; }}"
            f"QMenu::item:selected {{ background-color: {css_color(c['card_selected'])};"
            f" color: {c['text'].name()}; }}"
            f"QMenu::item:disabled {{ color: {c['sub'].name()}; }}"
            f"QMenu::indicator {{ width: 8px; height: 8px; margin-left: 6px;"
            f" border-radius: 4px; border: 1px solid {c['border'].name()};"
            f" background: transparent; }}"
            f"QMenu::indicator:checked {{ background: {c['accent'].name()};"
            f" border: 1px solid {c['accent'].name()}; }}"
            f"QMenu::separator {{ height: 1px; background: {c['border'].name()}; margin: 4px 8px; }}"
        )

    def show_settings_menu(self):
        menu = QMenu(self)
        menu.setStyleSheet(self._menu_stylesheet())

        opacity_menu = menu.addMenu("背景透明度")
        for text, alpha in OPACITY_LEVELS:
            act = QAction(text, self)
            act.setData(alpha)
            act.setCheckable(True)
            act.setChecked(int(self.settings["bg_alpha"]) == alpha)
            act.triggered.connect(self.on_opacity_selected)
            opacity_menu.addAction(act)

        bgcolor_menu = menu.addMenu("背景颜色")
        for text, color in BG_COLOR_PRESETS:
            act = QAction(text, self)
            act.setData(color)
            act.setCheckable(True)
            act.setChecked((self.settings.get("bg_color") or "") == color)
            act.triggered.connect(self.on_bgcolor_selected)
            bgcolor_menu.addAction(act)
        bgcolor_menu.addSeparator()
        bgcolor_menu.addAction("选择背景图片...", self.choose_bg_image)
        if self.settings.get("bg_image"):
            bgcolor_menu.addAction("清除背景图片", self.clear_bg_image)

        font_menu = menu.addMenu("字体大小")
        for text, size in FONT_SIZES:
            act = QAction(text, self)
            act.setData(size)
            act.setCheckable(True)
            act.setChecked(int(self.settings["font_size"]) == size)
            act.triggered.connect(self.on_font_selected)
            font_menu.addAction(act)

        title_menu = menu.addMenu("标题设置")
        title_menu.addAction("重命名标题...", self.rename_title)
        title_size_menu = title_menu.addMenu("标题字号")
        for text, size in TITLE_SIZES:
            act = QAction(text, self)
            act.setData(size)
            act.setCheckable(True)
            act.setChecked(int(self.settings.get("title_size") or 0) == size)
            act.triggered.connect(self.on_title_size_selected)
            title_size_menu.addAction(act)
        title_menu.addAction("标题字体...", self.choose_title_font)

        color_menu = menu.addMenu("字体颜色")
        for text, color in TEXT_COLOR_PRESETS:
            act = QAction(text, self)
            act.setData(color)
            act.setCheckable(True)
            act.setChecked((self.settings.get("text_color") or "") == color)
            act.triggered.connect(self.on_text_color_selected)
            color_menu.addAction(act)
        color_menu.addSeparator()
        color_menu.addAction("自定义颜色...", self.choose_text_color)

        theme_menu = menu.addMenu("主题")
        for mode, label in THEME_LABELS.items():
            act = QAction(label, self)
            act.setData(mode)
            act.setCheckable(True)
            act.setChecked(self.settings["theme"] == mode)
            act.triggered.connect(self.on_theme_selected)
            theme_menu.addAction(act)

        menu.addAction(
            "取消贴底" if self.settings["stays_on_bottom"] else "开启贴底",
            lambda: self.toggle_bottom(not self.settings["stays_on_bottom"]),
        )
        autostart_action = QAction("开机自动启动", self)
        autostart_action.setCheckable(True)
        autostart_action.setChecked(bool(self.settings["auto_start"]))
        autostart_action.triggered.connect(self.toggle_auto_start)
        menu.addAction(autostart_action)

        animations_on = bool(self.settings.get("animations", True))
        anim_action = QAction(f"界面动画（{'开' if animations_on else '关'}）", self)
        anim_action.setCheckable(True)
        anim_action.setChecked(animations_on)
        anim_action.triggered.connect(self.toggle_animations)
        menu.addAction(anim_action)
        menu.addSeparator()
        menu.addAction("退出", QApplication.quit)
        menu.exec(self.setting_btn.mapToGlobal(self.setting_btn.rect().bottomLeft()))
        # 字体等会影响布局的调整，等菜单关闭后统一重建，避免在模态菜单内销毁控件
        if getattr(self, "_ui_needs_rebuild", False):
            self._ui_needs_rebuild = False
            self.rebuild_ui()
        if getattr(self, "_demo_anim", False):
            self._demo_anim = False
            QTimer.singleShot(120, self.demo_animation)

    def on_opacity_selected(self):
        alpha = int(self.sender().data())
        self.settings["bg_alpha"] = alpha
        self.update()
        self.view.viewport().update()
        self.save_timer.start(500)

    def on_bgcolor_selected(self):
        color = self.sender().data() or ""
        self.settings["bg_color"] = color
        self.update()
        self.save_timer.start(500)

    def on_font_selected(self):
        size = int(self.sender().data())
        self.settings["font_size"] = size
        colors = self.theme_mgr.colors()
        self.delegate.set_style(colors, size)
        self.view.viewport().update()
        self._ui_needs_rebuild = True
        self.save_timer.start(500)

    # ---------- 背景图片 ----------
    def _background_pixmap(self):
        path = self.settings.get("bg_image") or ""
        if not path or not os.path.isfile(path):
            return None
        if (getattr(self, "_bg_cache_path", None) == path
                and getattr(self, "_bg_cache", None) is not None):
            return self._bg_cache
        pixmap = QPixmap(path)
        self._bg_cache_path = path
        self._bg_cache = None if pixmap.isNull() else pixmap
        return self._bg_cache

    def choose_bg_image(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "选择背景图片", "",
            "图片文件 (*.png *.jpg *.jpeg *.bmp *.webp *.gif);;所有文件 (*)",
        )
        if not path:
            return
        self.settings["bg_image"] = path
        self._bg_cache_path = None
        self._bg_cache = None
        self.update()
        self.save_timer.start(500)

    def clear_bg_image(self):
        self.settings["bg_image"] = ""
        self._bg_cache_path = None
        self._bg_cache = None
        self.update()
        self.save_timer.start(500)

    def toggle_bottom(self, enable):
        self.settings["stays_on_bottom"] = enable
        self.apply_window_flags()
        self.save_timer.start(500)

    def toggle_auto_start(self, checked):
        self.settings["auto_start"] = checked
        self.set_auto_start(checked)
        self.save_timer.start(500)

    def toggle_animations(self, checked):
        self.settings["animations"] = checked
        self.view.viewport().update()
        self.save_timer.start(500)
        logger.info("界面动画: %s", "开" if checked else "关")
        # 菜单关闭后演示一次，让用户立即看到开关效果
        self._demo_anim = bool(checked)

    def demo_animation(self):
        if not self.model.rows:
            return
        self.animator.play(self.model.rows[0].id, "insert", 420)

    def _clear_layout(self, layout):
        while layout.count():
            item = layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.hide()
                widget.deleteLater()
            else:
                sub = item.layout()
                if sub is not None:
                    self._clear_layout(sub)

    def on_theme_selected(self):
        mode = self.sender().data() or "auto"
        self.settings["theme"] = mode
        self.theme_mgr.set_mode(mode)
        self.rebuild_ui()
        self.save_timer.start(500)
        logger.info("主题切换: %s", mode)

    # ---------- 标题 / 字体颜色 ----------
    def rename_title(self):
        current = str(self.settings.get("title_text") or "Todo")
        text, ok = InputDialog.get_text(
            self, "标题名称", "标题：", text=current,
            colors=self.theme_mgr.colors(), font_size=int(self.settings["font_size"]),
        )
        if not ok:
            return
        self.settings["title_text"] = text.strip() or "Todo"
        self._ui_needs_rebuild = True
        self.save_timer.start(500)

    def on_title_size_selected(self):
        size = int(self.sender().data() or 0)
        self.settings["title_size"] = size
        self._ui_needs_rebuild = True
        self.save_timer.start(500)

    def choose_title_font(self):
        family = str(self.settings.get("title_family") or "")
        font = QFont(family) if family else self.font()
        font.setPointSize(14)
        chosen, ok = QFontDialog.getFont(font, self, "选择标题字体")
        if not ok:
            return
        self.settings["title_family"] = chosen.family()
        self._ui_needs_rebuild = True
        self.save_timer.start(500)

    def on_text_color_selected(self):
        color = self.sender().data() or ""
        self.settings["text_color"] = color
        self._ui_needs_rebuild = True
        self.save_timer.start(500)

    def choose_text_color(self):
        current = QColor(self.settings.get("text_color") or self.theme_mgr.colors()["text"].name())
        color = QColorDialog.getColor(current, self, "选择字体颜色")
        if not color.isValid():
            return
        self.settings["text_color"] = color.name()
        self._ui_needs_rebuild = True
        self.save_timer.start(500)

    # ---------- 窗口拖动 / 缩放 ----------
    def _do_save_config(self):
        if self.is_hidden:
            geo = self.geometry()
            screen = QApplication.primaryScreen().geometry()
            self.settings["x"] = 0 if geo.x() < 0 else screen.width() - geo.width()
            self.settings["y"] = geo.y()
        else:
            self.settings["x"] = self.x()
            self.settings["y"] = self.y()
        self.settings["w"] = self.width()
        self.settings["h"] = self.height()
        self.settings.save()

    def get_edge(self, pos):
        if self.settings["click_through"]:
            return None
        rect = self.rect()
        left, right = pos.x() < self.PADDING, pos.x() > rect.width() - self.PADDING
        top, bottom = pos.y() < self.PADDING, pos.y() > rect.height() - self.PADDING
        if top and left:
            return "top_left"
        if top and right:
            return "top_right"
        if bottom and left:
            return "bottom_left"
        if bottom and right:
            return "bottom_right"
        if top:
            return "top"
        if bottom:
            return "bottom"
        if left:
            return "left"
        if right:
            return "right"
        return None

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.oldPos = event.globalPosition().toPoint()
            self._resize_dir = self.get_edge(event.position().toPoint())
            if self._resize_dir:
                self._resizing = True
                self.start_geometry = self.geometry()

    def mouseMoveEvent(self, event):
        if event.buttons() == Qt.MouseButton.LeftButton:
            if self._resizing:
                delta = event.globalPosition().toPoint() - self.oldPos
                new_geo = QRect(self.start_geometry)
                if "left" in self._resize_dir:
                    new_geo.setLeft(new_geo.left() + delta.x())
                if "right" in self._resize_dir:
                    new_geo.setRight(new_geo.right() + delta.x())
                if "top" in self._resize_dir:
                    new_geo.setTop(new_geo.top() + delta.y())
                if "bottom" in self._resize_dir:
                    new_geo.setBottom(new_geo.bottom() + delta.y())
                if new_geo.width() > 200 and new_geo.height() > 200:
                    self.setGeometry(new_geo)
            else:
                delta = event.globalPosition().toPoint() - self.oldPos
                self.move(self.pos() + delta)
                self.oldPos = event.globalPosition().toPoint()
        else:
            edge = self.get_edge(event.position().toPoint())
            if edge in ("top_left", "bottom_right"):
                self.setCursor(Qt.CursorShape.SizeFDiagCursor)
            elif edge in ("top_right", "bottom_left"):
                self.setCursor(Qt.CursorShape.SizeBDiagCursor)
            elif edge in ("left", "right"):
                self.setCursor(Qt.CursorShape.SizeHorCursor)
            elif edge in ("top", "bottom"):
                self.setCursor(Qt.CursorShape.SizeVerCursor)
            else:
                self.setCursor(Qt.CursorShape.ArrowCursor)

    def mouseReleaseEvent(self, event):
        self._resizing = False
        self._resize_dir = None
        self.save_timer.start(500)

    def paintEvent(self, event):
        colors = getattr(self, "colors", None)
        if not colors:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        rect = self.rect()
        alpha = max(0, min(255, int(self.settings["bg_alpha"])))

        if alpha == 0:
            return  # 完全透明：只保留上面的文字/控件

        # 统一圆角裁剪，避免图片溢出圆角
        clip = QPainterPath()
        clip.addRoundedRect(QRectF(rect), 15, 15)
        painter.setClipPath(clip)

        pixmap = self._background_pixmap()
        if pixmap is not None:
            painter.setOpacity(alpha / 255.0)
            scaled = pixmap.scaled(
                rect.size(),
                Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                Qt.TransformationMode.SmoothTransformation,
            )
            painter.drawPixmap(
                (rect.width() - scaled.width()) // 2,
                (rect.height() - scaled.height()) // 2,
                scaled,
            )
            painter.setOpacity(1.0)
            return

        custom = self.settings.get("bg_color") or ""
        base = QColor(custom) if custom else QColor()
        if not base.isValid():
            base = QColor(colors["bg"])
        base.setAlpha(alpha)
        painter.setBrush(QBrush(base))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawRoundedRect(rect, 15, 15)

    # ---------- 单实例唤起 ----------
    def present(self):
        if self.is_hidden:
            self.slide_in()
        self.showNormal()
        self.raise_()
        self.activateWindow()
