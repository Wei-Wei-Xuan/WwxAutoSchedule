"""
net_all.py - 完整网络模块单文件（精简版）
去掉：AES-GCM加密、HMAC签名、ACK确认重传、密钥派生
保留：UDP广播发现、TCP主动连接、离线消息队列、消息存储、管理员认证、UI
新增：手动设置唯一管理员、管理员状态广播、广播确认应答、消息同步框架
"""

import os
import sys
import json
import uuid
import socket
import threading
import time
import hashlib
import sqlite3
import http.server
import socketserver
import subprocess
import shutil
import re
from datetime import datetime
from typing import Optional, Dict, Any, List
from dataclasses import dataclass, asdict
from enum import Enum
from urllib.parse import urlparse, unquote


from PyQt5.QtCore import Qt, QObject, pyqtSignal, QTimer, QEvent, QSize
from PyQt5.QtWidgets import (
    QApplication, QDialog, QVBoxLayout, QHBoxLayout, QWidget,
    QLabel, QPushButton, QListWidget, QListWidgetItem, QTextEdit,
    QLineEdit, QSplitter, QFileDialog, QMessageBox, QProgressDialog,
    QSizePolicy
)
from PyQt5.QtGui import QFont, QTextCursor

# ============================================================
# 日志
# ============================================================
import logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s | %(levelname)-8s | %(name)s | %(message)s')
logger = logging.getLogger("net")


# ============================================================
# 1. 协议定义
# ============================================================
class MessageType(Enum):
    ANNOUNCE = "announce"
    HEARTBEAT = "heartbeat"
    MESSAGE = "message"
    BROADCAST = "broadcast"
    ADMIN_SYNC_REQUEST = "admin_sync_request"
    ADMIN_SYNC_RESPONSE = "admin_sync_response"
    ADMIN_LOG_REQUEST = "admin_log_request"
    ADMIN_LOG_RESPONSE = "admin_log_response"
    UPDATE_AVAILABLE = "update_available"
    UPDATE_MANIFEST_REQUEST = "update_manifest_request"
    UPDATE_MANIFEST_RESPONSE = "update_manifest_response"
    UPDATE_FILE_REQUEST = "update_file_request"
    UPDATE_FILE_RESPONSE = "update_file_response"
    STATUS = "status"
    # ===== 新增消息类型 =====
    ADMIN_SET_REQUEST = "admin_set_request"      # 申请成为管理员
    ADMIN_SET_CONFIRM = "admin_set_confirm"      # 确认设置成功（全网同步）
    ADMIN_UNSET = "admin_unset"                  # 取消管理员（全网同步）
    ADMIN_STATUS = "admin_status"                # 管理员状态广播（持续发送）
    ADMIN_BROADCAST = "admin_broadcast"          # 管理员发送的通知/广播
    BROADCAST_ACK = "broadcast_ack"              # 客户端收到广播的确认回复


@dataclass
class Message:
    type: str
    sender_id: str
    sender_name: str
    target_id: str
    content: Any
    timestamp: str
    message_id: str

    @classmethod
    def create(cls, msg_type: MessageType, sender_id: str, sender_name: str, target_id: str,
               content: Any, timestamp: Optional[str] = None, message_id: Optional[str] = None):
        return cls(
            type=msg_type.value,
            sender_id=sender_id,
            sender_name=sender_name,
            target_id=target_id,
            content=content,
            timestamp=timestamp or datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            message_id=message_id or str(uuid.uuid4())
        )

    def to_json(self) -> str:
        return json.dumps(asdict(self), ensure_ascii=False)

    @classmethod
    def from_json(cls, json_str: str) -> "Message":
        data = json.loads(json_str)
        return cls(**data)

    def is_broadcast(self) -> bool:
        return self.target_id == "all"

    def is_for_me(self, my_id: str) -> bool:
        return self.target_id == "all" or self.target_id == my_id


class Protocol:
    @staticmethod
    def get_local_id(class_name: str, computer_name: str = None) -> str:
        computer_name = computer_name or os.environ.get("COMPUTERNAME", "UNKNOWN")
        return f"{class_name}@{computer_name}"

    @staticmethod
    def parse_id(full_id: str) -> tuple:
        if "@" in full_id:
            return full_id.split("@", 1)
        return full_id, ""

    @staticmethod
    def get_display_name(full_id: str) -> str:
        return Protocol.parse_id(full_id)[0]


# ============================================================
# 2. 配置管理器
# ============================================================
class ConfigManager:
    _instance = None
    _config = {
        "class_name": "测试班级",
        "network": {"is_admin_computer": False, "first_admin_ip": ""},
        # ===== 新增：手动管理员配置 =====
        "manual_admin": {
            "is_set": False,
            "admin_id": "",
            "admin_ip": "",
            "set_time": "",
            "config_version": 0
        }
    }

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    def __init__(self):
        self._config = self._config

    def get_class_name(self):
        return self._config.get("class_name", "测试班级")

    def get(self, key, default=None):
        parts = key.split('.')
        val = self._config
        for p in parts:
            if isinstance(val, dict) and p in val:
                val = val[p]
            else:
                return default
        return val

    def update(self, data):
        def merge(d, u):
            for k, v in u.items():
                if isinstance(v, dict) and k in d and isinstance(d[k], dict):
                    merge(d[k], v)
                else:
                    d[k] = v
        merge(self._config, data)
        return True

    # ===== 新增：手动管理员相关方法 =====
    def get_manual_admin(self) -> dict:
        """获取手动设置的管理员信息"""
        return self._config.get("manual_admin", {})

    def set_manual_admin(self, admin_id: str, admin_ip: str) -> bool:
        """设置手动管理员（同时 config_version += 1）"""
        current = self.get_manual_admin()
        new_version = current.get("config_version", 0) + 1
        self._config["manual_admin"] = {
            "is_set": True,
            "admin_id": admin_id,
            "admin_ip": admin_ip,
            "set_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "config_version": new_version
        }
        logger.info(f"[ConfigManager] 手动管理员已设置: {admin_id} (版本 {new_version})")
        return True

    def clear_manual_admin(self) -> bool:
        """清除手动管理员设置（同时 config_version += 1）"""
        current = self.get_manual_admin()
        new_version = current.get("config_version", 0) + 1
        self._config["manual_admin"] = {
            "is_set": False,
            "admin_id": "",
            "admin_ip": "",
            "set_time": "",
            "config_version": new_version
        }
        logger.info(f"[ConfigManager] 手动管理员已清除 (版本 {new_version})")
        return True

    def get_config_version(self) -> int:
        """获取当前配置版本号"""
        return self._config.get("manual_admin", {}).get("config_version", 0)


# ============================================================
# 3. 客户端管理
# ============================================================
@dataclass
class ClientInfo:
    id: str
    name: str
    ip: str
    port: int
    is_admin: bool = False
    is_online: bool = True
    last_seen: str = ""
    computer_name: str = ""

    def __post_init__(self):
        if not self.last_seen:
            self.last_seen = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        if not self.computer_name:
            _, self.computer_name = Protocol.parse_id(self.id)

    def is_timeout(self, timeout_seconds: int = 90) -> bool:
        if not self.last_seen:
            return True
        try:
            last = datetime.strptime(self.last_seen, "%Y-%m-%d %H:%M:%S")
            return (datetime.now() - last).total_seconds() > timeout_seconds
        except Exception:
            return True

    def update_seen(self):
        self.last_seen = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self.is_online = True


class ClientManager(QObject):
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
        if self._initialized:
            return
        super().__init__()
        self._initialized = True
        self._clients: Dict[str, ClientInfo] = {}
        self.config_mgr = ConfigManager()
        self._load_my_info()
        # ===== 新增：固定管理员信息 =====
        self._primary_admin_id: Optional[str] = None
        self._primary_admin_ip: Optional[str] = None
        logger.info(f"客户端管理器初始化，本地ID：{self._my_id}")

    def _load_my_info(self):
        class_name = self.config_mgr.get_class_name() or "未知班级"
        computer_name = os.environ.get("COMPUTERNAME", "UNKNOWN")
        self._my_name = class_name
        self._my_id = Protocol.get_local_id(class_name, computer_name)

    def get_my_id(self) -> str:
        return self._my_id

    def get_my_name(self) -> str:
        return self._my_name

    def update_client(self, client_id: str, ip: str, port: int, is_admin: bool = False) -> bool:
        if client_id == self._my_id:
            return False

        if client_id in self._clients:
            client = self._clients[client_id]
            changed = False
            if client.ip != ip:
                client.ip = ip
                changed = True
            if client.port != port:
                client.port = port
                changed = True
            if client.is_admin != is_admin:
                client.is_admin = is_admin
                changed = True
            client.is_online = True
            client.update_seen()
            if changed:
                self.clients_changed.emit()
            logger.info(f"[ClientManager] 更新客户端 {client_id}，管理员：{is_admin}")
            return False
        else:
            name = Protocol.get_display_name(client_id)
            client = ClientInfo(id=client_id, name=name, ip=ip, port=port, is_admin=is_admin)
            self._clients[client_id] = client
            self.client_online.emit(client_id)
            self.clients_changed.emit()
            logger.info(f"[ClientManager] 新客户端加入：{client_id}，管理员：{is_admin}")
            return True

    def mark_offline(self, client_id: str):
        if client_id in self._clients:
            self._clients[client_id].is_online = False
            self.clients_changed.emit()

    def get_client(self, client_id: str) -> Optional[ClientInfo]:
        return self._clients.get(client_id)

    def get_online_clients(self) -> List[ClientInfo]:
        return [c for c in self._clients.values() if c.is_online]

    def get_online_admin(self) -> List[ClientInfo]:
        return [c for c in self._clients.values() if c.is_admin and c.is_online]

    def get_first_online_admin(self) -> Optional[ClientInfo]:
        admins = self.get_online_admin()
        return admins[0] if admins else None

    def is_online(self, client_id: str) -> bool:
        client = self._clients.get(client_id)
        return client is not None and client.is_online

    def cleanup_timeout(self, timeout_seconds: int = 90):
        for client_id, client in list(self._clients.items()):
            if client.is_online and client.is_timeout(timeout_seconds):
                client.is_online = False
                self.client_offline.emit(client_id)
                self.clients_changed.emit()

    # ===== 新增：固定管理员相关方法 =====
    def get_primary_admin(self) -> Optional[ClientInfo]:
        """获取固定管理员信息（优先于自动发现）"""
        if self._primary_admin_id:
            client = self.get_client(self._primary_admin_id)
            if client and client.is_online:
                # 更新IP（可能变化）
                if self._primary_admin_ip and client.ip != self._primary_admin_ip:
                    client.ip = self._primary_admin_ip
                return client
            # 如果固定管理员不在线，但本地有记录，仍然返回（供UI显示离线状态）
            return client if client else None
        return None

    def set_primary_admin(self, admin_id: str, admin_ip: str):
        """设置固定管理员"""
        self._primary_admin_id = admin_id
        self._primary_admin_ip = admin_ip
        # 确保该客户端存在于 _clients 中（如果还没有，创建一个临时记录）
        if admin_id not in self._clients:
            name = Protocol.get_display_name(admin_id)
            client = ClientInfo(id=admin_id, name=name, ip=admin_ip, port=12346, is_admin=True)
            self._clients[admin_id] = client
        else:
            self._clients[admin_id].ip = admin_ip
            self._clients[admin_id].is_admin = True
        self.clients_changed.emit()
        logger.info(f"[ClientManager] 固定管理员已设置: {admin_id} (IP: {admin_ip})")

    def clear_primary_admin(self):
        """清除固定管理员"""
        self._primary_admin_id = None
        self._primary_admin_ip = None
        self.clients_changed.emit()
        logger.info("[ClientManager] 固定管理员已清除")


