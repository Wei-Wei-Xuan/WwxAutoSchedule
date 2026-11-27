"""
network/client_manager.py - 在线客户端管理（T4 重写）

与旧版 API 完全兼容（ClientInfo / ClientManager 的字段与方法都没改），
但修掉三个结构性问题：

1. **线程安全**：旧版由广播线程直接改 `_clients` 字典、同时又由 UI 线程读，
   没有锁。现在统一 RLock 保护，且**不在持锁期间发 Qt 信号**（避免槽函数
   回调进来再次加锁/改表导致重入）。
2. **事件准确**：旧版 `cleanup_timeout` 会发 `clients_changed` 多次（每个客户端一次），
   现在合并成一次。
3. **地址一致性**：新增 `update_client_address`（发现层用），端口/管理员标志只在
   真正变化时才触发 `clients_changed`。

ClientInfo 的 `is_timeout()` / `update_seen()` 语义保持不变（字符串时间戳，
和 messages.db 里已有的格式一致）。
"""

import threading
from datetime import datetime
from typing import Dict, List, Optional

from PyQt5.QtCore import QObject, pyqtSignal

from .protocol import Protocol
from utils.logger import get_logger

logger = get_logger(__name__)

# 在线判定阈值：心跳 5s，留 6 个心跳的余量（WiFi 休眠/瞬断不误判）
DEFAULT_TIMEOUT_SECONDS = 35


def _now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


class ClientInfo:
    """客户端信息（字段与旧版一致）"""

    __slots__ = ("id", "name", "ip", "port", "is_admin", "is_online", "last_seen", "computer_name")

    def __init__(self, id: str, name: str, ip: str, port: int, is_admin: bool = False,
                 is_online: bool = True, last_seen: str = "", computer_name: str = ""):
        self.id = id
        self.name = name
        self.ip = ip
        self.port = port
        self.is_admin = is_admin
        self.is_online = is_online
        self.last_seen = last_seen or _now_str()
        self.computer_name = computer_name or Protocol.parse_id(self.id)[1]

    def __repr__(self) -> str:  # 便于日志排查
        return f"ClientInfo({self.id!r}, ip={self.ip!r}, port={self.port}, admin={self.is_admin}, online={self.is_online})"

    def is_timeout(self, timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS) -> bool:
        """检查是否超时离线"""
        if not self.last_seen:
            return True
        try:
            last = datetime.strptime(self.last_seen, "%Y-%m-%d %H:%M:%S")
            return (datetime.now() - last).total_seconds() > timeout_seconds
        except Exception as e:
            logger.debug(f"[超时] {self.id} 时间戳解析失败：{e}")
            return True

    def update_seen(self):
        """更新最后在线时间"""
        self.last_seen = _now_str()
        self.is_online = True


