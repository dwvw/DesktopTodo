import logging
import winreg

from PyQt6.QtCore import QObject, QTimer, pyqtSignal
from PyQt6.QtGui import QColor

logger = logging.getLogger(__name__)

_PALETTES = {
    "dark": {
        "bg": QColor(20, 20, 20),
        "card": QColor(255, 255, 255, 16),
        "card_selected": QColor(255, 215, 0, 40),
        "text": QColor(255, 255, 255),
        "sub": QColor(150, 150, 150),
        "accent": QColor(255, 215, 0),
        "done": QColor(136, 136, 136),
        "tag": QColor(76, 175, 80),
        "border": QColor(60, 60, 60),
        "hover": QColor(255, 255, 255, 20),
        "menu_bg": QColor(43, 43, 43),
    },
    "light": {
        "bg": QColor(245, 245, 245),
        "card": QColor(0, 0, 0, 10),
        "card_selected": QColor(255, 193, 7, 60),
        "text": QColor(51, 51, 51),
        "sub": QColor(136, 136, 136),
        "accent": QColor(255, 193, 7),
        "done": QColor(170, 170, 170),
        "tag": QColor(56, 142, 60),
        "border": QColor(210, 210, 210),
        "hover": QColor(0, 0, 0, 12),
        "menu_bg": QColor(250, 250, 250),
    },
    "midnight": {
        "bg": QColor(11, 18, 32),
        "card": QColor(255, 255, 255, 14),
        "card_selected": QColor(76, 154, 255, 50),
        "text": QColor(230, 237, 247),
        "sub": QColor(140, 160, 184),
        "accent": QColor(76, 154, 255),
        "done": QColor(107, 122, 140),
        "tag": QColor(91, 192, 235),
        "border": QColor(30, 42, 58),
        "hover": QColor(255, 255, 255, 18),
        "menu_bg": QColor(19, 28, 43),
    },
    "forest": {
        "bg": QColor(15, 26, 19),
        "card": QColor(255, 255, 255, 14),
        "card_selected": QColor(76, 175, 80, 50),
        "text": QColor(228, 240, 230),
        "sub": QColor(143, 166, 149),
        "accent": QColor(76, 175, 80),
        "done": QColor(110, 128, 115),
        "tag": QColor(156, 204, 101),
        "border": QColor(31, 50, 38),
        "hover": QColor(255, 255, 255, 18),
        "menu_bg": QColor(20, 35, 26),
    },
    "sepia": {
        "bg": QColor(244, 236, 216),
        "card": QColor(0, 0, 0, 10),
        "card_selected": QColor(184, 134, 11, 50),
        "text": QColor(74, 63, 53),
        "sub": QColor(138, 122, 102),
        "accent": QColor(184, 134, 11),
        "done": QColor(169, 154, 133),
        "tag": QColor(139, 111, 71),
        "border": QColor(216, 203, 176),
        "hover": QColor(0, 0, 0, 12),
        "menu_bg": QColor(251, 246, 234),
    },
    "ocean": {
        "bg": QColor(234, 244, 248),
        "card": QColor(0, 0, 0, 8),
        "card_selected": QColor(0, 119, 182, 45),
        "text": QColor(27, 58, 75),
        "sub": QColor(107, 138, 154),
        "accent": QColor(0, 119, 182),
        "done": QColor(155, 180, 192),
        "tag": QColor(0, 166, 166),
        "border": QColor(199, 221, 230),
        "hover": QColor(0, 0, 0, 10),
        "menu_bg": QColor(244, 250, 252),
    },
    "mono": {
        "bg": QColor(0, 0, 0),
        "card": QColor(255, 255, 255, 12),
        "card_selected": QColor(255, 215, 0, 36),
        "text": QColor(240, 240, 240),
        "sub": QColor(128, 128, 128),
        "accent": QColor(255, 215, 0),
        "done": QColor(106, 106, 106),
        "tag": QColor(176, 176, 176),
        "border": QColor(36, 36, 36),
        "hover": QColor(255, 255, 255, 16),
        "menu_bg": QColor(10, 10, 10),
    },
}

