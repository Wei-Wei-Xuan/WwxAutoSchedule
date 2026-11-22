"""
network/network_manager.py - 网络服务统一管理

职责：
- 聚合 BroadcastServer, MessageServer, FileServer
- 提供统一启动/停止接口
- 转发消息信号
- 【新增】自动保存接收到的消息到数据库（无论UI是否打开）
"""

from PyQt5.QtCore import QObject, pyqtSignal

from .broadcast_server import BroadcastServer
from .message_server import MessageServer
from .file_server import FileServer
from .client_manager import ClientManager
from .protocol import Message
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
        if self._initialized:
            return
        super().__init__()
        self._initialized = True

        self.client_mgr = ClientManager()
        self.broadcast: BroadcastServer = None
        self.message_server: MessageServer = None
        self.file_server: FileServer = None

        logger.info("NetworkManager 初始化开始")

        # 初始化各个服务
        try:
            self.broadcast = BroadcastServer()
            logger.debug("[NetworkManager] BroadcastServer 初始化成功")
        except Exception as e:
            logger.error(f"广播服务初始化失败：{e}", exc_info=True)

        try:
            self.message_server = MessageServer()
            logger.debug("[NetworkManager] MessageServer 初始化成功")
        except Exception as e:
            logger.error(f"消息服务器初始化失败：{e}", exc_info=True)

        try:
            self.file_server = FileServer()
            logger.debug("[NetworkManager] FileServer 初始化成功")
        except Exception as e:
            logger.error(f"文件服务器初始化失败：{e}", exc_info=True)

        # 连接信号
        if self.message_server:
            self.message_server.message_received.connect(self._on_message_received)
            logger.debug("[NetworkManager] 已连接 message_received 信号")
        else:
            logger.warning("[NetworkManager] message_server 为空，无法连接信号")

        # 【新增】将自身的 message_received 信号连接到自动保存槽
        self.message_received.connect(self._auto_save_message)
        logger.debug("[NetworkManager] 已连接自动保存消息槽")

        logger.info("网络管理器初始化完成")

    # ---------- 自动保存消息（新增） ----------
    def _auto_save_message(self, msg: Message):
        """
        自动保存收到的消息到数据库（仅保存目标为本机或广播的消息）
        这样即使未打开任何UI窗口，消息也会被持久化，确保未读计数和历史记录正确。
        """
        try:
            from admin.message_store import MessageStore
            my_id = self.client_mgr.get_my_id()
            # 只保存发给自己的消息或广播消息
            if msg.target_id == my_id or msg.target_id == "all":
                store = MessageStore()
                store.save_message(msg)
                logger.debug(f"[自动保存] 已保存消息 {msg.message_id[:8]} 来自 {msg.sender_id}")
            else:
                logger.debug(f"[自动保存] 消息目标不是本机，跳过保存 (target={msg.target_id})")
        except Exception as e:
            logger.error(f"[自动保存] 保存消息失败：{e}", exc_info=True)

    # ---------- 原有方法 ----------
    def start(self):
        """启动所有网络服务"""
        logger.info("网络服务已启动（各子服务已在初始化时自动启动）")
        self.network_started.emit()

    def stop(self):
        """停止所有网络服务"""
        logger.info("[NetworkManager] 开始停止所有网络服务")
        if self.broadcast:
            logger.debug("[NetworkManager] 停止 BroadcastServer")
            self.broadcast.stop()
        if self.message_server:
            logger.debug("[NetworkManager] 停止 MessageServer")
            self.message_server.stop()
        if self.file_server:
            logger.debug("[NetworkManager] 停止 FileServer")
            self.file_server.stop()
        self.network_stopped.emit()
        logger.info("所有网络服务已停止")

    def _on_message_received(self, msg: Message):
        """转发消息信号（由 MessageServer 触发）"""
        logger.debug(f"[NetworkManager] 转发消息：{msg.sender_id} -> {msg.target_id}，类型：{msg.type}")
        self.message_received.emit(msg)

    def send_message(self, msg: Message) -> bool:
        """发送消息"""
        logger.debug(f"[NetworkManager] 发送消息：{msg.sender_id} -> {msg.target_id}，类型：{msg.type}")
        if self.message_server:
            result = self.message_server.send_message(msg)
            if result:
                logger.debug("[NetworkManager] 消息发送成功")
            else:
                logger.warning("[NetworkManager] 消息发送失败")
            return result
        else:
            logger.warning("[NetworkManager] message_server 为空，无法发送消息")
            return False

    def start_file_server(self) -> bool:
        """启动文件服务器"""
        if self.file_server:
            logger.info("[NetworkManager] 启动文件服务器")
            return self.file_server.start()
        else:
            logger.warning("[NetworkManager] file_server 为空，无法启动")
            return False

    def stop_file_server(self):
        """停止文件服务器"""
        if self.file_server:
            logger.info("[NetworkManager] 停止文件服务器")
            self.file_server.stop()
        else:
            logger.warning("[NetworkManager] file_server 为空，无法停止")

    def is_file_server_running(self) -> bool:
        result = self.file_server and self.file_server.is_running()
        logger.debug(f"[NetworkManager] 文件服务器运行状态：{result}")
        return result

    def get_file_server_url(self) -> str:
        if self.file_server:
            url = self.file_server.get_server_url()
            logger.debug(f"[NetworkManager] 文件服务器 URL：{url}")
            return url
        else:
            logger.debug("[NetworkManager] file_server 为空，返回空 URL")
            return ""

    def flush_pending_messages(self, client_id: str) -> int:
        if self.message_server:
            count = self.message_server.flush_pending_messages(client_id)
            logger.debug(f"[NetworkManager] 为 {client_id} 推送 {count} 条离线消息")
            return count
        else:
            logger.warning("[NetworkManager] message_server 为空，无法推送离线消息")
            return 0

    def get_my_id(self) -> str:
        return self.client_mgr.get_my_id()

    def get_my_name(self) -> str:
        return self.client_mgr.get_my_name()

    def get_online_clients(self):
        return self.client_mgr.get_online_clients()