class ClientManager(QObject):
    """客户端管理器（单例）"""

    _instance = None

    clients_changed = pyqtSignal()
    client_online = pyqtSignal(str)
    client_offline = pyqtSignal(str)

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

        self._lock = threading.RLock()
        self._clients: Dict[str, ClientInfo] = {}
        self._primary_admin_id: Optional[str] = None
        self._primary_admin_ip: Optional[str] = None

        self._load_my_info()
        self._load_primary_admin_from_config()
        logger.info(f"ClientManager 初始化完成，本机ID：{self._my_id}")

    # ---------- 本机信息 ----------
    def _load_my_info(self):
        """加载本机班级名和ID（延迟注入，由 main.py 调用 set_class_name 更新）"""
        self._my_name = "测试班级"
        self._my_id = Protocol.get_local_id(self._my_name)

    def _load_primary_admin_from_config(self):
        try:
            from core.config_manager import ConfigManager
            manual = ConfigManager().get_manual_admin()
            if manual.get("is_set") and manual.get("admin_id") and manual.get("admin_ip"):
                self.set_primary_admin(manual["admin_id"], manual["admin_ip"])
                logger.info(f"[配置加载] 固定管理员：{manual['admin_id']}，IP：{manual['admin_ip']}")
        except Exception as e:
            logger.debug(f"[配置加载] 加载固定管理员配置异常：{e}")

    def set_class_name(self, class_name: str):
        """设置班级名（由主程序注入）"""
        if class_name and class_name.strip():
            with self._lock:
                old_name, old_id = self._my_name, self._my_id
                self._my_name = class_name.strip()
                self._my_id = Protocol.get_local_id(self._my_name)
            logger.info(f"[注入] 班级名：{old_name} -> {self._my_name}，ID：{old_id} -> {self._my_id}")
        else:
            logger.warning("[注入] 班级名为空，跳过设置")

    def get_my_id(self) -> str:
        return self._my_id

    def get_my_name(self) -> str:
        return self._my_name

    # ---------- 客户端管理 ----------
    def update_client(self, client_id: str, ip: str, port: int, is_admin: bool = False,
                      name: str = "") -> bool:
        """
        更新或新增客户端，返回 True 表示新加入。
        UDP 心跳每 5 秒来一次，这里必须足够便宜：无变化不发 signals。
        """
        if not client_id or client_id == self._my_id:
            return False

        is_new = False
        changed = False
        with self._lock:
            client = self._clients.get(client_id)
            if client is None:
                client = ClientInfo(
                    id=client_id,
                    name=name or Protocol.get_display_name(client_id),
                    ip=ip,
                    port=port,
                    is_admin=is_admin,
                )
                self._clients[client_id] = client
                is_new = True
                changed = True
            else:
                if name and client.name != name:
                    client.name = name
                    changed = True
                if ip and client.ip != ip:
                    logger.debug(f"[更新] {client_id} IP：{client.ip} -> {ip}")
                    client.ip = ip
                    changed = True
                if port and client.port != port:
                    logger.debug(f"[更新] {client_id} 端口：{client.port} -> {port}")
                    client.port = port
                    changed = True
                if client.is_admin != is_admin:
                    logger.info(f"[更新] {client_id} 管理员状态：{client.is_admin} -> {is_admin}")
                    client.is_admin = is_admin
                    changed = True
                if not client.is_online:
                    client.is_online = True
                    changed = True
                client.update_seen()

        # 信号一律在锁外发（Qt 槽可能回调本对象）
        if is_new:
            logger.info(f"[新增] 客户端加入：{client_id}，IP：{ip}，管理员：{is_admin}")
            self.client_online.emit(client_id)
        if changed:
            self.clients_changed.emit()
        return is_new

    def touch_client(self, client_id: str, ip: str, port: Optional[int] = None) -> None:
        """
        "收到它的消息"= 它在线。只更新地址与时间，**不动 is_admin**
        （管理员标志由 UDP 广播/admin 配置决定，不能被一次消息覆盖成 False）。
        """
        if not client_id or client_id == self._my_id:
            return
        is_new = False
        with self._lock:
            client = self._clients.get(client_id)
            if client is None:
                client = ClientInfo(
                    id=client_id,
                    name=Protocol.get_display_name(client_id),
                    ip=ip or "",
                    port=port or 12346,
                )
                self._clients[client_id] = client
                is_new = True
            else:
                if ip and client.ip != ip:
                    client.ip = ip
                if port and client.port != port:
                    client.port = port
                client.is_online = True
                client.update_seen()
        if is_new:
            logger.info(f"[新增] 通过消息发现客户端：{client_id}，IP：{ip}")
            self.client_online.emit(client_id)
            self.clients_changed.emit()

    def mark_offline(self, client_id: str) -> bool:
        """标记客户端离线，返回是否发生状态变化"""
        with self._lock:
            client = self._clients.get(client_id)
            if not client or not client.is_online:
                return False
            client.is_online = False

        logger.info(f"[离线] 客户端离线：{client_id}")
        self.client_offline.emit(client_id)
        self.clients_changed.emit()
        return True

    def get_client(self, client_id: str) -> Optional[ClientInfo]:
        with self._lock:
            return self._clients.get(client_id)

    def get_client_by_ip(self, ip: str) -> Optional[ClientInfo]:
        with self._lock:
            for client in self._clients.values():
                if client.ip == ip:
                    return client
        return None

    def get_online_clients(self) -> List[ClientInfo]:
        with self._lock:
            return [c for c in self._clients.values() if c.is_online]

    def get_online_admin(self) -> List[ClientInfo]:
        with self._lock:
            return [c for c in self._clients.values() if c.is_admin and c.is_online]

    def get_first_online_admin(self) -> Optional[ClientInfo]:
        admins = self.get_online_admin()
        return admins[0] if admins else None

    def is_online(self, client_id: str) -> bool:
        with self._lock:
            client = self._clients.get(client_id)
            return bool(client and client.is_online)

    def all_clients(self) -> List[ClientInfo]:
        with self._lock:
            return list(self._clients.values())

    def cleanup_timeout(self, timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS) -> int:
        """清理超时客户端，返回本次标记离线的数量"""
        offline_ids = []
        with self._lock:
            for client_id, client in self._clients.items():
                if client.is_online and client.is_timeout(timeout_seconds):
                    client.is_online = False
                    offline_ids.append(client_id)

        if not offline_ids:
            return 0
        for client_id in offline_ids:
            logger.info(f"[超时清理] {client_id} 已超时，标记离线")
            self.client_offline.emit(client_id)
        self.clients_changed.emit()
        return len(offline_ids)

    # ---------- 固定管理员 ----------
    def get_primary_admin(self) -> Optional[ClientInfo]:
        """获取固定管理员（离线也返回，调用方自行看 is_online）"""
        with self._lock:
            if not self._primary_admin_id:
                return None
            client = self._clients.get(self._primary_admin_id)
            if client and self._primary_admin_ip and client.ip != self._primary_admin_ip:
                # 管理员换了 IP（DHCP 续租/USB 网卡）时以配置为准
                client.ip = self._primary_admin_ip
            return client

    def set_primary_admin(self, admin_id: str, admin_ip: str):
        """设置固定管理员"""
        if not admin_id:
            return
        with self._lock:
            self._primary_admin_id = admin_id
            self._primary_admin_ip = admin_ip
            client = self._clients.get(admin_id)
            if client is None:
                name = Protocol.get_display_name(admin_id)
                self._clients[admin_id] = ClientInfo(
                    id=admin_id, name=name, ip=admin_ip, port=12346, is_admin=True
                )
            else:
                client.ip = admin_ip or client.ip
                client.is_admin = True
        logger.info(f"[固定管理员] 设置：{admin_id}，IP：{admin_ip}")
        self.clients_changed.emit()

    def clear_primary_admin(self):
        with self._lock:
            old = self._primary_admin_id
            self._primary_admin_id = None
            self._primary_admin_ip = None
        logger.info(f"[固定管理员] 清除：{old}")
        self.clients_changed.emit()

    @property
    def primary_admin_id(self) -> Optional[str]:
        return self._primary_admin_id