# ============================================================
# 4. UDP广播（无签名，纯明文）
# ============================================================
class BroadcastServer(QObject):
    _instance = None
    broadcast_received = pyqtSignal(Message)
    BROADCAST_PORT = 12345
    BROADCAST_ADDRESS = "255.255.255.255"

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
        self.config_mgr = ConfigManager()
        self.client_mgr = ClientManager()
        self._running = False
        self._socket: Optional[socket.socket] = None
        self._listen_thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._heartbeat_timer = QTimer()
        self._heartbeat_timer.timeout.connect(self._send_heartbeat)
        self._heartbeat_timer.start(5000)
        self._cleanup_timer = QTimer()
        self._cleanup_timer.timeout.connect(self._cleanup_clients)
        self._cleanup_timer.start(30000)
        self._my_id = self.client_mgr.get_my_id()
        self._my_name = self.client_mgr.get_my_name()
        self._local_ip = self._get_local_ip()
        self._subnet_broadcast = self._get_subnet_broadcast()
        # ===== 新增：管理员状态广播定时器 =====
        self._admin_status_timer = QTimer()
        self._admin_status_timer.timeout.connect(self._send_admin_status)
        self._admin_status_timer.start(5000)  # 每5秒一次
        self.start()
        logger.info(f"广播服务器初始化完成，ID：{self._my_id}，IP：{self._local_ip}")

    def start(self):
        if self._running:
            return
        try:
            self._socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            self._socket.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            self._socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            self._socket.bind(('', self.BROADCAST_PORT))
            self._socket.settimeout(1.0)
            self._running = True
            self._stop_event.clear()
            self._listen_thread = threading.Thread(target=self._listen_loop, daemon=True)
            self._listen_thread.start()
            self._send_announce("online")
            logger.info("UDP广播服务已启动")
            return True
        except Exception as e:
            logger.error(f"启动广播服务失败：{e}", exc_info=True)
            return False

    def stop(self):
        if not self._running:
            return
        self._running = False
        self._stop_event.set()
        self._send_announce("offline")
        if self._socket:
            try:
                self._socket.close()
            except Exception:
                pass
        self._heartbeat_timer.stop()
        self._cleanup_timer.stop()
        self._admin_status_timer.stop()
        logger.info("UDP广播服务已停止")

    def _listen_loop(self):
        while self._running and not self._stop_event.is_set():
            try:
                data, addr = self._socket.recvfrom(4096)
                self._process_broadcast(data, addr)
            except socket.timeout:
                continue
            except Exception as e:
                if self._running:
                    logger.error(f"接收广播失败：{e}", exc_info=True)

    def _process_broadcast(self, data: bytes, addr: tuple):
        try:
            msg = Message.from_json(data.decode('utf-8'))
            # 忽略自己发送的消息
            if msg.sender_id == self._my_id:
                return

            # 处理 ANNOUNCE 消息（原有逻辑）
            if msg.type == MessageType.ANNOUNCE.value:
                content = msg.content
                if isinstance(content, dict):
                    status = content.get("status", "online")
                    port = content.get("port", 12346)
                    is_admin = content.get("is_admin", False)
                    if status == "offline":
                        self.client_mgr.mark_offline(msg.sender_id)
                    else:
                        self.client_mgr.update_client(msg.sender_id, addr[0], port, is_admin)
                    self.broadcast_received.emit(msg)
                return

            # ===== 新增：处理管理员相关消息 =====
            if msg.type == MessageType.ADMIN_SET_CONFIRM.value:
                # 收到管理员设置确认
                content = msg.content
                if isinstance(content, dict):
                    admin_id = content.get("admin_id")
                    admin_ip = content.get("admin_ip")
                    config_version = content.get("config_version", 0)
                    if admin_id and admin_ip:
                        # 更新本地固定管理员
                        self.client_mgr.set_primary_admin(admin_id, admin_ip)
                        # 更新配置版本
                        local_version = self.config_mgr.get_config_version()
                        if config_version > local_version:
                            self.config_mgr.set_manual_admin(admin_id, admin_ip)
                        self.broadcast_received.emit(msg)
                return

            if msg.type == MessageType.ADMIN_UNSET.value:
                # 收到管理员取消
                self.client_mgr.clear_primary_admin()
                # 如果本地配置也是该管理员，清除
                manual = self.config_mgr.get_manual_admin()
                if manual.get("is_set") and manual.get("admin_id") == msg.sender_id:
                    self.config_mgr.clear_manual_admin()
                self.broadcast_received.emit(msg)
                return

            if msg.type == MessageType.ADMIN_STATUS.value:
                # 收到管理员状态广播
                content = msg.content
                if isinstance(content, dict):
                    admin_id = content.get("admin_id")
                    admin_ip = content.get("admin_ip")
                    config_version = content.get("config_version", 0)
                    latest_update = content.get("latest_update", "")
                    broadcast_history = content.get("broadcast_history", [])
                    # 更新固定管理员信息（如果比自己新）
                    local_version = self.config_mgr.get_config_version()
                    if config_version > local_version and admin_id:
                        self.client_mgr.set_primary_admin(admin_id, admin_ip)
                        self.config_mgr.set_manual_admin(admin_id, admin_ip)
                        # 如果有新版本，触发更新检查
                        if latest_update:
                            # 这里可以触发更新检查，暂时略
                            pass
                    self.broadcast_received.emit(msg)
                return

            if msg.type == MessageType.ADMIN_BROADCAST.value:
                # 收到管理员广播消息
                # 转发给 UI（通过信号）
                self.broadcast_received.emit(msg)
                # 自动回复 ACK
                self._send_broadcast_ack(msg)
                return

            if msg.type == MessageType.BROADCAST_ACK.value:
                # 收到广播确认
                self.broadcast_received.emit(msg)
                return

        except Exception as e:
            logger.error(f"处理广播包失败：{e}", exc_info=True)

    def _send_broadcast(self, message: Message):
        if not self._socket:
            return
        try:
            data = message.to_json().encode('utf-8')
            targets = [self.BROADCAST_ADDRESS]
            if self._subnet_broadcast and self._subnet_broadcast != self.BROADCAST_ADDRESS:
                targets.append(self._subnet_broadcast)
            if self._local_ip and self._local_ip != "127.0.0.1":
                parts = self._local_ip.split('.')
                if len(parts) == 4:
                    bc = f"{parts[0]}.{parts[1]}.{parts[2]}.255"
                    if bc not in targets:
                        targets.append(bc)
            for target in targets:
                try:
                    self._socket.sendto(data, (target, self.BROADCAST_PORT))
                except Exception:
                    pass
        except Exception as e:
            logger.error(f"发送广播失败：{e}", exc_info=True)

    def _send_announce(self, status: str = "online"):
        try:
            admin_auth = AdminAuth()
            admin_status = admin_auth.is_admin_mode
            logger.info(f"[广播] 发送宣告，管理员状态：{admin_status}")
            msg = Message.create(MessageType.ANNOUNCE, self._my_id, self._my_name, "all",
                                {"status": status, "ip": self._local_ip, "port": 12346, "is_admin": admin_status})
            self._send_broadcast(msg)
        except Exception as e:
            logger.error(f"发送宣告失败：{e}", exc_info=True)

    def _send_heartbeat(self):
        if self._running:
            self._send_announce("online")

    def _cleanup_clients(self):
        if self._running:
            self.client_mgr.cleanup_timeout(90)

    def _get_local_ip(self) -> str:
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
            s.close()
            return ip if ip and ip != "127.0.0.1" else "127.0.0.1"
        except:
            return "127.0.0.1"

    def _get_subnet_broadcast(self) -> str:
        ip = self._local_ip
        if ip and ip != "127.0.0.1":
            parts = ip.split('.')
            if len(parts) == 4:
                return f"{parts[0]}.{parts[1]}.{parts[2]}.255"
        return ""

    # ===== 新增：管理员状态广播 =====
    def _send_admin_status(self):
        """发送管理员状态广播（仅管理员模式）"""
        if not self._running:
            return
        # 检查当前是否为管理员（手动设置或U盘模式）
        manual = self.config_mgr.get_manual_admin()
        admin_auth = AdminAuth()
        if not manual.get("is_set") and not admin_auth.is_admin_mode:
            return  # 不是管理员，不发送

        # 构建状态消息
        admin_id = manual.get("admin_id") if manual.get("is_set") else self._my_id
        admin_ip = manual.get("admin_ip") if manual.get("is_set") else self._local_ip
        config_version = self.config_mgr.get_config_version()

        # 获取广播历史（从 AdminBroadcastManager 获取，暂用空列表占位）
        # 由于 BroadcastServer 无法直接访问 AdminBroadcastManager，我们通过信号传递
        # 这里简化：仅发送基础信息
        content = {
            "admin_id": admin_id,
            "admin_ip": admin_ip,
            "config_version": config_version,
            "latest_update": "",  # 可扩展
            "broadcast_history": []  # 可扩展
        }
        try:
            msg = Message.create(MessageType.ADMIN_STATUS, self._my_id, self._my_name, "all", content)
            self._send_broadcast(msg)
            logger.debug(f"[广播] 发送 ADMIN_STATUS (版本 {config_version})")
        except Exception as e:
            logger.error(f"发送 ADMIN_STATUS 失败：{e}")

    def _send_broadcast_ack(self, broadcast_msg: Message):
        """回复广播确认"""
        try:
            content = broadcast_msg.content
            broadcast_id = content.get("broadcast_id") if isinstance(content, dict) else None
            if not broadcast_id:
                return
            ack_content = {
                "broadcast_id": broadcast_id,
                "client_id": self._my_id,
                "client_name": self._my_name
            }
            msg = Message.create(MessageType.BROADCAST_ACK, self._my_id, self._my_name, broadcast_msg.sender_id, ack_content)
            self._send_broadcast(msg)
        except Exception as e:
            logger.error(f"发送 ACK 失败：{e}")


# ============================================================
# 5. TCP消息服务（无加密、无ACK）
# ============================================================
class MessageServer(QObject):
    _instance = None
    message_received = pyqtSignal(Message)
    client_connected = pyqtSignal(str)
    client_disconnected = pyqtSignal(str)
    TCP_PORT = 12346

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
        self._my_id = self.client_mgr.get_my_id()
        self._running = False
        self._server_socket: Optional[socket.socket] = None
        self._server_thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._connections: Dict[str, socket.socket] = {}
        self._connection_lock = threading.Lock()
        self._pending_messages: Dict[str, list] = {}
        self.start()
        logger.info("TCP消息服务器初始化完成")

    def start(self):
        if self._running:
            return
        try:
            self._server_socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            self._server_socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            self._server_socket.bind(('', self.TCP_PORT))
            self._server_socket.listen(50)
            self._server_socket.settimeout(1.0)
            self._running = True
            self._server_thread = threading.Thread(target=self._accept_loop, daemon=True)
            self._server_thread.start()
            logger.info(f"TCP消息服务器已启动，端口 {self.TCP_PORT}")
        except Exception as e:
            logger.error(f"启动TCP服务器失败：{e}", exc_info=True)

    def stop(self):
        if not self._running:
            return
        self._running = False
        self._stop_event.set()
        with self._connection_lock:
            for sock in list(self._connections.values()):
                try:
                    sock.close()
                except:
                    pass
            self._connections.clear()
        if self._server_socket:
            try:
                self._server_socket.close()
            except:
                pass
        logger.info("TCP消息服务器已停止")

    def _accept_loop(self):
        while self._running and not self._stop_event.is_set():
            try:
                client_sock, addr = self._server_socket.accept()
                threading.Thread(target=self._handle_client, args=(client_sock, addr), daemon=True).start()
            except socket.timeout:
                continue
            except Exception as e:
                if self._running:
                    logger.error(f"接受连接失败：{e}", exc_info=True)

    def _handle_client(self, client_sock: socket.socket, addr: tuple):
        client_id = None
        try:
            client_sock.settimeout(5.0)
            while self._running:
                try:
                    data = client_sock.recv(8192)
                    if not data:
                        break
                    for line in data.decode('utf-8').split('\n'):
                        if not line.strip():
                            continue
                        msg = Message.from_json(line)
                        if not client_id:
                            client_id = msg.sender_id
                            with self._connection_lock:
                                self._connections[client_id] = client_sock
                            self.client_connected.emit(client_id)
                            logger.info(f"[TCP] 客户端连接建立：{client_id}")
                            count = self.flush_pending_messages(client_id)
                            if count > 0:
                                logger.info(f"[TCP] 推送 {count} 条离线消息给 {client_id}")
                        self._process_incoming_message(msg, client_sock)
                except socket.timeout:
                    continue
                except Exception as e:
                    logger.error(f"[TCP] 处理客户端数据异常：{e}")
                    break
        except Exception as e:
            logger.error(f"[TCP] 客户端处理异常：{e}")
        finally:
            if client_id:
                with self._connection_lock:
                    self._connections.pop(client_id, None)
                self.client_disconnected.emit(client_id)
                logger.info(f"[TCP] 客户端断开：{client_id}")
            try:
                client_sock.close()
            except:
                pass

    def _process_incoming_message(self, msg: Message, sock: socket.socket):
        logger.info(f"[消息] 收到消息：{msg.sender_id} -> {msg.target_id}，内容：{msg.content}")

        if msg.target_id == self._my_id or msg.target_id == "all":
            self.message_received.emit(msg)
            logger.info(f"[消息] 触发 message_received 信号")
        else:
            self._forward_message(msg)

    def _forward_message(self, msg: Message):
        target_id = msg.target_id
        if target_id == self._my_id:
            return

        logger.info(f"[转发] 目标ID：{target_id}")

        with self._connection_lock:
            target_sock = self._connections.get(target_id)

        if target_sock:
            logger.info(f"[转发] 目标在线，直接发送")
            self._send_to_socket(target_sock, msg)
        else:
            logger.info(f"[转发] 目标离线，存入离线队列")
            self._pending_messages.setdefault(target_id, []).append(msg)

    def _send_to_socket(self, sock: socket.socket, msg: Message) -> bool:
        try:
            sock.sendall((msg.to_json() + '\n').encode('utf-8'))
            return True
        except Exception as e:
            logger.error(f"发送失败：{e}")
            return False

    def _connect_to_client(self, target_id: str) -> Optional[socket.socket]:
        """主动连接到目标客户端"""
        client_info = self.client_mgr.get_client(target_id)
        if not client_info:
            logger.warning(f"[连接] 目标不存在：{target_id}")
            return None

        if not client_info.is_online:
            logger.warning(f"[连接] 目标不在线：{target_id}")
            return None

        with self._connection_lock:
            if target_id in self._connections:
                return self._connections[target_id]

        try:
            logger.info(f"[连接] 主动连接到 {target_id} ({client_info.ip}:{self.TCP_PORT})")
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.settimeout(5.0)
            sock.connect((client_info.ip, self.TCP_PORT))

            with self._connection_lock:
                self._connections[target_id] = sock
            logger.info(f"[连接] 连接已注册：{target_id}")

            handler = threading.Thread(
                target=self._handle_client,
                args=(sock, (client_info.ip, self.TCP_PORT)),
                daemon=True
            )
            handler.start()

            return sock

        except socket.timeout:
            logger.warning(f"[连接] 连接超时：{target_id}")
            return None
        except ConnectionRefusedError:
            logger.warning(f"[连接] 连接被拒绝（目标未监听）：{target_id}")
            return None
        except Exception as e:
            logger.error(f"[连接] 连接失败 {target_id}：{e}")
            return None

    def send_message(self, msg: Message) -> bool:
        target_id = msg.target_id
        logger.info(f"[发送] 目标ID：{target_id}")

        if target_id == self._my_id:
            self.message_received.emit(msg)
            return True

        if target_id == "all":
            success = True
            with self._connection_lock:
                for sock in list(self._connections.values()):
                    if not self._send_to_socket(sock, msg):
                        success = False
            return success

        if not self.client_mgr.is_online(target_id):
            logger.info(f"[发送] 目标离线，存入队列：{target_id}")
            self._pending_messages.setdefault(target_id, []).append(msg)
            return True

        with self._connection_lock:
            target_sock = self._connections.get(target_id)

        if not target_sock:
            logger.info(f"[发送] 无现有连接，主动连接：{target_id}")
            target_sock = self._connect_to_client(target_id)

        if target_sock:
            if self._send_to_socket(target_sock, msg):
                logger.info(f"[发送] 消息已发送：{target_id}")
                return True
            else:
                logger.warning(f"[发送] 发送失败，存入队列：{target_id}")
                self._pending_messages.setdefault(target_id, []).append(msg)
                return True
        else:
            logger.info(f"[发送] 无法连接，存入队列：{target_id}")
            self._pending_messages.setdefault(target_id, []).append(msg)
            return True

    def flush_pending_messages(self, client_id: str) -> int:
        with self._connection_lock:
            sock = self._connections.get(client_id)
        if not sock:
            return 0
        pending = self._pending_messages.pop(client_id, [])
        count = 0
        for msg in pending:
            if self._send_to_socket(sock, msg):
                count += 1
        return count


