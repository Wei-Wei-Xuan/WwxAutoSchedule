"""
network/file_server.py - 局域网文件服务（T4 重写）

服务内容不变：把 `%APPDATA%\\WwxAutoSchedule\\update\\` 目录通过 HTTP 分享出去，
供客户端下载更新包、管理员拉取远端日志。

修掉的四个问题：
1. 旧版 600 秒无请求自动关闭（`_start_auto_shutdown_timer`）→ 管理员发布 10 分钟后
   客户端再来下载必然"连接被拒绝"。新版常驻，只随程序退出。
2. 旧版是单线程 `socketserver.TCPServer` → 一个慢客户端阻塞全班。新版
   `ThreadingHTTPServer`（见 http_server.py）。
3. 旧版 Range 只处理 `bytes=a-b`，`bytes=-500`/`bytes=a-` 会抛异常 → 断点续传失败。
   新版按 RFC 7233 处理，并带 ETag / If-Range / 416。
4. 旧版 `get_server_url()` 用 `gethostbyname(gethostname())`，多网卡时可能给出
   客户端不可达的地址。新版统一用 netinfo 的主 IP。

保留兼容：端口仍是 12347，旧版（7.5）客户端仍能从这里下载更新包，
这是滚动升级能进行下去的关键。
"""

import os
import time as _time

from PyQt5.QtCore import QObject, pyqtSignal

from . import netinfo
from .client_manager import ClientManager
from .http_server import LanHttpServer
from utils.file_utils import FileUtils
from utils.logger import get_logger

logger = get_logger(__name__)


class FileServer(QObject):
    """HTTP 文件服务器（单例）"""

    _instance = None

    server_started = pyqtSignal()
    server_stopped = pyqtSignal()

    HTTP_PORT = netinfo.FILE_PORT

    def __init__(self):
        if getattr(self, "_initialized", False):
            return
        super().__init__()
        self._initialized = True

        self.client_mgr = ClientManager()
        self._update_dir = FileUtils().get_data_path("update")
        os.makedirs(self._update_dir, exist_ok=True)

        self._http = LanHttpServer(
            self.HTTP_PORT,
            node_name="files",
            file_root=self._update_dir,
            health_provider=self.health_payload,
        )
        logger.info(f"HTTP 文件服务器初始化完成（目录：{self._update_dir}）")

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._initialized = False
        return cls._instance

    # ---------- 生命周期 ----------
    def start(self) -> bool:
        if self._http.is_running():
            return True
        os.makedirs(self._update_dir, exist_ok=True)
        self._http.set_file_root(self._update_dir)
        ok = self._http.start()
        if ok:
            self.server_started.emit()
            logger.info(f"HTTP 文件服务器已启动：{self.get_server_url()}（目录 {self._update_dir}）")
        return ok

    def stop(self):
        if not self._http.is_running():
            return
        self._http.stop()
        self.server_stopped.emit()
        logger.info("HTTP 文件服务器已停止")

    def is_running(self) -> bool:
        return self._http.is_running()

    def wait_ready(self, timeout: float = 3.0) -> bool:
        """启动后自检：真的能通过 HTTP 拿到健康响应（不只是端口起来了）"""
        if not self.is_running():
            return False
        deadline = timeout
        step = 0.2
        while deadline > 0:
            if self._http.self_check(timeout=min(1.0, deadline)):
                return True
            _time.sleep(step)
            deadline -= step
        return False

    # ---------- 地址 ----------
    def get_server_url(self) -> str:
        return f"http://{netinfo.get_primary_ip()}:{self.HTTP_PORT}/"

    def get_file_url(self, filename: str, peer_ip: str = "") -> str:
        """
        peer_ip 用于多网卡时选一个"对端够得着"的本机地址；
        不传则用主 IP（自检、手工复制链接等场景）。
        """
        from urllib.parse import quote
        ip = netinfo.get_ip_for_peer(peer_ip) if peer_ip else netinfo.get_primary_ip()
        return f"http://{ip}:{self.HTTP_PORT}/files/{quote(filename)}"

    def health_payload(self) -> dict:
        try:
            files = [n for n in os.listdir(self._update_dir)
                     if os.path.isfile(os.path.join(self._update_dir, n))]
        except Exception:
            files = []
        return {
            "ok": True,
            "app": "WwxAutoSchedule",
            "role": "files",
            "id": self.client_mgr.get_my_id(),
            "ip": netinfo.get_primary_ip(),
            "file_port": self.HTTP_PORT,
            "file_count": len(files),
        }
