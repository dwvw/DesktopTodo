import hashlib
import logging
import os

from PyQt6.QtCore import QObject, pyqtSignal
from PyQt6.QtNetwork import QLocalServer, QLocalSocket

logger = logging.getLogger(__name__)


class SingleInstanceGuard(QObject):
    activated = pyqtSignal()

    def __init__(self, app_id: str, parent=None):
        super().__init__(parent)
        user = os.environ.get("USERNAME", "")
        digest = hashlib.sha1(f"{app_id}|{user}".encode("utf-8")).hexdigest()[:16]
        self.server_name = f"DesktopTodo-{digest}"
        self.server: QLocalServer | None = None

    def acquire(self) -> bool:
        probe = QLocalSocket()
        probe.connectToServer(self.server_name)
        if probe.waitForConnected(300):
            probe.write(b"show")
            probe.flush()
            probe.waitForBytesWritten(300)
            probe.disconnectFromServer()
            logger.info("检测到已运行实例，已发送唤起请求")
            return False

        self.server = QLocalServer(self)
        self.server.newConnection.connect(self._on_new_connection)
        if not self.server.listen(self.server_name):
            QLocalServer.removeServer(self.server_name)
            if not self.server.listen(self.server_name):
                logger.error("单实例服务监听失败: %s", self.server.errorString())
                return True
        logger.info("单实例服务已监听: %s", self.server_name)
        return True

    def _on_new_connection(self) -> None:
        while self.server and self.server.hasPendingConnections():
            socket = self.server.nextPendingConnection()
            if socket is None:
                continue
            socket.readyRead.connect(lambda sock=socket: self._read_command(sock))
            socket.disconnected.connect(socket.deleteLater)
            if socket.bytesAvailable():
                self._read_command(socket)

    def _read_command(self, socket: QLocalSocket) -> None:
        data = bytes(socket.readAll()).strip()
        if b"show" in data:
            logger.info("收到唤起指令")
            self.activated.emit()
        socket.disconnectFromServer()