# ============================================================
# 6. HTTP文件服务
# ============================================================
class FileServerHandler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        self.base_dir = os.path.join(os.environ.get('APPDATA', '.'), 'WwxAutoSchedule', 'update')
        super().__init__(*args, **kwargs)

    def do_GET(self):
        try:
            parsed = urlparse(self.path)
            path = unquote(parsed.path)
            if path.startswith('/'):
                path = path[1:]
            if '..' in path:
                self.send_error(403)
                return
            full = os.path.join(self.base_dir, path)
            if os.path.isdir(full):
                self._list_directory(full)
                return
            if os.path.isfile(full):
                self._serve_file_with_range(full)
                return
            self.send_error(404)
        except Exception as e:
            self.send_error(500, str(e))

    def _list_directory(self, dir_path):
        try:
            files = []
            for name in os.listdir(dir_path):
                full = os.path.join(dir_path, name)
                if os.path.isfile(full):
                    files.append({"name": name, "size": os.path.getsize(full), "type": "file"})
                else:
                    files.append({"name": name, "type": "dir"})
            resp = json.dumps({"files": files})
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Accept-Ranges", "bytes")
            self.end_headers()
            self.wfile.write(resp.encode('utf-8'))
        except Exception:
            self.send_error(500)

    def _serve_file_with_range(self, file_path):
        try:
            size = os.path.getsize(file_path)
            range_header = self.headers.get('Range')
            if not range_header:
                with open(file_path, 'rb') as f:
                    content = f.read()
                self.send_response(200)
                self.send_header("Content-Length", str(len(content)))
                self.send_header("Accept-Ranges", "bytes")
                self.end_headers()
                self.wfile.write(content)
                return
            start, end = 0, size - 1
            parts = range_header.replace('bytes=', '').split('-')
            if parts[0]:
                start = int(parts[0])
            if parts[1]:
                end = int(parts[1])
            if start >= size or end >= size or start > end:
                self.send_error(416)
                return
            length = end - start + 1
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.send_header("Content-Length", str(length))
            self.send_header("Accept-Ranges", "bytes")
            self.end_headers()
            with open(file_path, 'rb') as f:
                f.seek(start)
                remaining = length
                while remaining:
                    chunk = f.read(min(8192, remaining))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    remaining -= len(chunk)
        except Exception:
            self.send_error(500)


class FileServer(QObject):
    _instance = None
    server_started = pyqtSignal()
    server_stopped = pyqtSignal()
    HTTP_PORT = 12347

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
        self._running = False
        self._server: Optional[socketserver.TCPServer] = None
        self._server_thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._last_request_time = datetime.now()
        self._auto_shutdown_timer = None
        logger.info("HTTP文件服务器初始化完成")

    def start(self) -> bool:
        if self._running:
            return True
        try:
            update_dir = os.path.join(os.environ.get('APPDATA', '.'), 'WwxAutoSchedule', 'update')
            os.makedirs(update_dir, exist_ok=True)
            self._server = socketserver.TCPServer(('', self.HTTP_PORT), FileServerHandler)
            self._server.timeout = 1.0
            self._running = True
            self._server_thread = threading.Thread(target=self._serve_loop, daemon=True)
            self._server_thread.start()
            self.server_started.emit()
            self._start_auto_shutdown_timer()
            return True
        except Exception as e:
            logger.error(f"启动HTTP服务器失败：{e}", exc_info=True)
            return False

    def stop(self):
        if not self._running:
            return
        self._running = False
        self._stop_event.set()
        if self._server:
            self._server.shutdown()
            self._server.server_close()
        if self._auto_shutdown_timer:
            self._auto_shutdown_timer.cancel()
        self.server_stopped.emit()

    def _serve_loop(self):
        while self._running and not self._stop_event.is_set():
            try:
                self._server.handle_request()
                self._last_request_time = datetime.now()
            except socket.timeout:
                continue
            except Exception:
                pass

    def _start_auto_shutdown_timer(self):
        def check():
            if not self._running:
                return
            if (datetime.now() - self._last_request_time).total_seconds() > 600:
                self.stop()
            else:
                self._auto_shutdown_timer = threading.Timer(30, check)
                self._auto_shutdown_timer.daemon = True
                self._auto_shutdown_timer.start()
        self._auto_shutdown_timer = threading.Timer(30, check)
        self._auto_shutdown_timer.daemon = True
        self._auto_shutdown_timer.start()

    def is_running(self) -> bool:
        return self._running

    def get_server_url(self) -> str:
        try:
            ip = socket.gethostbyname(socket.gethostname())
            return f"http://{ip}:{self.HTTP_PORT}/"
        except:
            return f"http://127.0.0.1:{self.HTTP_PORT}/"


# ============================================================
# 7. 网络管理器
# ============================================================
class NetworkManager(QObject):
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
        self.broadcast = None
        self.message_server = None
        self.file_server = None
        try:
            self.broadcast = BroadcastServer()
        except Exception as e:
            logger.error(f"广播初始化失败：{e}")
        try:
            self.message_server = MessageServer()
        except Exception as e:
            logger.error(f"消息服务器初始化失败：{e}")
        try:
            self.file_server = FileServer()
        except Exception as e:
            logger.error(f"文件服务器初始化失败：{e}")
        if self.message_server:
            self.message_server.message_received.connect(self._on_message_received)
        logger.info("网络管理器初始化完成")

    def start(self):
        logger.info("网络服务已启动")

    def stop(self):
        if self.broadcast:
            self.broadcast.stop()
        if self.message_server:
            self.message_server.stop()
        if self.file_server:
            self.file_server.stop()
        self.network_stopped.emit()
        logger.info("所有网络服务已停止")

    def _on_message_received(self, msg):
        logger.info(f"[网络管理器] 收到消息：{msg.sender_id} -> {msg.target_id}")
        self.message_received.emit(msg)

    def send_message(self, msg) -> bool:
        return self.message_server.send_message(msg) if self.message_server else False

    def start_file_server(self) -> bool:
        return self.file_server.start() if self.file_server else False

    def stop_file_server(self):
        if self.file_server:
            self.file_server.stop()

    def is_file_server_running(self) -> bool:
        return self.file_server and self.file_server.is_running()

    def get_file_server_url(self) -> str:
        return self.file_server.get_server_url() if self.file_server else ""

    def flush_pending_messages(self, client_id: str) -> int:
        return self.message_server.flush_pending_messages(client_id) if self.message_server else 0

    def get_my_id(self) -> str:
        return self.client_mgr.get_my_id()

    def get_my_name(self) -> str:
        return self.client_mgr.get_my_name()

    def get_online_clients(self):
        return self.client_mgr.get_online_clients()


# ============================================================
# 8. 管理员认证
# ============================================================
class AdminAuth(QObject):
    _instance = None
    admin_status_changed = pyqtSignal(bool)
    admin_activated = pyqtSignal()
    admin_deactivated = pyqtSignal()
    ADMIN_KEY = "2025010797@wwx"
    KEY_FILE_NAME = "课表.txt"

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
        self.config_mgr = ConfigManager()
        self._is_admin_mode = False
        self._valid_key_drives = []
        self._scan_timer = QTimer()
        self._scan_timer.timeout.connect(self._scan_drives)
        self._scan_timer.start(2000)
        self._is_admin_computer = self.config_mgr.get("network.is_admin_computer", False)
        logger.info("管理员认证模块初始化完成")

    @property
    def is_admin_mode(self) -> bool:
        return self._is_admin_mode

    @property
    def is_admin_computer(self) -> bool:
        return self._is_admin_computer

    def _scan_drives(self):
        try:
            drives = self._get_removable_drives()
            found = []
            for drive in drives:
                key_path = os.path.join(drive, self.KEY_FILE_NAME)
                if os.path.exists(key_path) and self._verify_key_file(key_path):
                    found.append(drive)
            if self._valid_key_drives and not found:
                self._exit_admin_mode()
            elif not self._valid_key_drives and found:
                self._enter_admin_mode(found[0])
            elif set(self._valid_key_drives) != set(found):
                if found:
                    self._enter_admin_mode(found[0])
                else:
                    self._exit_admin_mode()
            self._valid_key_drives = found
        except Exception as e:
            logger.error(f"扫描U盘失败：{e}")

    def _get_removable_drives(self) -> List[str]:
        drives = []
        for letter in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
            path = f"{letter}:\\"
            if os.path.exists(path) and os.path.isdir(path):
                try:
                    import ctypes
                    if ctypes.windll.kernel32.GetDriveTypeW(path) == 2:
                        drives.append(path)
                except:
                    if path.lower() != "c:\\":
                        drives.append(path)
        return drives

    def _verify_key_file(self, file_path: str) -> bool:
        try:
            with open(file_path, 'r', encoding='utf-8-sig') as f:
                content = f.read().strip()
            content = re.sub(r'[\s\r\n]+', '', content)
            return content == self.ADMIN_KEY
        except:
            return False

    def _enter_admin_mode(self, drive: str):
        if not self._is_admin_mode:
            self._is_admin_mode = True
            self.config_mgr.update({"network.is_admin_computer": True})
            if not self.config_mgr.get("network.first_admin_ip"):
                try:
                    self.config_mgr.update({"network.first_admin_ip": socket.gethostbyname(socket.gethostname())})
                except:
                    pass
            self.admin_status_changed.emit(True)
            self.admin_activated.emit()
            logger.info(f"管理员模式已激活（U盘：{drive}）")

    def _exit_admin_mode(self):
        if self._is_admin_mode:
            self._is_admin_mode = False
            self.admin_status_changed.emit(False)
            self.admin_deactivated.emit()
            logger.info("管理员模式已退出")

    def stop_scanning(self):
        if self._scan_timer:
            self._scan_timer.stop()


# ============================================================
# 9. 消息存储
# ============================================================
class MessageStore:
    _instance = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._initialized = False
        return cls._instance

    def __init__(self):
        if self._initialized:
            return
        self._initialized = True
        data_dir = os.path.join(os.environ.get('APPDATA', '.'), 'WwxAutoSchedule')
        os.makedirs(data_dir, exist_ok=True)
        self._db_path = os.path.join(data_dir, "messages.db")
        self._init_db()
        logger.info(f"消息存储初始化完成：{self._db_path}")

    def _init_db(self):
        conn = None
        try:
            conn = sqlite3.connect(self._db_path, timeout=10)
            cursor = conn.cursor()
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    message_id TEXT UNIQUE NOT NULL,
                    sender_id TEXT NOT NULL,
                    sender_name TEXT NOT NULL,
                    target_id TEXT NOT NULL,
                    content TEXT NOT NULL,
                    timestamp TEXT NOT NULL,
                    is_read INTEGER DEFAULT 0,
                    is_synced INTEGER DEFAULT 0
                )
            """)
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_sender_target ON messages(sender_id, target_id)")
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_timestamp ON messages(timestamp DESC)")
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_is_synced ON messages(is_synced)")
            conn.commit()
        except Exception as e:
            logger.error(f"初始化消息数据库失败：{e}")
        finally:
            if conn:
                conn.close()

    def _get_connection(self):
        return sqlite3.connect(self._db_path, timeout=10)

    def save_message(self, msg: Message) -> bool:
        conn = None
        try:
            conn = self._get_connection()
            cursor = conn.cursor()
            cursor.execute("SELECT 1 FROM messages WHERE message_id = ?", (msg.message_id,))
            if cursor.fetchone():
                return True
            cursor.execute("""
                INSERT INTO messages (message_id, sender_id, sender_name, target_id, content, timestamp, is_read, is_synced)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                msg.message_id, msg.sender_id, msg.sender_name, msg.target_id,
                msg.content if isinstance(msg.content, str) else str(msg.content),
                msg.timestamp, 0, 0
            ))
            conn.commit()
            return True
        except Exception as e:
            logger.error(f"保存消息失败：{e}")
            return False
        finally:
            if conn:
                conn.close()

    def get_messages(self, my_id: str, target_id: Optional[str] = None, limit: int = 100, offset: int = 0) -> List[Dict[str, Any]]:
        conn = None
        try:
            conn = self._get_connection()
            cursor = conn.cursor()
            if target_id:
                cursor.execute("""
                    SELECT message_id, sender_id, sender_name, target_id, content, timestamp, is_read
                    FROM messages
                    WHERE (sender_id = ? AND target_id = ?) OR (sender_id = ? AND target_id = ?)
                    ORDER BY timestamp ASC LIMIT ? OFFSET ?
                """, (my_id, target_id, target_id, my_id, limit, offset))
            else:
                cursor.execute("""
                    SELECT message_id, sender_id, sender_name, target_id, content, timestamp, is_read
                    FROM messages WHERE sender_id = ? OR target_id = ? OR target_id = 'all'
                    ORDER BY timestamp ASC LIMIT ? OFFSET ?
                """, (my_id, my_id, limit, offset))
            rows = cursor.fetchall()
            return [{
                "message_id": r[0], "sender_id": r[1], "sender_name": r[2],
                "target_id": r[3], "content": r[4], "timestamp": r[5], "is_read": bool(r[6])
            } for r in rows]
        except Exception:
            return []
        finally:
            if conn:
                conn.close()

    def get_unread_count(self, my_id: str, target_id: Optional[str] = None) -> int:
        conn = None
        try:
            conn = self._get_connection()
            cursor = conn.cursor()
            if target_id:
                cursor.execute("SELECT COUNT(*) FROM messages WHERE sender_id = ? AND target_id = ? AND is_read = 0", (target_id, my_id))
            else:
                cursor.execute("SELECT COUNT(*) FROM messages WHERE target_id = ? AND is_read = 0", (my_id,))
            return cursor.fetchone()[0]
        except Exception:
            return 0
        finally:
            if conn:
                conn.close()

    def mark_as_read(self, my_id: str, target_id: str) -> bool:
        conn = None
        try:
            conn = self._get_connection()
            cursor = conn.cursor()
            cursor.execute("UPDATE messages SET is_read = 1 WHERE sender_id = ? AND target_id = ? AND is_read = 0", (target_id, my_id))
            conn.commit()
            return True
        except Exception:
            return False
        finally:
            if conn:
                conn.close()

    def mark_as_synced(self, message_ids: List[str]) -> int:
        if not message_ids:
            return 0
        conn = None
        try:
            conn = self._get_connection()
            cursor = conn.cursor()
            placeholders = ",".join(["?"] * len(message_ids))
            cursor.execute(f"UPDATE messages SET is_synced = 1 WHERE message_id IN ({placeholders})", message_ids)
            conn.commit()
            return cursor.rowcount
        except Exception:
            return 0
        finally:
            if conn:
                conn.close()

    def get_unsynced_messages(self, my_id: str, limit: int = 1000) -> List[Dict[str, Any]]:
        conn = None
        try:
            conn = self._get_connection()
            cursor = conn.cursor()
            cursor.execute("""
                SELECT message_id, sender_id, sender_name, target_id, content, timestamp, is_read
                FROM messages WHERE (sender_id = ? OR target_id = ?) AND is_synced = 0
                ORDER BY timestamp ASC LIMIT ?
            """, (my_id, my_id, limit))
            rows = cursor.fetchall()
            return [{
                "message_id": r[0], "sender_id": r[1], "sender_name": r[2],
                "target_id": r[3], "content": r[4], "timestamp": r[5], "is_read": bool(r[6])
            } for r in rows]
        except Exception:
            return []
        finally:
            if conn:
                conn.close()

    # ===== 新增：消息同步方法 =====
    def sync_messages(self, my_id: str, remote_id: str, remote_message_ids: List[str]) -> List[Dict[str, Any]]:
        """同步消息：返回本地有但对方没有的消息"""
        conn = None
        try:
            conn = self._get_connection()
            cursor = conn.cursor()
            # 获取所有与 remote_id 相关的本地消息ID
            cursor.execute("""
                SELECT message_id, sender_id, sender_name, target_id, content, timestamp, is_read
                FROM messages
                WHERE (sender_id = ? AND target_id = ?) OR (sender_id = ? AND target_id = ?)
            """, (my_id, remote_id, remote_id, my_id))
            rows = cursor.fetchall()
            local_ids = [r[0] for r in rows]
            # 找出对方没有的
            missing = []
            for r in rows:
                if r[0] not in remote_message_ids:
                    missing.append({
                        "message_id": r[0],
                        "sender_id": r[1],
                        "sender_name": r[2],
                        "target_id": r[3],
                        "content": r[4],
                        "timestamp": r[5],
                        "is_read": bool(r[6])
                    })
            return missing
        except Exception as e:
            logger.error(f"同步消息失败：{e}")
            return []
        finally:
            if conn:
                conn.close()


