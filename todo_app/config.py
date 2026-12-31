import json
import logging
import os
import sys
from pathlib import Path

APP_NAME = "DesktopTodo"
APP_DISPLAY_NAME = "桌面待办"

logger = logging.getLogger(__name__)


def _base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


BASE_DIR = _base_dir()
_LOCAL_APP_DATA = os.environ.get("LOCALAPPDATA")
_DEFAULT_DATA_DIR = Path(_LOCAL_APP_DATA) / APP_NAME if _LOCAL_APP_DATA else BASE_DIR / "data"
# 可选覆盖（便于测试/便携部署），未设置时使用 %LOCALAPPDATA%\DesktopTodo
DATA_DIR = Path(os.environ["TODO_DATA_DIR"]) if os.environ.get("TODO_DATA_DIR") else _DEFAULT_DATA_DIR
LOG_DIR = DATA_DIR / "logs"
BACKUP_DIR = DATA_DIR / "backups"
DB_PATH = DATA_DIR / "todo.db"
SETTINGS_PATH = DATA_DIR / "settings.json"
LEGACY_JSON_PATH = BASE_DIR / "desktop_todo_data.json"
LEGACY_CONFIG_PATH = BASE_DIR / "desktop_todo_config.json"


def resource_path(relative: str) -> str:
    """兼容 PyInstaller：打包后资源解压在 sys._MEIPASS。"""
    meipass = getattr(sys, "_MEIPASS", "")
    if meipass:
        candidate = Path(meipass) / relative
        if candidate.exists():
            return str(candidate)
    return str(BASE_DIR / relative)


def app_icon_path() -> str:
    """应用图标的可用路径，找不到时返回空串。"""
    for name in ("assets/app.ico", "assets/app.png"):
        path = resource_path(name)
        if os.path.exists(path):
            return path
    return ""

DEFAULT_SETTINGS = {
    "x": 100,
    "y": 100,
    "w": 340,
    "h": 520,
    "bg_alpha": 90,
    "opacity": 0.9,
    "stays_on_bottom": True,
    "stays_on_top": False,
    "click_through": False,
    "auto_start": False,
    "theme": "auto",
    "bg_color": "",
    "bg_image": "",
    "title_text": "Todo",
    "title_size": 0,
    "title_family": "",
    "text_color": "",
    "font_size": 14,
    "animations": True,
    "notify": True,
    "backup_keep": 14,
}


def ensure_dirs() -> None:
    for path in (DATA_DIR, LOG_DIR, BACKUP_DIR):
        path.mkdir(parents=True, exist_ok=True)


class Settings:
    def __init__(self, path: Path = SETTINGS_PATH):
        self.path = Path(path)
        self._data = dict(DEFAULT_SETTINGS)
        self.load()

    def load(self) -> None:
        source = self.path if self.path.exists() else LEGACY_CONFIG_PATH
        if not source.exists():
            return
        try:
            with open(source, "r", encoding="utf-8") as file:
                loaded = json.load(file)
        except (OSError, ValueError) as exc:
            logger.warning("读取配置失败 %s: %s", source, exc)
            return
        if not isinstance(loaded, dict):
            return
        legacy = "bg_image" not in loaded
        for key in self._data:
            if key in loaded:
                self._data[key] = loaded[key]
        # 老版本默认背景是不透明的 200；升级后默认改为半透明，仅迁移“从未手动调整过”的配置
        if legacy and self._data.get("bg_alpha") == 200:
            self._data["bg_alpha"] = DEFAULT_SETTINGS["bg_alpha"]
        logger.info("配置已加载: %s", source)

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.path.with_suffix(".tmp")
        try:
            with open(temp, "w", encoding="utf-8") as file:
                json.dump(self._data, file, ensure_ascii=False, indent=2)
                file.flush()
                os.fsync(file.fileno())
            os.replace(temp, self.path)
        except OSError as exc:
            logger.error("保存配置失败: %s", exc)

    def get(self, key, default=None):
        return self._data.get(key, default)

    def set(self, key, value) -> None:
        self._data[key] = value

    def __getitem__(self, key):
        return self._data[key]

    def __setitem__(self, key, value) -> None:
        self._data[key] = value

    def as_dict(self) -> dict:
        return dict(self._data)
