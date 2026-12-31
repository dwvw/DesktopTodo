import logging
import logging.handlers
import sys
import threading

from PyQt6.QtCore import QtMsgType, qInstallMessageHandler

from todo_app.config import LOG_DIR

LOG_FORMAT = "%(asctime)s | %(levelname)-7s | %(threadName)s | %(name)s | %(message)s"

_QT_LEVELS = {
    QtMsgType.QtDebugMsg: logging.DEBUG,
    QtMsgType.QtInfoMsg: logging.INFO,
    QtMsgType.QtWarningMsg: logging.WARNING,
    QtMsgType.QtCriticalMsg: logging.ERROR,
    QtMsgType.QtFatalMsg: logging.CRITICAL,
}


def _handle_exception(exc_type, exc_value, exc_tb):
    logging.getLogger("crash").critical(
        "未捕获异常", exc_info=(exc_type, exc_value, exc_tb)
    )


def _handle_thread_exception(args):
    name = args.thread.name if args.thread else "unknown"
    logging.getLogger("crash").critical(
        "线程未捕获异常: %s",
        name,
        exc_info=(args.exc_type, args.exc_value, args.exc_traceback),
    )


def _handle_qt_message(mode, context, message):
    level = _QT_LEVELS.get(mode, logging.INFO)
    location = f"{context.file or '?'}:{context.line or 0}"
    logging.getLogger("qt").log(level, "%s (%s)", message, location)


def setup_logging(debug: bool = False) -> logging.Logger:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    root = logging.getLogger()
    root.setLevel(logging.DEBUG if debug else logging.INFO)
    for handler in list(root.handlers):
        root.removeHandler(handler)

    file_handler = logging.handlers.RotatingFileHandler(
        LOG_DIR / "app.log",
        maxBytes=2 * 1024 * 1024,
        backupCount=5,
        encoding="utf-8",
    )
    file_handler.setFormatter(logging.Formatter(LOG_FORMAT))
    root.addHandler(file_handler)

    if debug:
        console = logging.StreamHandler()
        console.setFormatter(logging.Formatter(LOG_FORMAT))
        root.addHandler(console)

    sys.excepthook = _handle_exception
    threading.excepthook = _handle_thread_exception
    qInstallMessageHandler(_handle_qt_message)
    logging.getLogger(__name__).info("日志系统初始化完成，日志目录: %s", LOG_DIR)
    return root