# ============================================================
# 10. 更新核心
# ============================================================
class ManifestBuilder:
    @staticmethod
    def build_manifest(source_dir: str, version: str = None) -> Dict[str, Any]:
        if not os.path.isdir(source_dir):
            return {}
        files_info = []
        total_size = 0
        for root, _, files in os.walk(source_dir):
            for file in files:
                file_path = os.path.join(root, file)
                rel_path = os.path.relpath(file_path, source_dir).replace('\\', '/')
                if rel_path == "manifest.json":
                    continue
                try:
                    sha256 = hashlib.sha256()
                    with open(file_path, 'rb') as f:
                        for chunk in iter(lambda: f.read(8192), b''):
                            sha256.update(chunk)
                    size = os.path.getsize(file_path)
                    files_info.append({"path": rel_path, "hash": sha256.hexdigest(), "size": size})
                    total_size += size
                except:
                    pass
        files_info.sort(key=lambda x: x["path"])
        return {
            "version": version or datetime.now().strftime("%Y%m%d_%H%M%S"),
            "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "total_files": len(files_info),
            "total_size": total_size,
            "files": files_info,
            "signature": ""
        }

    @staticmethod
    def sign_manifest(manifest: Dict[str, Any]) -> Dict[str, Any]:
        data = {k: v for k, v in manifest.items() if k != "signature"}
        json_str = json.dumps(data, ensure_ascii=False, sort_keys=True)
        manifest["signature"] = hashlib.sha256(json_str.encode('utf-8')).hexdigest()
        return manifest

    @staticmethod
    def verify_signature(manifest: Dict[str, Any]) -> bool:
        if "signature" not in manifest:
            return False
        sig = manifest["signature"]
        data = {k: v for k, v in manifest.items() if k != "signature"}
        json_str = json.dumps(data, ensure_ascii=False, sort_keys=True)
        return hashlib.sha256(json_str.encode('utf-8')).hexdigest() == sig

    @staticmethod
    def copy_files_to_update_dir(source_dir: str) -> bool:
        try:
            update_dir = os.path.join(os.environ.get('APPDATA', '.'), 'WwxAutoSchedule', 'update')
            if os.path.exists(update_dir):
                shutil.rmtree(update_dir)
            shutil.copytree(source_dir, update_dir)
            return True
        except:
            return False

    @staticmethod
    def prepare_update(source_dir: str, version: str = None) -> Dict[str, Any]:
        if not ManifestBuilder.copy_files_to_update_dir(source_dir):
            return {}
        update_dir = os.path.join(os.environ.get('APPDATA', '.'), 'WwxAutoSchedule', 'update')
        manifest = ManifestBuilder.build_manifest(update_dir, version)
        if manifest:
            manifest = ManifestBuilder.sign_manifest(manifest)
            with open(os.path.join(update_dir, "manifest.json"), 'w', encoding='utf-8') as f:
                json.dump(manifest, f, ensure_ascii=False, indent=2)
        return manifest


