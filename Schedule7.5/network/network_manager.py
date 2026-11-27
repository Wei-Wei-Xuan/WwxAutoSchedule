"""
network/network_manager.py - 网络服务装配层（T4 重写）

对外 API 与旧版一致（UI 与 admin 层无需改动）：
    start / stop / send_message / start_file_server / stop_file_server /
    is_file_server_running / get_file_server_url / flush_pending_messages /
    get_my_id / get_my_name / get_online_clients / client_mgr / broadcast /
    message_server / file_server / message_received / network_started / network_stopped

新增（T4 需要）：
    ensure_file_server()   启动并**自检**文件服务，返回是否真的可用
    get_file_url(name)     统一的下载 URL（不再各写各的拼 IP）
    get_api_url()          本机 HTTP 消息服务地址
    get_status()           排障快照（端口/在线数/发件箱积压）

装配关系：
    BroadcastServer  ──UDP──  发现 / 管理员配置同步 / 广播 ACK
    MessageServer    ──HTTP── POST 投递 + 持久化发件箱 + 去重
    FileServer       ──HTTP── 12347 更新包/日志下载（Range 断点续传）
"""

import time

from PyQt5.QtCore import QObject, pyqtSignal

from . import netinfo
from .broadcast_server import BroadcastServer
from .client_manager import ClientManager
from .file_server import FileServer
from .message_server import MessageServer
from .protocol import Message, MessageType
from utils.logger import get_logger

logger = get_logger(__name__)