# 主题显示名，顺序即菜单顺序
THEME_LABELS = {
    "auto": "自动（跟随系统）",
    "dark": "深色",
    "light": "浅色",
    "midnight": "午夜蓝",
    "forest": "森林绿",
    "sepia": "羊皮纸",
    "ocean": "海蓝",
    "mono": "纯黑",
}

_REG_KEY = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
# 优先读应用级主题，缺失时回退到系统级主题；两者均缺失说明用户从未修改过，
# Windows 默认应用主题为浅色（AppsUseLightTheme 缺省值 = 1）。
_REG_VALUES = ("AppsUseLightTheme", "SystemUsesLightTheme")
_fallback_logged = False


def palette(theme: str) -> dict:
    return dict(_PALETTES.get(theme, _PALETTES["dark"]))


def detect_system_theme() -> str:
    global _fallback_logged
    for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(root, _REG_KEY) as key:
                for name in _REG_VALUES:
                    try:
                        value, _ = winreg.QueryValueEx(key, name)
                    except FileNotFoundError:
                        continue
                    return "light" if value == 1 else "dark"
        except OSError:
            continue
    if not _fallback_logged:
        _fallback_logged = True
        logger.warning("注册表未找到 AppsUseLightTheme/SystemUsesLightTheme，按系统默认回退浅色主题")
    return "light"


def css_color(c: QColor) -> str:
    """转成 QSS 颜色；带透明度的颜色必须用 #AARRGGBB，否则 alpha 会被丢掉。"""
    return c.name(QColor.NameFormat.HexArgb)


def build_stylesheet(c: dict) -> str:
    return (
        f"QMenu {{ background-color: {c['menu_bg'].name()}; color: {c['text'].name()};"
        f" border: 1px solid {c['border'].name()}; }}"
        f"QMenu::item:selected {{ background-color: {css_color(c['hover'])}; }}"
        f"QComboBox QAbstractItemView {{ background-color: {c['menu_bg'].name()};"
        f" color: {c['text'].name()}; selection-background-color: {css_color(c['hover'])}; }}"
        f"QLineEdit {{ color: {c['text'].name()}; }}"
        f"QScrollBar:vertical {{ background: transparent; width: 8px; margin: 2px; }}"
        f"QScrollBar::handle:vertical {{ background: {c['border'].name()}; border-radius: 4px; min-height: 24px; }}"
        f"QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}"
        f"QScrollBar:horizontal {{ background: transparent; height: 8px; }}"
        f"QScrollBar::handle:horizontal {{ background: {c['border'].name()}; border-radius: 4px; }}"
    )


class ThemeManager(QObject):
    """主题管理：auto 跟随注册表，其余为固定调色板；3 秒轮询，变化时发 themeChanged。"""

    themeChanged = pyqtSignal(str)

    @staticmethod
    def _valid_mode(mode: str) -> bool:
        return mode == "auto" or mode in _PALETTES

    def __init__(self, mode: str = "auto", parent=None):
        super().__init__(parent)
        self.mode = mode if self._valid_mode(mode) else "auto"
        self._effective = self._compute()
        self._timer = QTimer(self)
        self._timer.setInterval(3000)
        self._timer.timeout.connect(self._poll)
        self._timer.start()

    def _compute(self) -> str:
        return detect_system_theme() if self.mode == "auto" else self.mode

    def effective(self) -> str:
        return self._effective

    def set_mode(self, mode: str) -> None:
        if not self._valid_mode(mode):
            return
        self.mode = mode
        self._check()

    def _poll(self) -> None:
        if self.mode == "auto":
            self._check()

    def _check(self) -> None:
        new = self._compute()
        if new != self._effective:
            self._effective = new
            self.themeChanged.emit(new)

    def colors(self) -> dict:
        return palette(self._effective)