class Updater(QObject):
    _instance = None
    update_progress = pyqtSignal(int, int)
    update_status = pyqtSignal(str)
    update_complete = pyqtSignal(bool, str)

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
        self._is_updating = False
        self._cancel_update = False
        self._update_lock = threading.Lock()
        self.UPDATE_DIR = os.path.join(os.environ.get('APPDATA', '.'), 'WwxAutoSchedule', 'update')
        self.DOWNLOAD_DIR = os.path.join(self.UPDATE_DIR, 'download')
        self.BACKUP_DIR = os.path.join(self.UPDATE_DIR, 'backup')
        os.makedirs(self.DOWNLOAD_DIR, exist_ok=True)
        os.makedirs(self.BACKUP_DIR, exist_ok=True)
        logger.info("更新器初始化完成")

    def check_for_updates(self, manifest: Dict[str, Any], server_url: str):
        """返回 (need, to_delete)，need为需下载文件列表，to_delete为需删除的本地文件路径列表"""
        if not manifest or not manifest.get("files"):
            return None, None
        if not ManifestBuilder.verify_signature(manifest):
            logger.error("manifest签名验证失败")
            return None, None
        exe_dir = self._get_exe_dir()
        if not exe_dir:
            return None, None

        # ===== 获取当前主程序文件名 =====
        if getattr(sys, 'frozen', False):
            main_name = os.path.basename(sys.executable)  # main.exe
        else:
            main_name = os.path.basename(sys.argv[0])     # net_all2.0.py

        need = []
        to_delete = []
        local = self._scan_local_files(exe_dir)
        manifest_paths = {f["path"] for f in manifest["files"]}

        # 找出需要删除的文件（本地有，manifest中没有）
        for local_path in local.keys():
            # 排除当前正在运行的主程序
            if local_path == main_name:
                continue
            if local_path not in manifest_paths and local_path != "manifest.json":
                to_delete.append(local_path)

        # 找出需要下载/更新的文件
        for f in manifest["files"]:
            if local.get(f["path"]) != f["hash"]:
                need.append(f)

        return need, to_delete

    def _scan_local_files(self, base_dir: str) -> Dict[str, str]:
        result = {}
        for root, _, files in os.walk(base_dir):
            for file in files:
                path = os.path.join(root, file)
                rel = os.path.relpath(path, base_dir).replace('\\', '/')
                try:
                    sha256 = hashlib.sha256()
                    with open(path, 'rb') as f:
                        for chunk in iter(lambda: f.read(8192), b''):
                            sha256.update(chunk)
                    result[rel] = sha256.hexdigest()
                except:
                    pass
        return result

    def download_files(self, files: List[Dict], server_url: str) -> bool:
        if not files:
            return True

        total = len(files)
        logger.info(f"[下载] 准备下载 {total} 个文件")
        for f in files:
            logger.info(f"[下载]   - {f['path']} ({f.get('size', 0)} bytes)")

        self.update_progress.emit(0, total)
        self.update_status.emit("开始下载...")

        if os.path.exists(self.DOWNLOAD_DIR):
            try:
                shutil.rmtree(self.DOWNLOAD_DIR)
                logger.info("[下载] 已清理旧下载目录")
            except Exception as e:
                logger.error(f"[下载] 清理旧下载目录失败: {e}")
                return False
        os.makedirs(self.DOWNLOAD_DIR, exist_ok=True)
        logger.info(f"[下载] 下载目录: {self.DOWNLOAD_DIR}")

        import requests
        success = 0
        for idx, file_info in enumerate(files):
            if self._cancel_update:
                logger.warning("[下载] 用户取消更新")
                return False

            file_path = file_info["path"]
            url = server_url + file_path
            local_path = os.path.join(self.DOWNLOAD_DIR, file_path)

            logger.info(f"[下载] 开始下载 [{idx+1}/{total}]: {file_path}")

            try:
                os.makedirs(os.path.dirname(local_path), exist_ok=True)
                logger.info(f"[下载]   URL: {url}")
                logger.info(f"[下载]   目标: {local_path}")

                resp = requests.get(url, timeout=60)
                logger.info(f"[下载]   状态码: {resp.status_code}")

                if resp.status_code not in (200, 206):
                    logger.error(f"[下载]   状态码异常: {resp.status_code}")
                    continue

                with open(local_path, 'wb') as out:
                    out.write(resp.content)
                logger.info(f"[下载]   写入完成，大小: {len(resp.content)} bytes")

                sha256 = hashlib.sha256()
                with open(local_path, 'rb') as fp:
                    for chunk in iter(lambda: fp.read(8192), b''):
                        sha256.update(chunk)
                file_hash = sha256.hexdigest()
                expected_hash = file_info["hash"]
                logger.info(f"[下载]   哈希: {file_hash[:16]}...")
                logger.info(f"[下载]   期望: {expected_hash[:16]}...")

                if file_hash != expected_hash:
                    logger.error(f"[下载]   哈希不匹配!")
                    os.remove(local_path)
                    continue

                success += 1
                logger.info(f"[下载]   ✅ 成功 ({success}/{total})")
                self.update_progress.emit(idx + 1, total)

            except requests.exceptions.RequestException as e:
                logger.error(f"[下载]   网络错误: {e}")
            except PermissionError as e:
                logger.error(f"[下载]   权限错误 (文件被占用): {e}")
            except Exception as e:
                logger.error(f"[下载]   未知异常: {e}", exc_info=True)

        logger.info(f"[下载] 下载完成: 成功 {success}/{total} 个文件")
        return success == total

    def _backup_current_version(self) -> bool:
        exe_dir = self._get_exe_dir()
        if not exe_dir:
            return False
        try:
            if os.path.exists(self.BACKUP_DIR):
                shutil.rmtree(self.BACKUP_DIR)
            shutil.copytree(exe_dir, self.BACKUP_DIR, ignore_dangling_symlinks=True)
            return True
        except:
            return False

    def apply_update(self) -> bool:
        exe_dir = self._get_exe_dir()
        if not exe_dir:
            logger.error("[应用更新] 无法获取程序目录")
            return False

        if getattr(sys, 'frozen', False):
            main_exe = sys.executable
        else:
            main_exe = os.path.abspath(sys.argv[0])

        logger.info(f"[应用更新] 程序目录: {exe_dir}")
        logger.info(f"[应用更新] 主程序路径: {main_exe}")
        logger.info(f"[应用更新] 下载目录: {self.DOWNLOAD_DIR}")

        script = self._create_updater_script(exe_dir, main_exe)
        if not script:
            logger.error("[应用更新] 创建更新脚本失败")
            return False

        try:
            log_file = os.path.join(self.UPDATE_DIR, "updater.log")
            with open(log_file, 'w', encoding='utf-8') as f:
                f.write(f"=== 更新子进程启动于 {datetime.now().strftime('%Y-%m-%d %H:%M:%S')} ===\n")

            subprocess.Popen(
                [sys.executable, script],
                shell=True,
                creationflags=subprocess.CREATE_NO_WINDOW,
                stdout=open(log_file, 'a', encoding='utf-8'),
                stderr=subprocess.STDOUT
            )
            logger.info(f"[应用更新] 更新子进程已启动，日志: {log_file}")
            return True
        except Exception as e:
            logger.error(f"[应用更新] 启动子进程失败: {e}")
            return False

    def _create_updater_script(self, target_dir: str, main_exe: str) -> str:
        script = f'''
import os, sys, shutil, time, subprocess, json
from datetime import datetime

LOG_FILE = r"{os.path.join(self.UPDATE_DIR, 'updater.log')}"

def log(msg):
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{{timestamp}}] {{msg}}"
    try:
        with open(LOG_FILE, 'a', encoding='utf-8') as f:
            f.write(line + "\\n")
    except:
        pass
    print(line)

def main():
    log("=" * 60)
    log("更新子进程启动")

    dl = r"{self.DOWNLOAD_DIR}"
    dst = r"{target_dir}"
    main_exe = r"{main_exe}"

    new_dir = dst + "_new"
    old_dir = dst + "_old"

    log(f"当前程序目录 (dst): {{dst}}")
    log(f"新版本目录 (new_dir): {{new_dir}}")
    log(f"备份目录 (old_dir): {{old_dir}}")
    log(f"下载目录 (dl): {{dl}}")
    log(f"主程序: {{main_exe}}")

    is_frozen = getattr(sys, 'frozen', False)
    log(f"运行环境: {{'打包后 (exe)' if is_frozen else '开发环境 (脚本)'}}")

    # 检查下载目录是否存在（可能为仅删除模式）
    if not os.path.exists(dl):
        log("警告: 下载目录不存在，可能为仅删除模式")

    if not os.path.exists(dst):
        log(f"错误: 当前程序目录不存在: {{dst}}")
        return

    # ===== 加载删除列表 =====
    delete_list_path = os.path.join(os.path.dirname(dl), "delete_list.json")
    to_delete = []
    if os.path.exists(delete_list_path):
        try:
            with open(delete_list_path, 'r', encoding='utf-8') as f:
                to_delete = json.load(f)
            log(f"加载删除列表成功，共 {{len(to_delete)}} 个文件")
        except Exception as e:
            log(f"加载删除列表失败: {{e}}")

    # ===== 创建新目录 =====
    try:
        log(f"步骤1: 创建新目录 {{new_dir}}")
        if os.path.exists(new_dir):
            log(f"  新目录已存在，删除...")
            shutil.rmtree(new_dir)
        log(f"  复制当前程序目录到新目录...")
        shutil.copytree(dst, new_dir, ignore_dangling_symlinks=True)
        log(f"  新目录创建成功，文件数: {{len(os.listdir(new_dir))}}")
    except Exception as e:
        log(f"错误: 创建新目录失败: {{e}}")
        return

    # ===== 删除多余文件 =====
    if to_delete:
        log(f"步骤1.5: 删除多余文件（共 {{len(to_delete)}} 个）")
        deleted_count = 0
        for rel_path in to_delete:
            full_path = os.path.join(new_dir, rel_path)
            if os.path.exists(full_path):
                try:
                    if os.path.isdir(full_path):
                        shutil.rmtree(full_path)
                    else:
                        os.remove(full_path)
                    deleted_count += 1
                    log(f"  已删除: {{rel_path}}")
                except Exception as e:
                    log(f"  删除失败: {{rel_path}} ({{e}})")
        log(f"  共删除 {{deleted_count}} 个多余文件")
    else:
        log("步骤1.5: 无需删除文件")

    # ===== 将下载的新文件覆盖到 new_dir（如果下载目录存在且有文件） =====
    if os.path.exists(dl) and os.listdir(dl):
        log(f"步骤2: 将下载的文件覆盖到新目录")
        file_count = 0
        for root, _, files in os.walk(dl):
            for f in files:
                src = os.path.join(root, f)
                rel = os.path.relpath(src, dl)
                if rel == "manifest.json":
                    continue
                out = os.path.join(new_dir, rel)
                os.makedirs(os.path.dirname(out), exist_ok=True)
                shutil.copy2(src, out)
                file_count += 1
                log(f"  已复制: {{rel}}")
        log(f"  共复制 {{file_count}} 个文件到新目录")
    else:
        log("步骤2: 无需覆盖新文件（下载目录为空或不存在）")

    # ===== 验证主程序 =====
    try:
        log(f"步骤3: 验证新目录")
        main_name = os.path.basename(main_exe)
        main_in_new = os.path.join(new_dir, main_name)
        if not os.path.exists(main_in_new):
            log(f"错误: 新目录中缺少主程序: {{main_name}}")
            shutil.rmtree(new_dir, ignore_errors=True)
            return
        log(f"  主程序存在: {{main_name}}")
    except Exception as e:
        log(f"错误: 验证失败: {{e}}")
        shutil.rmtree(new_dir, ignore_errors=True)
        return

    # ===== 原子替换 =====
    if is_frozen:
        log("=== 尝试原子替换模式 (蓝绿部署) ===")
        try:
            os.chdir(os.environ.get('TEMP', 'C:\\\\'))
            log(f"步骤4: 原子替换")
            if os.path.exists(old_dir):
                log(f"  删除旧备份 {{old_dir}}")
                shutil.rmtree(old_dir)
            log(f"  将 {{dst}} 重命名为 {{old_dir}}")
            os.rename(dst, old_dir)
            log(f"  将 {{new_dir}} 重命名为 {{dst}}")
            os.rename(new_dir, dst)
            log(f"  原子替换成功！")

            log(f"步骤5: 清理")
            if os.path.exists(dl):
                shutil.rmtree(dl, ignore_errors=True)
            log(f"  清理完成")

            log(f"步骤6: 启动新程序 {{main_exe}}")
            if os.path.exists(main_exe):
                subprocess.Popen([main_exe])
                log("  新程序已启动")
            else:
                log(f"  错误: 主程序不存在: {{main_exe}}")

            log("更新子进程结束 (原子替换成功)")
            log("=" * 60)
            return
        except Exception as e:
            log(f"原子替换失败: {{e}}")
            log("尝试回滚...")
            try:
                if os.path.exists(old_dir) and not os.path.exists(dst):
                    os.rename(old_dir, dst)
                    log("  回滚成功")
            except Exception as e2:
                log(f"  回滚失败: {{e2}}")
            shutil.rmtree(new_dir, ignore_errors=True)

    # ===== 降级：文件覆盖模式（开发环境或原子替换失败） =====
    log("=== 切换到文件覆盖模式 (开发环境/降级) ===")
    try:
        os.chdir(dst)
        # 先删除多余文件（在目标目录中）
        if to_delete:
            log(f"步骤1: 删除多余文件")
            deleted_count = 0
            for rel_path in to_delete:
                full_path = os.path.join(dst, rel_path)
                if os.path.exists(full_path):
                    try:
                        if os.path.isdir(full_path):
                            shutil.rmtree(full_path)
                        else:
                            os.remove(full_path)
                        deleted_count += 1
                        log(f"  已删除: {{rel_path}}")
                    except Exception as e:
                        log(f"  删除失败: {{rel_path}} ({{e}})")
            log(f"  共删除 {{deleted_count}} 个多余文件")

        # 覆盖新文件
        if os.path.exists(dl) and os.listdir(dl):
            log(f"步骤2: 覆盖新文件到目标目录")
            file_count = 0
            for root, _, files in os.walk(dl):
                for f in files:
                    src = os.path.join(root, f)
                    rel = os.path.relpath(src, dl)
                    if rel == "manifest.json":
                        continue
                    out = os.path.join(dst, rel)
                    os.makedirs(os.path.dirname(out), exist_ok=True)
                    if os.path.exists(out):
                        try:
                            os.remove(out)
                        except PermissionError:
                            tmp = out + ".old"
                            if os.path.exists(tmp):
                                os.remove(tmp)
                            os.rename(out, tmp)
                    shutil.copy2(src, out)
                    file_count += 1
                    log(f"  已复制: {{rel}}")
            log(f"  共复制 {{file_count}} 个文件")

        # 清理下载目录
        log(f"步骤3: 清理")
        if os.path.exists(dl):
            shutil.rmtree(dl, ignore_errors=True)
        log(f"  清理完成")

        # 启动主程序
        log(f"步骤4: 启动新程序 {{main_exe}}")
        if os.path.exists(main_exe):
            subprocess.Popen([main_exe])
            log("  新程序已启动")
        else:
            log(f"  错误: 主程序不存在: {{main_exe}}")

        log("更新子进程结束 (文件覆盖成功)")
        log("=" * 60)
        return
    except Exception as e:
        log(f"文件覆盖失败: {{e}}")
        # 尝试从备份恢复
        if os.path.exists(old_dir):
            log("尝试从备份恢复...")
            try:
                for item in os.listdir(old_dir):
                    src = os.path.join(old_dir, item)
                    out = os.path.join(dst, item)
                    if os.path.isdir(src):
                        if os.path.exists(out):
                            shutil.rmtree(out)
                        shutil.copytree(src, out)
                    else:
                        if os.path.exists(out):
                            os.remove(out)
                        shutil.copy2(src, out)
                log("  备份恢复成功")
            except Exception as e2:
                log(f"  备份恢复失败: {{e2}}")
        if os.path.exists(main_exe):
            subprocess.Popen([main_exe])
            log("  尝试启动原程序")

    log("更新子进程结束 (异常退出)")
    log("=" * 60)

if __name__ == "__main__":
    main()
'''
        path = os.path.join(self.UPDATE_DIR, "_updater.py")
        with open(path, 'w', encoding='utf-8') as f:
            f.write(script)
        logger.info(f"[更新脚本] 已生成: {path}")
        return path

    def _get_exe_dir(self) -> str:
        if getattr(sys, 'frozen', False):
            return os.path.dirname(sys.executable)
        script_path = os.path.abspath(sys.argv[0])
        return os.path.dirname(script_path)

    def on_update_available(self, msg: Message):
        # ===== 重置取消标志，防止上次误触 =====
        self._cancel_update = False

        if self._is_updating:
            logger.warning("已有更新正在进行，忽略本次通知")
            return

        with self._update_lock:
            self._is_updating = True
            try:
                content = msg.content
                if not isinstance(content, dict):
                    logger.warning("更新消息内容不是字典")
                    return
                server_ip = content.get("server_ip")
                port = content.get("port", 12347)
                version = content.get("version")
                if not server_ip:
                    self.update_status.emit("更新通知缺少服务器地址")
                    logger.warning("更新通知缺少 server_ip")
                    return
                base_url = f"http://{server_ip}:{port}/"
                self.update_status.emit(f"发现新版本：{version}，开始更新...")
                logger.info(f"开始更新，服务器地址：{base_url}")

                try:
                    import requests
                except ImportError as e:
                    logger.error(f"requests 模块未安装：{e}")
                    self.update_status.emit("缺少 requests 模块，无法下载")
                    self.update_complete.emit(False, "缺少 requests 模块")
                    return

                try:
                    # 下载 manifest
                    logger.info(f"请求 manifest: {base_url}manifest.json")
                    resp = requests.get(base_url + "manifest.json", timeout=10)
                    if resp.status_code != 200:
                        self.update_status.emit(f"获取 manifest 失败，HTTP {resp.status_code}")
                        logger.error(f"获取 manifest 失败，HTTP {resp.status_code}")
                        return
                    manifest = resp.json()
                    logger.info("manifest 下载成功")
                    if not ManifestBuilder.verify_signature(manifest):
                        self.update_status.emit("manifest 签名验证失败")
                        logger.error("manifest 签名验证失败")
                        return

                    # ===== 检查更新：获得 need 和 to_delete =====
                    need, to_delete = self.check_for_updates(manifest, base_url)
                    if need is None and to_delete is None:
                        self.update_status.emit("更新检查失败")
                        logger.error("更新检查失败")
                        return

                    # ===== 写入删除列表（即使为空也写入，便于子进程识别） =====
                    delete_list_path = os.path.join(self.UPDATE_DIR, "delete_list.json")
                    try:
                        with open(delete_list_path, 'w', encoding='utf-8') as f:
                            json.dump(to_delete or [], f, ensure_ascii=False)
                        logger.info(f"删除列表已写入: {delete_list_path} (共 {len(to_delete or [])} 项)")
                    except Exception as e:
                        logger.error(f"写入删除列表失败: {e}")
                        self.update_status.emit("准备更新失败")
                        self.update_complete.emit(False, "准备失败")
                        return

                    # ===== 情况1：仅删除（无下载） =====
                    if not need and to_delete:
                        logger.info(f"仅删除模式：需要删除 {len(to_delete)} 个文件，无下载")
                        self.update_status.emit(f"发现 {len(to_delete)} 个多余文件，正在清理...")
                        if self.apply_update():
                            self.update_status.emit("清理完成，程序即将重启")
                            self.update_complete.emit(True, "清理成功")
                        else:
                            self.update_status.emit("清理失败")
                            self.update_complete.emit(False, "清理失败")
                        return

                    # ===== 情况2：无需任何操作 =====
                    if not need and not to_delete:
                        self.update_status.emit("没有需要更新的文件")
                        self.update_complete.emit(True, "已是最新")
                        logger.info("没有需要更新的文件")
                        return

                    # ===== 情况3：正常下载+删除 =====
                    logger.info(f"需要下载 {len(need)} 个文件，需要删除 {len(to_delete) if to_delete else 0} 个文件")
                    if self.download_files(need, base_url):
                        self.update_status.emit("下载完成，准备应用更新...")
                        logger.info("下载完成，准备应用更新")
                        if self.apply_update():
                            self.update_status.emit("更新应用成功，程序即将重启")
                            self.update_complete.emit(True, "更新成功")
                            logger.info("更新应用成功")
                        else:
                            self.update_status.emit("应用更新失败")
                            self.update_complete.emit(False, "应用更新失败")
                            logger.error("应用更新失败")
                    else:
                        self.update_status.emit("下载文件失败")
                        self.update_complete.emit(False, "下载失败")
                        logger.error("下载文件失败")

                except Exception as e:
                    logger.error(f"更新过程异常：{e}", exc_info=True)
                    self.update_status.emit(f"更新异常：{e}")
                    self.update_complete.emit(False, str(e))
            finally:
                self._is_updating = False


