import logging
import sys

from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import QApplication

from todo_app.config import (APP_DISPLAY_NAME, BACKUP_DIR, DB_PATH,
                             LEGACY_JSON_PATH, Settings, app_icon_path,
                             ensure_dirs)
from todo_app.core.db import TodoDB
from todo_app.services.backup import backup_database
from todo_app.services.logging_setup import setup_logging
from todo_app.services.single_instance import SingleInstanceGuard
from todo_app.ui.main_window import DesktopWidget


def main() -> int:
    ensure_dirs()
    setup_logging(debug="--debug" in sys.argv)
    logger = logging.getLogger("app")
    logger.info("应用启动")

    app = QApplication(sys.argv)
    app.setApplicationName("DesktopTodo")
    app.setApplicationDisplayName(APP_DISPLAY_NAME)
    icon_file = app_icon_path()
    if icon_file:
        app.setWindowIcon(QIcon(icon_file))
    app.setQuitOnLastWindowClosed(False)

    settings = Settings()
    guard = SingleInstanceGuard("DesktopTodo")
    if not guard.acquire():
        logger.info("已有实例在运行，当前进程退出")
        return 0

    backup_database(DB_PATH, BACKUP_DIR, keep=int(settings.get("backup_keep", 14)))

    db = TodoDB(DB_PATH)
    db.import_legacy_json(LEGACY_JSON_PATH)

    window = DesktopWidget(db)
    guard.activated.connect(window.present)
    window.show()

    exit_code = app.exec()
    db.close()
    logger.info("应用退出, code=%s", exit_code)
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