class NetworkManager(QObject):
    """网络管理器（单例）"""

    _instance = None

    network_started = pyqtSignal()
    network_stopped = pyqtSignal()
    message_received = pyqtSignal(object)

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._initialized = False
        return cls._instance

    def __init__(self):
        if getattr(self, "_initialized", False):
            return
        super().__init__()
        self._initialized = True

        self.client_mgr = ClientManager()
        self.broadcast: BroadcastServer = None
        self.message_server: MessageServer = None
        self.file_server: FileServer = None

        self._last_file_check = 0.0
        self._last_file_ok = False

        logger.info("NetworkManager 初始化开始")

        try:
            self.broadcast = BroadcastServer()
        except Exception as e:
            logger.error(f"广播服务初始化失败：{e}", exc_info=True)
        try:
            self.message_server = MessageServer()
        except Exception as e:
            logger.error(f"消息服务初始化失败：{e}", exc_info=True)
        try:
            self.file_server = FileServer()
        except Exception as e:
            logger.error(f"文件服务初始化失败：{e}", exc_info=True)

        if self.message_server:
            self.message_server.message_received.connect(self._on_message_received)
        # 收到消息自动落库（不依赖任何 UI 窗口是否打开）
        self.message_received.connect(self._auto_save_message)

        # 广播里是否携带更新信息，取决于文件服务是否真的可用
        if self.broadcast:
            self.broadcast.file_ready_provider = self._is_file_service_ready

        logger.info("网络管理器初始化完成")

    # ---------- 文件服务就绪 ----------
    def _is_file_service_ready(self) -> bool:
        """
        广播每 5 秒问一次，这里做 30 秒缓存，避免每 5 秒发一次真实 HTTP 自检。
        判定 = 端口在监听 + 最近一次自检通过。
        """
        if not self.file_server or not self.file_server.is_running():
            self._last_file_ok = False
            return False
        now = time.time()
        if now - self._last_file_check < 30.0:
            return self._last_file_ok
        self._last_file_check = now
        self._last_file_ok = self.file_server._http.self_check(timeout=1.0)
        if not self._last_file_ok:
            logger.warning("[网络] 文件服务自检未通过，暂不广播更新信息")
        return self._last_file_ok

    def ensure_file_server(self) -> bool:
        """启动文件服务并确认"客户端真的能下载"，返回是否可用"""
        if not self.file_server:
            return False
        if not self.file_server.is_running():
            if not self.file_server.start():
                logger.error("[网络] 文件服务启动失败（端口 12347 被占用？）")
                return False
        ok = self.file_server.wait_ready(timeout=3.0)
        self._last_file_check = time.time()
        self._last_file_ok = ok
        if ok:
            logger.info(f"[网络] 文件服务就绪：{self.file_server.get_server_url()}")
        else:
            logger.error("[网络] 文件服务自检失败，客户端可能无法下载")
        return ok

    # ---------- 生命周期 ----------
    def start(self):
        """启动网络服务（各子服务已在构造时自启，这里做状态确认）"""
        running = {
            "broadcast": bool(self.broadcast and self.broadcast._running),
            "message": bool(self.message_server and self.message_server.is_running()),
            "file": bool(self.file_server and self.file_server.is_running()),
        }
        logger.info(f"网络服务已启动：{running}")
        if not running["broadcast"]:
            logger.error("[网络] UDP 广播未运行：客户端列表与更新通知都不可用")
        if not running["message"]:
            logger.error("[网络] 消息服务未运行：无法收发消息")
        self.network_started.emit()

    def stop(self):
        logger.info("[NetworkManager] 开始停止所有网络服务")
        for name, service in (("Broadcast", self.broadcast),
                              ("Message", self.message_server),
                              ("File", self.file_server)):
            if not service:
                continue
            try:
                logger.debug(f"[NetworkManager] 停止 {name}")
                service.stop()
            except Exception as e:
                logger.error(f"[NetworkManager] 停止 {name} 失败：{e}", exc_info=True)
        self.network_stopped.emit()
        logger.info("所有网络服务已停止")

    # ---------- 消息 ----------
    def _on_message_received(self, msg: Message):
        logger.debug(f"[NetworkManager] 转发消息：{msg.sender_id} -> {msg.target_id}，类型：{msg.type}")
        # 管理员配置同步：管理员窗口通过 send_message 发送，必须在这里应用，
        # 不能只依赖 UDP（旧版这条路径是死的，只能等 5 秒一次的 ADMIN_STATUS）。
        try:
            if self.broadcast:
                if msg.type == MessageType.ADMIN_SET_CONFIRM.value:
                    self.broadcast.apply_admin_set_confirm(msg)
                elif msg.type == MessageType.ADMIN_UNSET.value:
                    self.broadcast.apply_admin_unset(msg)
        except Exception as e:
            logger.error(f"[NetworkManager] 应用管理员配置失败：{e}", exc_info=True)
        self.message_received.emit(msg)

    def _auto_save_message(self, msg: Message):
        """自动保存收到的消息（仅本机或广播）"""
        try:
            from admin.message_store import MessageStore
            my_id = self.client_mgr.get_my_id()
            if msg.target_id == my_id or msg.target_id == "all":
                MessageStore().save_message(msg)
            else:
                logger.debug(f"[自动保存] 目标不是本机，跳过 (target={msg.target_id})")
        except Exception as e:
            logger.error(f"[自动保存] 保存消息失败：{e}", exc_info=True)

    def send_message(self, msg: Message) -> bool:
        if not self.message_server:
            logger.warning("[NetworkManager] 消息服务不可用，发送失败")
            return False
        result = self.message_server.send_message(msg)
        logger.debug(f"[NetworkManager] 发送 {msg.type} -> {msg.target_id}：{'成功/已入队' if result else '失败'}")
        return result

    def flush_pending_messages(self, client_id: str) -> int:
        if self.message_server:
            return self.message_server.flush_pending_messages(client_id)
        return 0

    # ---------- 文件服务（保留旧 API） ----------
    def start_file_server(self) -> bool:
        return self.ensure_file_server()

    def stop_file_server(self):
        if self.file_server:
            self.file_server.stop()

    def is_file_server_running(self) -> bool:
        return bool(self.file_server and self.file_server.is_running())

    def get_file_server_url(self) -> str:
        return self.file_server.get_server_url() if self.file_server else ""

    def get_file_url(self, filename: str, peer_ip: str = "") -> str:
        return self.file_server.get_file_url(filename, peer_ip) if self.file_server else ""

    def get_api_url(self) -> str:
        return f"http://{netinfo.get_primary_ip()}:{netinfo.API_PORT}/"

    # ---------- 查询 ----------
    def get_my_id(self) -> str:
        return self.client_mgr.get_my_id()

    def get_my_name(self) -> str:
        return self.client_mgr.get_my_name()

    def get_online_clients(self):
        return self.client_mgr.get_online_clients()

    def get_local_ip(self) -> str:
        return netinfo.get_primary_ip()

    def get_status(self) -> dict:
        return {
            "my_id": self.get_my_id(),
            "ip": netinfo.get_primary_ip(),
            "api_port": netinfo.API_PORT,
            "file_port": netinfo.FILE_PORT,
            "udp_port": netinfo.UDP_PORT,
            "broadcast_running": bool(self.broadcast and self.broadcast._running),
            "message_running": bool(self.message_server and self.message_server.is_running()),
            "file_running": self.is_file_server_running(),
            "online_clients": len(self.get_online_clients()),
            "outbox": self.message_server.outbox_size() if self.message_server else 0,
        }