# ============================================================
# 11. 新增 AdminBroadcastManager（广播历史 & ACK 管理）
# ============================================================
class AdminBroadcastManager(QObject):
    """管理员广播管理器（仅在管理员窗口存在时工作）"""
    broadcast_status_updated = pyqtSignal(dict)  # 发送广播状态更新

    def __init__(self):
        super().__init__()
        self._broadcast_history: List[dict] = []           # 最近10条广播
        self._pending_acks: Dict[str, dict] = {}           # broadcast_id -> {status, clients, timeout}
        self._retry_timer = QTimer()
        self._retry_timer.timeout.connect(self._check_pending_acks)
        self._retry_timer.start(3000)  # 每3秒检查一次
        self._broadcast_counter = 0
        self._client_mgr = ClientManager()
        self._network_mgr = NetworkManager()
        logger.info("AdminBroadcastManager 初始化完成")

    def send_broadcast(self, content: str, sender_id: str, sender_name: str):
        """发送一条广播"""
        self._broadcast_counter += 1
        broadcast_id = f"bcast_{self._broadcast_counter}_{int(time.time())}"
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        # 记录到历史
        self._broadcast_history.append({
            "id": broadcast_id,
            "content": content[:50] + ("..." if len(content) > 50 else ""),
            "full_content": content,
            "time": timestamp,
            "sender": sender_name
        })
        if len(self._broadcast_history) > 10:
            self._broadcast_history = self._broadcast_history[-10:]

        # 构造广播消息
        broadcast_content = {
            "broadcast_id": broadcast_id,
            "content": content,
            "timestamp": timestamp
        }
        msg = Message.create(MessageType.ADMIN_BROADCAST, sender_id, sender_name, "all", broadcast_content)
        self._network_mgr.send_message(msg)

        # 加入待确认列表
        online_clients = self._client_mgr.get_online_clients()
        pending_clients = {c.id: {"name": c.name, "acked": False} for c in online_clients if c.id != sender_id}
        self._pending_acks[broadcast_id] = {
            "total": len(pending_clients),
            "clients": pending_clients,
            "start_time": time.time(),
            "content": content[:30],
            "retry_count": 0
        }
        logger.info(f"[广播] 已发送 #{broadcast_id}，等待 {len(pending_clients)} 个客户端确认")
        self._emit_status(broadcast_id)

    def handle_ack(self, broadcast_id: str, client_id: str, client_name: str):
        """处理客户端回复的 ACK"""
        if broadcast_id not in self._pending_acks:
            return
        pending = self._pending_acks[broadcast_id]
        if client_id in pending["clients"]:
            if not pending["clients"][client_id]["acked"]:
                pending["clients"][client_id]["acked"] = True
                logger.info(f"[广播] {client_name} 已确认 #{broadcast_id}")
                self._emit_status(broadcast_id)

    def get_broadcast_status(self, broadcast_id: str) -> dict:
        """获取某条广播的确认状态"""
        if broadcast_id not in self._pending_acks:
            return {}
        pending = self._pending_acks[broadcast_id]
        total = pending["total"]
        acked_count = sum(1 for c in pending["clients"].values() if c["acked"])
        pending_list = [c["name"] for cid, c in pending["clients"].items() if not c["acked"]]
        return {
            "total": total,
            "received": acked_count,
            "pending": pending_list,
            "content": pending.get("content", ""),
            "retry_count": pending.get("retry_count", 0)
        }

    def get_last_10(self) -> List[dict]:
        """获取最近10条广播摘要"""
        return self._broadcast_history[-10:]

    def _check_pending_acks(self):
        """检查是否有超时未确认的广播"""
        now = time.time()
        for bcast_id, pending in list(self._pending_acks.items()):
            elapsed = now - pending["start_time"]
            # 如果超过 10 秒且有未确认的客户端
            if elapsed > 10 and pending["retry_count"] < 3:
                unacked = [cid for cid, c in pending["clients"].items() if not c["acked"]]
                if unacked:
                    # 重发（仅对未确认的客户端发送单播，但广播无法单播，这里简化为重新广播）
                    # 重新广播会给所有客户端，已确认的会忽略（通过消息ID去重）
                    logger.info(f"[广播] 重发 #{bcast_id}，未确认: {len(unacked)} 个客户端")
                    # 重新发送广播（内容从历史记录中取）
                    for hist in self._broadcast_history:
                        if hist["id"] == bcast_id:
                            content = hist.get("full_content", hist["content"])
                            # 构造重新广播
                            broadcast_content = {
                                "broadcast_id": bcast_id,
                                "content": content,
                                "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                                "retry": True
                            }
                            msg = Message.create(MessageType.ADMIN_BROADCAST,
                                                 self._client_mgr.get_my_id(),
                                                 self._client_mgr.get_my_name(),
                                                 "all", broadcast_content)
                            self._network_mgr.send_message(msg)
                            pending["retry_count"] += 1
                            pending["start_time"] = now  # 重置计时器
                            break
            # 超过 30 秒仍未完全确认，放弃
            if elapsed > 30:
                logger.warning(f"[广播] #{bcast_id} 超时放弃，仍有未确认客户端")
                # 从待确认列表中移除
                del self._pending_acks[bcast_id]
                # 更新UI状态
                self._emit_status(bcast_id, finished=True)

    def _emit_status(self, broadcast_id: str, finished: bool = False):
        """发射状态更新信号"""
        status = self.get_broadcast_status(broadcast_id)
        if status:
            status["broadcast_id"] = broadcast_id
            status["finished"] = finished
            self.broadcast_status_updated.emit(status)

    def cleanup_old_broadcasts(self):
        """清理旧广播（保留最近10条）"""
        if len(self._broadcast_history) > 10:
            self._broadcast_history = self._broadcast_history[-10:]


# ============================================================
# 12. UI基础窗口
# ============================================================
class BaseWindow:
    def setup_custom_title_bar(self, title: str, show_minimize: bool = True):
        title_bar = QWidget()
        title_bar.setFixedHeight(35)
        title_bar.setStyleSheet("background-color: #2c3e50;")
        layout = QHBoxLayout(title_bar)
        layout.setContentsMargins(10, 0, 10, 0)
        label = QLabel(title)
        label.setStyleSheet("color: white; font-size: 14px; font-weight: bold;")
        layout.addWidget(label)
        layout.addStretch()
        if show_minimize:
            min_btn = QPushButton("─")
            min_btn.setStyleSheet("background: transparent; color: white; border: none; font-size: 16px; padding: 0 10px;")
            min_btn.clicked.connect(lambda: self.showMinimized() if hasattr(self, 'showMinimized') else None)
            layout.addWidget(min_btn)
        close_btn = QPushButton("✕")
        close_btn.setStyleSheet("background: transparent; color: white; border: none; font-size: 16px; padding: 0 10px;")
        close_btn.clicked.connect(self.close)
        layout.addWidget(close_btn)
        self.drag_pos = None
        title_bar.mousePressEvent = lambda e: self._on_title_press(e)
        title_bar.mouseMoveEvent = lambda e: self._on_title_move(e)
        return title_bar

    def _on_title_press(self, event):
        if event.button() == Qt.LeftButton:
            self.drag_pos = event.globalPos() - self.frameGeometry().topLeft()

    def _on_title_move(self, event):
        if event.buttons() == Qt.LeftButton and self.drag_pos:
            self.move(event.globalPos() - self.drag_pos)


# ============================================================
# 13. AdminStatusBar（管理员窗口顶部状态栏）
# ============================================================
class AdminStatusBar(QWidget):
    """管理员窗口顶部状态栏"""
    def __init__(self, parent=None):
        super().__init__(parent)
        self._layout = QHBoxLayout(self)
        self._layout.setContentsMargins(10, 5, 10, 5)

        self.broadcast_status_label = QLabel()
        self.broadcast_status_label.setStyleSheet("color: #333; font-size: 12px;")
        self.broadcast_status_label.setWordWrap(True)

        self.client_count_label = QLabel()
        self.client_count_label.setStyleSheet("color: #666; font-size: 12px;")
        self.client_count_label.setAlignment(Qt.AlignRight)

        self.version_label = QLabel()
        self.version_label.setStyleSheet("color: #999; font-size: 11px;")
        self.version_label.setAlignment(Qt.AlignRight)

        self._layout.addWidget(self.broadcast_status_label)
        self._layout.addStretch()
        self._layout.addWidget(self.client_count_label)
        self._layout.addWidget(self.version_label)

        # 设置默认样式
        self.setStyleSheet("background-color: #f0f4f8; border-bottom: 1px solid #dce1e8;")
        self.clear_broadcast_status()

    def update_broadcast_status(self, status: dict):
        """更新广播确认状态"""
        if not status:
            self.clear_broadcast_status()
            return
        total = status.get("total", 0)
        received = status.get("received", 0)
        pending = status.get("pending", [])
        content = status.get("content", "")
        broadcast_id = status.get("broadcast_id", "")
        if total == 0:
            self.broadcast_status_label.setText("📢 无待确认广播")
            return
        if received == total:
            self.broadcast_status_label.setText(f"📢 广播 #{broadcast_id} 已全部确认 ✅")
        else:
            pending_text = ", ".join(pending) if pending else "无"
            self.broadcast_status_label.setText(
                f"📢 广播 #{broadcast_id} | 已收到: {received}/{total} | 等待: {pending_text}"
            )

    def update_client_count(self, total: int, online: int):
        """更新在线客户端统计"""
        self.client_count_label.setText(f"在线: {online}/{total} 班级")

    def update_config_version(self, version: int):
        """更新配置版本号"""
        self.version_label.setText(f"配置版本: v{version}")

    def clear_broadcast_status(self):
        self.broadcast_status_label.setText("📢 暂无广播")


# ============================================================
# 14. 管理员窗口
# ============================================================
class AdminWindow(QDialog, BaseWindow):
    window_closed = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Dialog | Qt.WindowMinMaxButtonsHint)
        self.resize(1100, 700)

        self.setAttribute(Qt.WA_DeleteOnClose)

        self.network_mgr = NetworkManager()
        self.client_mgr = ClientManager()
        self.message_store = MessageStore()
        self.admin_auth = AdminAuth()
        self.config_mgr = ConfigManager()

        self._my_id = self.client_mgr.get_my_id()
        self._my_name = self.client_mgr.get_my_name()
        self._current_target = None

        # ===== 新增：广播管理器 =====
        self.broadcast_manager = AdminBroadcastManager()
        self.broadcast_manager.broadcast_status_updated.connect(self._on_broadcast_status_updated)

        self.admin_auth.admin_deactivated.connect(self._on_admin_deactivated)

        self._init_ui()
        self._connect_signals()
        self._load_conversations()
        self._start_auto_refresh()
        self._update_admin_ui_state()
        logger.info("管理员窗口已打开")

    def _init_ui(self):
        # 标题栏（固定高度，保持原样）
        self.title_bar = self.setup_custom_title_bar("📢 管理员控制台", show_minimize=True)

        # 主布局：垂直排列
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)
        main_layout.addWidget(self.title_bar)

        # ===== 1. 广播状态栏（高度自适应，stretch=0） =====
        self.status_bar = AdminStatusBar()
        # 设置最小高度，防止内容为空时缩得太小
        self.status_bar.setMinimumHeight(30)
        main_layout.addWidget(self.status_bar)

        # ===== 2. 功能区（按钮栏，自动换行，stretch=0） =====
        # 使用 QToolBar 或 QWidget + FlowLayout，但为简化，用 QWidget + 水平布局并允许换行
        func_widget = QWidget()
        func_widget.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Minimum)
        func_layout = QHBoxLayout(func_widget)
        func_layout.setContentsMargins(10, 5, 10, 5)
        func_layout.setSpacing(6)

        # 所有按钮
        self.btn_set_admin = QPushButton("🔑 设置本机为管理员")
        self.btn_set_admin.setStyleSheet("background-color: #3498db; color: white; padding: 4px 12px; border-radius: 4px;")
        self.btn_set_admin.clicked.connect(self._on_set_admin_clicked)

        self.btn_unset_admin = QPushButton("❌ 取消管理员")
        self.btn_unset_admin.setStyleSheet("background-color: #e74c3c; color: white; padding: 4px 12px; border-radius: 4px;")
        self.btn_unset_admin.clicked.connect(self._on_unset_admin_clicked)
        self.btn_unset_admin.setVisible(False)

        self.btn_broadcast = QPushButton("📢 广播给所有人")
        self.btn_broadcast.clicked.connect(self._send_broadcast)

        self.btn_log = QPushButton("📄 远程日志")
        self.btn_log.clicked.connect(self._request_remote_log)

        self.btn_upload = QPushButton("📤 上传新版本")
        self.btn_upload.clicked.connect(self._upload_new_version)

        self.btn_push_update = QPushButton("📦 推送更新")
        self.btn_push_update.clicked.connect(self._push_update)
        self.btn_push_update.setEnabled(False)

        # 添加到功能布局（按顺序）
        func_layout.addWidget(self.btn_set_admin)
        func_layout.addWidget(self.btn_unset_admin)
        func_layout.addWidget(self.btn_broadcast)
        func_layout.addWidget(self.btn_log)
        func_layout.addWidget(self.btn_upload)
        func_layout.addWidget(self.btn_push_update)
        func_layout.addStretch()  # 右侧留空

        main_layout.addWidget(func_widget)

        # ===== 3. 主体区域（左侧列表 + 右侧聊天，使用 Splitter，占据剩余空间） =====
        splitter = QSplitter(Qt.Horizontal)
        splitter.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

        # 左侧：在线班级列表
        left = QWidget()
        left.setMinimumWidth(200)
        left.setMaximumWidth(400)  # 限制最大宽度，不至于太宽
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(10, 10, 10, 10)
        title = QLabel("📋 在线班级")
        title.setFont(QFont("Microsoft YaHei", 14, QFont.Bold))
        left_layout.addWidget(title)
        self.class_list = QListWidget()
        self.class_list.setStyleSheet("""
            QListWidget { border: 1px solid #dce1e8; border-radius: 6px; background: #f8f9fa; }
            QListWidget::item { padding: 8px 10px; border-bottom: 1px solid #e8ecf0; }
            QListWidget::item:selected { background: #d6eaf8; border-left: 3px solid #2e86c1; }
        """)
        self.class_list.itemClicked.connect(self._on_class_selected)
        left_layout.addWidget(self.class_list)
        self.status_label = QLabel("在线: 0 | 管理员: 0")
        self.status_label.setStyleSheet("color: #666; font-size: 12px;")
        left_layout.addWidget(self.status_label)

        # 右侧：聊天区域
        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(10, 10, 10, 10)
        self.chat_title = QLabel("请选择班级")
        self.chat_title.setFont(QFont("Microsoft YaHei", 14, QFont.Bold))
        right_layout.addWidget(self.chat_title)
        self.chat_display = QTextEdit()
        self.chat_display.setReadOnly(True)
        self.chat_display.setStyleSheet("border: 1px solid #dce1e8; border-radius: 6px; background: #fafafa;")
        right_layout.addWidget(self.chat_display, stretch=1)

        # 输入区（多行，stretch=0）
        input_widget = QWidget()
        input_widget.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Minimum)
        input_layout = QHBoxLayout(input_widget)
        input_layout.setContentsMargins(0, 5, 0, 5)
        self.msg_input = QTextEdit()
        self.msg_input.setPlaceholderText("输入消息...")
        self.msg_input.setMinimumHeight(60)  # 约4行
        self.msg_input.setMaximumHeight(120)  # 限制最大高度，避免无限拉伸
        self.msg_input.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.MinimumExpanding)
        # 快捷键 Ctrl+Enter 发送
        self.msg_input.installEventFilter(self)  # 需在类中添加 eventFilter 处理

        send_btn = QPushButton("发送")
        send_btn.setFixedSize(80, 60)
        send_btn.setStyleSheet("background-color: #2e86c1; color: white; border: none; border-radius: 4px; font-weight: bold;")
        send_btn.clicked.connect(self._send_message)

        input_layout.addWidget(self.msg_input, stretch=1)
        input_layout.addWidget(send_btn)

        right_layout.addWidget(input_widget)

        # 组装 Splitter
        splitter.addWidget(left)
        splitter.addWidget(right)
        splitter.setSizes([280, 820])  # 初始比例，用户可拖动

        # 主体区域（splitter）设置 stretch，占据剩余空间
        main_layout.addWidget(splitter, stretch=1)

        # 窗口居中
        screen = QApplication.primaryScreen().availableGeometry()
        self.move((screen.width() - self.width()) // 2, (screen.height() - self.height()) // 2)

        # 初始化管理员UI状态
        self._update_admin_ui_state()
        # 初始化广播状态栏
        self._refresh_class_list()

    def eventFilter(self, obj, event):
        if obj == self.msg_input and event.type() == QEvent.KeyPress:
            if event.key() == Qt.Key_Return and (event.modifiers() & Qt.ControlModifier):
                self._send_message()
                return True
        return super().eventFilter(obj, event)

    def _connect_signals(self):
        self.client_mgr.clients_changed.connect(self._refresh_class_list)
        self.network_mgr.message_received.connect(self._on_message_received)

    def _refresh_class_list(self):
        self.class_list.clear()
        for client in sorted(self.client_mgr.get_online_clients(), key=lambda c: c.name):
            if client.id == self._my_id:
                continue
            display = client.name
            if client.is_admin:
                display += " 👑"
            unread = self.message_store.get_unread_count(self._my_id, client.id)
            if unread:
                display += f" ({unread}条未读)"
            item = QListWidgetItem(display)
            item.setData(Qt.UserRole, client.id)
            self.class_list.addItem(item)
        admins = len([c for c in self.client_mgr.get_online_clients() if c.is_admin])
        self.status_label.setText(f"在线: {len(self.client_mgr.get_online_clients())} | 管理员: {admins}")
        # 更新状态栏
        clients = self.client_mgr.get_online_clients()
        self.status_bar.update_client_count(len(clients), len([c for c in clients if c.is_online]))
        self.status_bar.update_config_version(self.config_mgr.get_config_version())

    def _on_class_selected(self, item):
        target = item.data(Qt.UserRole)
        if not target:
            return
        self._current_target = target
        client = self.client_mgr.get_client(target)
        self.chat_title.setText(f"💬 {client.name if client else target}")
        self.message_store.mark_as_read(self._my_id, target)
        self._load_chat_history(target)
        self._refresh_class_list()

    def _load_chat_history(self, target_id: str):
        self.chat_display.clear()
        msgs = self.message_store.get_messages(self._my_id, target_id, limit=100)
        if not msgs:
            self.chat_display.setText("暂无聊天记录")
            return
        for msg in msgs:
            from_me = msg["sender_id"] == self._my_id
            sender = "我" if from_me else msg["sender_name"]
            color = "#2e86c1" if from_me else "#27ae60"
            align = "right" if from_me else "left"
            bg = "#d6eaf8" if from_me else "#d5f5e3"
            html = f"""
            <div style="margin: 6px 0; padding: 4px 8px; text-align: {align};">
                <span style="color: {color}; font-weight: bold;">{sender}</span>
                <span style="color: #999; font-size: 11px; margin-left: 8px;">{msg['timestamp']}</span>
                <br>
                <span style="background: {bg}; padding: 6px 12px; border-radius: 8px; display: inline-block; max-width: 70%; word-wrap: break-word; white-space: pre-wrap;">
                    {msg['content']}
                </span>
            </div>
            """
            self.chat_display.insertHtml(html)
        cursor = self.chat_display.textCursor()
        cursor.movePosition(QTextCursor.End)
        self.chat_display.setTextCursor(cursor)

    def _load_conversations(self):
        if self.class_list.count() > 0:
            self.class_list.setCurrentRow(0)
            self._on_class_selected(self.class_list.currentItem())

    def _on_message_received(self, msg):
        logger.info(f"[管理员窗口] 收到消息：{msg.sender_id} -> {msg.target_id}")

        # 处理广播确认
        if msg.type == MessageType.BROADCAST_ACK.value:
            content = msg.content
            if isinstance(content, dict):
                broadcast_id = content.get("broadcast_id")
                client_id = content.get("client_id")
                client_name = content.get("client_name", client_id)
                if broadcast_id and client_id:
                    self.broadcast_manager.handle_ack(broadcast_id, client_id, client_name)
            return

        # 处理普通消息
        if not msg.is_for_me(self._my_id) and msg.target_id != "all":
            return
        self.message_store.save_message(msg)
        if msg.sender_id == self._current_target:
            self._load_chat_history(self._current_target)
        self._refresh_class_list()

    def _send_message(self):
        if not self._current_target:
            QMessageBox.warning(self, "提示", "请先在左侧选择一个班级")
            return
        content = self.msg_input.toPlainText().strip()
        if not content:
            return
        msg = Message.create(MessageType.MESSAGE, self._my_id, self._my_name, self._current_target, content)
        self.network_mgr.send_message(msg)
        self.message_store.save_message(msg)
        self._load_chat_history(self._current_target)
        self.msg_input.clear()

    def _push_update(self):
        if not hasattr(self, '_update_manifest') or not self._update_manifest:
            QMessageBox.warning(self, "提示", "请先上传新版本")
            return

        online = self.client_mgr.get_online_clients()
        if not online:
            QMessageBox.warning(self, "提示", "没有在线客户端")
            return

        import socket
        server_ip = socket.gethostbyname(socket.gethostname())

        msg = Message.create(
            MessageType.UPDATE_AVAILABLE,
            self._my_id,
            self._my_name,
            "all",
            {
                "version": self._update_manifest.get("version", "unknown"),
                "server_ip": server_ip,
                "port": 12347,
                "total_files": self._update_manifest.get("total_files", 0),
                "total_size": self._update_manifest.get("total_size", 0)
            }
        )
        self.network_mgr.send_message(msg)
        QMessageBox.information(self, "推送成功", f"更新通知已发送给 {len(online)} 个在线客户端")
        logger.info(f"更新推送已发送，版本：{self._update_manifest.get('version')}")

    def _upload_new_version(self):
        dir_path = QFileDialog.getExistingDirectory(self, "选择新版本文件夹（main.dist）")
        if not dir_path:
            return
        if not os.path.exists(os.path.join(dir_path, "main.exe")):
            QMessageBox.warning(self, "错误", "未找到 main.exe，请选择打包后的 main.dist 文件夹")
            return

        reply = QMessageBox.question(self, "确认上传", f"确定上传新版本？\n来源：{dir_path}", QMessageBox.Yes | QMessageBox.No)
        if reply != QMessageBox.Yes:
            return

        progress = QProgressDialog("正在准备更新文件...", "取消", 0, 0, self)
        progress.setWindowModality(Qt.WindowModal)
        progress.show()
        QApplication.processEvents()

        try:
            manifest = ManifestBuilder.prepare_update(dir_path)
            if not manifest:
                progress.close()
                QMessageBox.critical(self, "错误", "准备更新文件失败")
                return

            if not self.network_mgr.start_file_server():
                progress.close()
                QMessageBox.critical(self, "错误", "启动文件服务器失败，请检查端口 12347")
                return

            self._update_manifest = manifest
            self._server_url = self.network_mgr.get_file_server_url()
            self.btn_push_update.setEnabled(True)
            progress.close()

            QMessageBox.information(
                self,
                "上传成功",
                f"新版本已上传！\n版本：{manifest.get('version')}\n文件数：{manifest.get('total_files')}\n服务器地址：{self._server_url}"
            )
            logger.info(f"新版本已上传：{manifest.get('version')}")
        except Exception as e:
            progress.close()
            logger.error(f"上传新版本失败：{e}", exc_info=True)
            QMessageBox.critical(self, "错误", f"上传失败：{e}")

    def _send_broadcast(self):
        try:
            content = self.msg_input.toPlainText().strip()
            if not content:
                QMessageBox.warning(self, "提示", "请输入内容")
                return
            if QMessageBox.question(self, "确认", f"确定广播？\n{content}", QMessageBox.Yes | QMessageBox.No) == QMessageBox.Yes:
                self.broadcast_manager.send_broadcast(content, self._my_id, self._my_name)
                self.msg_input.clear()
                QMessageBox.information(self, "成功", "广播已发送，等待班级确认")
        except Exception as e:
            logger.error(f"[广播] 发送失败: {e}", exc_info=True)
            QMessageBox.warning(self, "错误", f"广播发送失败: {e}")

    def _request_remote_log(self):
        if not self._current_target:
            QMessageBox.warning(self, "提示", "请选择班级")
            return
        if not self.client_mgr.is_online(self._current_target):
            QMessageBox.warning(self, "提示", "目标不在线")
            return
        msg = Message.create(MessageType.ADMIN_LOG_REQUEST, self._my_id, self._my_name, self._current_target,
                             {"request_id": f"log_{self._my_id}_{self._current_target}", "request_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S")})
        self.network_mgr.send_message(msg)
        QMessageBox.information(self, "提示", "日志请求已发送")

    def _start_auto_refresh(self):
        self._refresh_timer = QTimer(self)
        self._refresh_timer.timeout.connect(self._refresh_class_list)
        self._refresh_timer.start(10000)

    def _on_admin_deactivated(self):
        logger.info("管理员U盘已拔出，关闭管理员窗口")
        self.close()

    def closeEvent(self, event):
        if hasattr(self, '_refresh_timer'):
            self._refresh_timer.stop()
        self.window_closed.emit()
        event.accept()

    # ===== 新增：管理员状态UI更新 =====
    def _update_admin_ui_state(self):
        """根据当前是否为固定管理员更新UI按钮状态"""
        manual = self.config_mgr.get_manual_admin()
        is_set = manual.get("is_set", False)
        if is_set and manual.get("admin_id") == self._my_id:
            # 本机是固定管理员
            self.btn_set_admin.setVisible(False)
            self.btn_unset_admin.setVisible(True)
            self.btn_unset_admin.setText("❌ 取消管理员（当前在职）")
        else:
            self.btn_set_admin.setVisible(True)
            self.btn_unset_admin.setVisible(False)
            # 检查是否已有其他固定管理员
            if is_set and manual.get("admin_id") != self._my_id:
                self.btn_set_admin.setEnabled(False)
                self.btn_set_admin.setText(f"🔒 管理员已设在 {manual.get('admin_id')}")
            else:
                self.btn_set_admin.setEnabled(True)
                self.btn_set_admin.setText("🔑 设置本机为管理员")

    def _on_set_admin_clicked(self):
        """点击「设置本机为管理员」"""
        # 1. 检查U盘是否插入
        if not self.admin_auth.is_admin_mode:
            QMessageBox.warning(self, "提示", "请插入管理员U盘")
            return

        # 2. 检查是否已有在职管理员
        manual = self.config_mgr.get_manual_admin()
        if manual.get("is_set"):
            admin_id = manual.get("admin_id")
            if admin_id != self._my_id:
                QMessageBox.warning(self, "提示", f"当前管理员已设在 {admin_id}，请先到该电脑取消")
                return

        # 3. 二次确认
        reply = QMessageBox.question(
            self,
            "确认设置",
            "⚠️ 确认将本机设为唯一管理员？\n\n此操作将：\n1. 全网同步，其他电脑将向本机发送消息\n2. 当前管理员（如有）将被取消\n3. 此操作不可撤销（需再次操作才能取消）\n\n确定要执行吗？",
            QMessageBox.Yes | QMessageBox.No
        )
        if reply != QMessageBox.Yes:
            return

        # 4. 执行设置
        try:
            self.config_mgr.set_manual_admin(self._my_id, self._local_ip)
            self.client_mgr.set_primary_admin(self._my_id, self._local_ip)

            # 广播确认消息
            confirm_content = {
                "admin_id": self._my_id,
                "admin_ip": self._local_ip,
                "config_version": self.config_mgr.get_config_version()
            }
            msg = Message.create(MessageType.ADMIN_SET_CONFIRM, self._my_id, self._my_name, "all", confirm_content)
            self.network_mgr.send_message(msg)

            self._update_admin_ui_state()
            self.status_bar.update_config_version(self.config_mgr.get_config_version())
            QMessageBox.information(self, "成功", "本机已设置为唯一管理员，全网已同步")
            logger.info(f"管理员设置成功: {self._my_id}")
        except Exception as e:
            logger.error(f"设置管理员失败：{e}", exc_info=True)
            QMessageBox.critical(self, "错误", f"设置失败：{e}")

    def _on_unset_admin_clicked(self):
        """点击「取消管理员」"""
        # 1. 检查本机是否为管理员
        manual = self.config_mgr.get_manual_admin()
        if not manual.get("is_set") or manual.get("admin_id") != self._my_id:
            QMessageBox.warning(self, "提示", "本机不是管理员，无需取消")
            return

        # 2. 二次确认
        reply = QMessageBox.question(
            self,
            "确认取消",
            "⚠️ 确认取消本机管理员身份？\n\n此操作将：\n1. 全网同步，其他电脑将不再向本机发送消息\n2. 其他电脑可重新设置管理员\n3. 此操作不可撤销（需重新设置才能恢复）\n\n确定要执行吗？",
            QMessageBox.Yes | QMessageBox.No
        )
        if reply != QMessageBox.Yes:
            return

        # 3. 执行取消
        try:
            self.config_mgr.clear_manual_admin()
            self.client_mgr.clear_primary_admin()

            # 广播取消消息
            msg = Message.create(MessageType.ADMIN_UNSET, self._my_id, self._my_name, "all", {})
            self.network_mgr.send_message(msg)

            self._update_admin_ui_state()
            self.status_bar.update_config_version(self.config_mgr.get_config_version())
            QMessageBox.information(self, "成功", "管理员身份已取消，全网已同步")
            logger.info(f"管理员取消成功: {self._my_id}")
        except Exception as e:
            logger.error(f"取消管理员失败：{e}", exc_info=True)
            QMessageBox.critical(self, "错误", f"取消失败：{e}")

    def _on_broadcast_status_updated(self, status):
        """广播状态更新"""
        self.status_bar.update_broadcast_status(status)

    # ===== 新增：获取本机IP =====
    @property
    def _local_ip(self) -> str:
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
            s.close()
            return ip if ip and ip != "127.0.0.1" else "127.0.0.1"
        except:
            return "127.0.0.1"


# ============================================================
# 15. 反馈窗口（普通用户）
# ============================================================
class FeedbackWindow(QDialog, BaseWindow):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Dialog | Qt.WindowMinMaxButtonsHint)
        self.resize(500, 550)

        self.setAttribute(Qt.WA_DeleteOnClose)

        self.network_mgr = NetworkManager()
        self.client_mgr = ClientManager()
        self.message_store = MessageStore()
        self.admin_auth = AdminAuth()
        self.config_mgr = ConfigManager()

        self._my_id = self.client_mgr.get_my_id()
        self._my_name = self.client_mgr.get_my_name()
        self._admin_window = None

        self.updater = Updater()
        self.updater.update_status.connect(self._on_update_status)
        self.updater.update_progress.connect(self._on_update_progress)
        self.updater.update_complete.connect(self._on_update_complete)
        self._progress_dialog = None

        self.admin_auth.admin_activated.connect(self._on_admin_activated)

        if self.admin_auth.is_admin_mode:
            self._open_admin_window()
            return

        self._init_ui_normal()
        self._status_timer = QTimer()
        self._status_timer.timeout.connect(self._update_admin_status)
        self._status_timer.start(5000)
        self._connect_signals()
        self._load_history()
        logger.info("反馈窗口已打开（普通模式）")

    def _on_admin_activated(self):
        logger.info("检测到管理员模式激活，切换到管理员窗口")
        self._open_admin_window()

    def _open_admin_window(self):
        if self._admin_window is not None:
            return
        self.close()
        self._admin_window = AdminWindow(self.parent())
        self._admin_window.window_closed.connect(self._on_admin_closed)
        self._admin_window.show()

    def _on_admin_closed(self):
        self._admin_window = None
        # 如果 U盘仍在，说明用户手动关闭了管理员窗口，询问是否退出
        if self.admin_auth.is_admin_mode:
            reply = QMessageBox.question(
                self,
                "确认退出",
                "管理员U盘仍在插入，关闭窗口将退出程序。\n确定要退出吗？",
                QMessageBox.Yes | QMessageBox.No
            )
            if reply == QMessageBox.Yes:
                QApplication.quit()
            else:
                # 用户取消关闭，重新打开管理员窗口
                self._open_admin_window()
            return
        # U盘已拔出，重新打开普通反馈窗口
        try:
            new_win = FeedbackWindow()
            new_win.show()
        except Exception as e:
            logger.error(f"重新打开反馈窗口失败：{e}")

    def _init_ui_normal(self):
        self.setWindowTitle("💬 意见反馈")
        self.title_bar = self.setup_custom_title_bar("💬 意见反馈", show_minimize=True)
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)
        main_layout.addWidget(self.title_bar)

        # 管理员状态提示（自适应高度）
        self.info_label = QLabel("💡 您正在向管理员发送反馈")
        self.info_label.setStyleSheet("color: #666; padding: 8px; background: #f0f4f8; border-radius: 4px;")
        self.info_label.setWordWrap(True)
        self.info_label.setMinimumHeight(30)
        main_layout.addWidget(self.info_label)

        # 聊天记录（占据大部分空间，stretch=1）
        self.chat_display = QTextEdit()
        self.chat_display.setReadOnly(True)
        self.chat_display.setStyleSheet("border: 1px solid #dce1e8; border-radius: 6px; background: #fafafa;")
        main_layout.addWidget(self.chat_display, stretch=1)

        # 输入区（多行，stretch=0）
        input_widget = QWidget()
        input_widget.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Minimum)
        input_layout = QHBoxLayout(input_widget)
        input_layout.setContentsMargins(10, 5, 10, 5)
        self.msg_input = QTextEdit()
        self.msg_input.setPlaceholderText("输入反馈内容...")
        self.msg_input.setMinimumHeight(60)
        self.msg_input.setMaximumHeight(120)
        self.msg_input.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.MinimumExpanding)
        # Ctrl+Enter 发送
        self.msg_input.installEventFilter(self)

        send_btn = QPushButton("发送")
        send_btn.setFixedSize(80, 60)
        send_btn.setStyleSheet("background-color: #2e86c1; color: white; border: none; border-radius: 4px; font-weight: bold;")
        send_btn.clicked.connect(self._send_message)

        input_layout.addWidget(self.msg_input, stretch=1)
        input_layout.addWidget(send_btn)
        main_layout.addWidget(input_widget)

        # 提示标签
        hint = QLabel("⏱ 消息会发送给在线管理员")
        hint.setStyleSheet("color: #999; font-size: 11px;")
        hint.setAlignment(Qt.AlignCenter)
        main_layout.addWidget(hint)

        # 窗口居中
        screen = QApplication.primaryScreen().availableGeometry()
        self.move((screen.width() - self.width()) // 2, (screen.height() - self.height()) // 2)

    def _connect_signals(self):
        self.network_mgr.message_received.connect(self._on_message_received)
        self.client_mgr.clients_changed.connect(self._update_admin_status)

    def _load_history(self):
        self.chat_display.clear()
        msgs = self.message_store.get_messages(self._my_id, limit=100)

        # 过滤：只显示当前用户与管理员之间的消息
        filtered_msgs = []
        for m in msgs:
            if m["sender_id"] != self._my_id and m["target_id"] != self._my_id:
                continue
            if m["sender_id"] != self._my_id:
                other = self.client_mgr.get_client(m["sender_id"])
            else:
                other = self.client_mgr.get_client(m["target_id"])
            if other is None or not other.is_admin:
                continue
            filtered_msgs.append(m)

        if not filtered_msgs:
            self.chat_display.setText("暂无聊天记录")
            return

        for m in filtered_msgs:
            from_me = m["sender_id"] == self._my_id
            sender_name = "我" if from_me else f"管理员 ({m['sender_name']})"
            color = "#2e86c1" if from_me else "#e67e22"
            bg = "#d6eaf8" if from_me else "#fdebd0"
            align = "right" if from_me else "left"
            html = f"""
            <div style="margin: 6px 0; padding: 4px 8px; text-align: {align};">
                <span style="color: {color}; font-weight: bold;">{sender_name}</span>
                <span style="color: #999; font-size: 11px; margin-left: 8px;">{m['timestamp']}</span>
                <br>
                <span style="background: {bg}; padding: 6px 12px; border-radius: 8px; display: inline-block; max-width: 70%; word-wrap: break-word; white-space: pre-wrap;">
                    {m['content']}
                </span>
            </div>
            """
            self.chat_display.insertHtml(html)
        cursor = self.chat_display.textCursor()
        cursor.movePosition(QTextCursor.End)
        self.chat_display.setTextCursor(cursor)

    def _on_message_received(self, msg):
        logger.info(f"[反馈窗口] 收到消息：{msg.sender_id} -> {msg.target_id}")

        # 处理更新通知
        if msg.type == MessageType.UPDATE_AVAILABLE.value:
            logger.info("收到更新通知，准备调用 Updater")
            self.updater.on_update_available(msg)
            return

        # ===== 处理广播消息（在普通用户窗口显示） =====
        if msg.type == MessageType.ADMIN_BROADCAST.value:
            # 这是管理员广播的消息
            content = msg.content
            if isinstance(content, dict):
                broadcast_content = content.get("content", "（空内容）")
                timestamp = content.get("timestamp", msg.timestamp)
                # 显示为广播样式
                html = f"""
                <div style="margin: 12px 0; padding: 8px 12px; text-align: center; background: #fef9e7; border: 1px solid #f9e79f; border-radius: 8px;">
                    <span style="color: #e67e22; font-weight: bold;">📢 广播通知</span>
                    <span style="color: #999; font-size: 11px; margin-left: 8px;">{timestamp}</span>
                    <br>
                    <span style="color: #333; font-size: 14px; display: block; margin-top: 4px;">
                        {broadcast_content}
                    </span>
                </div>
                """
                self.chat_display.insertHtml(html)
                cursor = self.chat_display.textCursor()
                cursor.movePosition(QTextCursor.End)
                self.chat_display.setTextCursor(cursor)
                return

        # 处理普通消息（管理员私聊）
        if msg.sender_id == self._my_id:
            return
        client = self.client_mgr.get_client(msg.sender_id)
        if not client or not client.is_admin:
            return
        if not msg.is_for_me(self._my_id):
            return
        self.message_store.save_message(msg)
        self._load_history()
        self.setWindowTitle("💬 意见反馈 *")
        
    def _send_message(self):
        content = self.msg_input.toPlainText().strip()
        if not content:
            return

        # 优先固定管理员
        target = None
        primary_admin = self.client_mgr.get_primary_admin()
        if primary_admin:
            if primary_admin.is_online:
                target = primary_admin
            else:
                QMessageBox.warning(self, "提示", "管理员当前不在线，消息已暂存，上线后自动发送")
                target = primary_admin

        if not target:
            target = self.client_mgr.get_first_online_admin()
            if not target:
                QMessageBox.warning(self, "提示", "当前没有在线管理员，无法发送消息")
                return

        target_id = target.id
        msg = Message.create(MessageType.MESSAGE, self._my_id, self._my_name, target_id, content)
        self.network_mgr.send_message(msg)
        self.message_store.save_message(msg)
        self._load_history()
        self.msg_input.clear()
        self.setWindowTitle("💬 意见反馈")

    def _update_admin_status(self):
        # 优先显示固定管理员，其次显示在线管理员
        primary = self.client_mgr.get_primary_admin()
        if primary:
            name = primary.name
            status = "在线" if primary.is_online else "离线"
            self.info_label.setText(f"✅ 当前管理员：{name} ({status})")
            self.info_label.setStyleSheet("color: #27ae60; padding: 8px; background: #e8f8f5; border-radius: 4px;")
        else:
            admins = self.client_mgr.get_online_admin()
            if admins:
                names = [a.name for a in admins]
                self.info_label.setText(f"✅ 在线管理员：{', '.join(names)}")
                self.info_label.setStyleSheet("color: #27ae60; padding: 8px; background: #e8f8f5; border-radius: 4px;")
            else:
                self.info_label.setText("⚠️ 当前没有在线管理员")
                self.info_label.setStyleSheet("color: #e67e22; padding: 8px; background: #fef9e7; border-radius: 4px;")

    def _on_update_status(self, status):
        if self._progress_dialog is not None:
            self._progress_dialog.setLabelText(status)
            if not self._progress_dialog.isVisible():
                self._progress_dialog.show()
        else:
            self._progress_dialog = QProgressDialog(status, "取消", 0, 0, self)
            self._progress_dialog.setWindowModality(Qt.WindowModal)
            self._progress_dialog.setMinimumDuration(0)
            self._progress_dialog.canceled.connect(self._on_update_cancel)
            self._progress_dialog.show()
            QApplication.processEvents()

    def _on_update_progress(self, current, total):
        if self._progress_dialog:
            self._progress_dialog.setMaximum(total)
            self._progress_dialog.setValue(current)

    def _on_update_complete(self, success, message):
        if self._progress_dialog:
            try:
                self._progress_dialog.canceled.disconnect(self._on_update_cancel)
            except:
                pass
            self._progress_dialog.close()
            self._progress_dialog = None
        if success:
            QMessageBox.information(self, "更新完成", f"更新成功：{message}")
        else:
            QMessageBox.warning(self, "更新失败", f"更新失败：{message}")

    def _on_update_cancel(self):
        self.updater._cancel_update = True
        if self._progress_dialog:
            self._progress_dialog.close()
            self._progress_dialog = None

    def closeEvent(self, event):
        if hasattr(self, '_status_timer'):
            self._status_timer.stop()
        event.accept()


# ============================================================
# 16. 主入口
# ============================================================
def main():
    # ===== 添加日志文件记录 =====
    import logging
    from datetime import datetime

    # 获取脚本所在目录
    script_dir = os.path.dirname(os.path.abspath(__file__))
    start_time = datetime.now().strftime("%Y%m%d_%H%M%S")
    log_filename = f"net_all_{start_time}.log"
    log_path = os.path.join(script_dir, log_filename)

    # 添加文件 handler
    file_handler = logging.FileHandler(log_path, encoding='utf-8')
    file_handler.setLevel(logging.INFO)
    formatter = logging.Formatter('%(asctime)s | %(levelname)-8s | %(name)s | %(message)s')
    file_handler.setFormatter(formatter)

    root_logger = logging.getLogger()
    root_logger.addHandler(file_handler)

    logger = logging.getLogger("net")
    logger.info(f"=== 程序启动于 {datetime.now().strftime('%Y-%m-%d %H:%M:%S')} ===")
    logger.info(f"日志文件: {log_path}")

    # ===== 全局异常捕获（记录到日志） =====
    def global_exception_handler(exc_type, exc_value, exc_tb):
        logger.error(f"未捕获的异常: {exc_type.__name__}: {exc_value}", exc_info=(exc_type, exc_value, exc_tb))
    sys.excepthook = global_exception_handler

    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling)
    QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps)
    app = QApplication(sys.argv)

    network_mgr = NetworkManager()
    network_mgr.start()
    logger.info("网络模块已启动")

    def stop_net():
        network_mgr.stop()
        logger.info("网络模块已停止")
    app.aboutToQuit.connect(stop_net)

    win = FeedbackWindow()
    win.show()

    sys.exit(app.exec_())


if __name__ == "__main__":
    main()