"""
network/broadcast_server.py - UDP 广播发现服务
【7.4 改进】stop() 等待线程结束；_process_broadcast 全异常捕获；定时器停止健壮化
"""

import socket
import threading
import time
import os
import json
from typing import Optional

from PyQt5.QtCore import QObject, pyqtSignal, QTimer

from .protocol import Message, MessageType, Protocol
from .client_manager import ClientManager
from core.config_manager import ConfigManager
from utils.logger import get_logger
from utils.file_utils import get_data_path

logger = get_logger(__name__)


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
        self._heartbeat_count = 0
        self._received_count = 0

        self._my_id = self.client_mgr.get_my_id()
        self._my_name = self.client_mgr.get_my_name()
        self._local_ip = self._get_local_ip()
        self._subnet_broadcast = self._get_subnet_broadcast()

        logger.info(f"广播服务器初始化，ID：{self._my_id}，IP：{self._local_ip}")

        self._heartbeat_timer = QTimer()
        self._heartbeat_timer.timeout.connect(self._send_heartbeat)
        self._heartbeat_timer.start(5000)
        logger.debug("[广播] 心跳定时器已启动，间隔5秒")

        self._cleanup_timer = QTimer()
        self._cleanup_timer.timeout.connect(self._cleanup_clients)
        self._cleanup_timer.start(30000)
        logger.debug("[广播] 清理定时器已启动，间隔30秒")

        self._admin_status_timer = QTimer()
        self._admin_status_timer.timeout.connect(self._send_admin_status)
        self._admin_status_timer.start(5000)
        logger.debug("[广播] 管理员状态定时器已启动")

        self.start()
        logger.info(f"广播服务器初始化完成，ID：{self._my_id}，IP：{self._local_ip}")

    def get_local_ip(self) -> str:
        return self._local_ip

    def send_admin_status_now(self):
        if self._running:
            self._send_admin_status()
            logger.debug("[广播] 手动触发管理员状态广播")
        else:
            logger.warning("[广播] 服务未运行，无法发送管理员状态")

    def start(self) -> bool:
        if self._running:
            logger.debug("[广播] 服务已在运行")
            return True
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
            logger.debug("[广播] 服务已停止")
            return
        self._running = False
        self._stop_event.set()
        self._send_announce("offline")
        if self._socket:
            try:
                self._socket.close()
            except Exception:
                pass
        # 停止所有定时器
        self._heartbeat_timer.stop()
        self._cleanup_timer.stop()
        self._admin_status_timer.stop()

        # 【关键】等待监听线程结束（超时3秒）
        if self._listen_thread and self._listen_thread.is_alive():
            logger.debug("[广播] 等待监听线程结束...")
            self._listen_thread.join(timeout=3.0)
            if self._listen_thread.is_alive():
                logger.warning("[广播] 监听线程未能在3秒内结束，强制继续")

        logger.info(f"UDP广播服务已停止（共发送心跳 {self._heartbeat_count} 次，收到广播 {self._received_count} 次）")

    def _listen_loop(self):
        while self._running and not self._stop_event.is_set():
            try:
                data, addr = self._socket.recvfrom(4096)
                self._received_count += 1
                self._process_broadcast(data, addr)
            except socket.timeout:
                continue
            except Exception as e:
                if self._running:
                    logger.error(f"接收广播失败：{e}", exc_info=True)

    def _process_broadcast(self, data: bytes, addr: tuple):
        """处理广播包，增加全异常捕获"""
        try:
            msg = Message.from_json(data.decode('utf-8'))
            if msg.sender_id == self._my_id:
                logger.debug(f"[广播] 忽略自身消息：{msg.type}")
                return

            logger.debug(f"[广播] 收到 {msg.type} 从 {msg.sender_id}，地址：{addr}")

            # --- ANNOUNCE ---
            if msg.type == MessageType.ANNOUNCE.value:
                content = msg.content
                if isinstance(content, dict):
                    status = content.get("status", "online")
                    port = content.get("port", 12346)
                    is_admin = content.get("is_admin", False)
                    logger.debug(f"[广播] ANNOUNCE：{msg.sender_id} 状态={status}，管理员={is_admin}，端口={port}")
                    if status == "offline":
                        self.client_mgr.mark_offline(msg.sender_id)
                    else:
                        self.client_mgr.update_client(msg.sender_id, addr[0], port, is_admin)
                    self.broadcast_received.emit(msg)
                else:
                    logger.warning(f"[广播] ANNOUNCE 内容格式错误：{content}")
                return

            # --- ADMIN_SET_CONFIRM ---
            if msg.type == MessageType.ADMIN_SET_CONFIRM.value:
                content = msg.content
                if isinstance(content, dict):
                    admin_id = content.get("admin_id")
                    admin_ip = content.get("admin_ip")
                    config_version = content.get("config_version", 0)
                    logger.info(f"[广播] ADMIN_SET_CONFIRM：{admin_id}，IP：{admin_ip}，版本：{config_version}")
                    if admin_id and admin_ip:
                        self.client_mgr.set_primary_admin(admin_id, admin_ip)
                        local_version = self.config_mgr.get_config_version()
                        if config_version > local_version:
                            logger.info(f"[广播] 更新本地管理员配置：{admin_id}，版本 {local_version} -> {config_version}")
                            self.config_mgr.set_manual_admin(admin_id, admin_ip)
                        self.broadcast_received.emit(msg)
                else:
                    logger.warning(f"[广播] ADMIN_SET_CONFIRM 内容格式错误：{content}")
                return

            # --- ADMIN_UNSET ---
            if msg.type == MessageType.ADMIN_UNSET.value:
                logger.info(f"[广播] ADMIN_UNSET：{msg.sender_id}")
                self.client_mgr.clear_primary_admin()
                manual = self.config_mgr.get_manual_admin()
                if manual.get("is_set") and manual.get("admin_id") == msg.sender_id:
                    logger.info(f"[广播] 清除本地管理员配置：{msg.sender_id}")
                    self.config_mgr.clear_manual_admin()
                self.broadcast_received.emit(msg)
                return

            # --- ADMIN_STATUS ---
            if msg.type == MessageType.ADMIN_STATUS.value:
                content = msg.content
                if isinstance(content, dict):
                    admin_id = content.get("admin_id")
                    admin_ip = content.get("admin_ip")
                    config_version = content.get("config_version", 0)
                    logger.debug(f"[广播] ADMIN_STATUS：{admin_id}，版本：{config_version}")
                    if config_version > self.config_mgr.get_config_version() and admin_id:
                        logger.info(f"[广播] 同步管理员配置：{admin_id}，版本 {self.config_mgr.get_config_version()} -> {config_version}")
                        self.client_mgr.set_primary_admin(admin_id, admin_ip)
                        self.config_mgr.set_manual_admin(admin_id, admin_ip)
                    self.broadcast_received.emit(msg)
                else:
                    logger.warning(f"[广播] ADMIN_STATUS 内容格式错误：{content}")
                return

            # --- ADMIN_BROADCAST ---
            if msg.type == MessageType.ADMIN_BROADCAST.value:
                content = msg.content
                broadcast_id = content.get("broadcast_id") if isinstance(content, dict) else None
                logger.info(f"[广播] ADMIN_BROADCAST：ID={broadcast_id}，来自：{msg.sender_id}")
                self.broadcast_received.emit(msg)
                self._send_broadcast_ack(msg)
                return

            # --- BROADCAST_ACK ---
            if msg.type == MessageType.BROADCAST_ACK.value:
                content = msg.content
                if isinstance(content, dict):
                    broadcast_id = content.get("broadcast_id")
                    client_id = content.get("client_id")
                    logger.debug(f"[广播] BROADCAST_ACK：广播ID={broadcast_id}，来自={client_id}")
                self.broadcast_received.emit(msg)
                return

        except Exception as e:
            logger.error(f"处理广播包失败：{e}", exc_info=True)

    def _send_broadcast(self, message: Message):
        if not self._socket:
            logger.debug("[广播] 套接字未初始化，跳过发送")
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
            logger.debug(f"[广播] 发送 {message.type} 到 {len(targets)} 个目标：{targets}")
            for target in targets:
                try:
                    self._socket.sendto(data, (target, self.BROADCAST_PORT))
                except Exception as e:
                    logger.warning(f"[广播] 发送到 {target} 失败：{e}")
        except Exception as e:
            logger.error(f"发送广播失败：{e}", exc_info=True)

    def _send_announce(self, status: str = "online"):
        try:
            from admin.admin_auth import AdminAuth
            admin_status = AdminAuth().is_admin_mode
            self._heartbeat_count += 1
            logger.debug(f"[广播] 发送 ANNOUNCE：状态={status}，管理员={admin_status}，计数={self._heartbeat_count}")
            msg = Message.create(
                MessageType.ANNOUNCE,
                self._my_id,
                self._my_name,
                "all",
                {
                    "status": status,
                    "ip": self._local_ip,
                    "port": 12346,
                    "is_admin": admin_status
                }
            )
            self._send_broadcast(msg)
        except Exception as e:
            logger.error(f"发送宣告失败：{e}", exc_info=True)

    def _send_heartbeat(self):
        if self._running:
            self._send_announce("online")
        else:
            logger.debug("[广播] 服务未运行，跳过心跳")

    def _send_admin_status(self):
        from admin.admin_auth import AdminAuth
        if not self._running:
            return
        manual = self.config_mgr.get_manual_admin()
        is_admin_mode = AdminAuth().is_admin_mode
        is_fixed_admin = manual.get("is_set", False)

        if not is_fixed_admin and not is_admin_mode:
            logger.debug("[广播] 非管理员模式，跳过 ADMIN_STATUS")
            return

        admin_id = manual.get("admin_id") if is_fixed_admin else self._my_id
        admin_ip = manual.get("admin_ip") if is_fixed_admin else self._local_ip
        config_version = self.config_mgr.get_config_version()

        content = {
            "admin_id": admin_id,
            "admin_ip": admin_ip,
            "config_version": config_version,
            "latest_update": "",
            "broadcast_history": []
        }

        meta_path = os.path.join(get_data_path(), "update", "meta.json")
        if os.path.exists(meta_path):
            try:
                with open(meta_path, 'r', encoding='utf-8') as f:
                    meta = json.load(f)
                content["update_version"] = meta.get("version")
                content["update_zip_name"] = meta.get("zip_name")
                content["update_sha256"] = meta.get("sha256")
                content["update_size"] = meta.get("size")
                content["server_ip"] = self._local_ip
                content["server_port"] = 12347
                logger.debug(f"[广播] 已注入更新信息：版本 {meta.get('version')}")
            except Exception as e:
                logger.warning(f"[广播] 读取 meta.json 失败：{e}")
        else:
            for key in ["update_version", "update_zip_name", "update_sha256", "update_size", "server_ip", "server_port"]:
                content.pop(key, None)

        try:
            logger.debug(f"[广播] 发送 ADMIN_STATUS：管理员={admin_id}，版本={config_version}")
            msg = Message.create(MessageType.ADMIN_STATUS, self._my_id, self._my_name, "all", content)
            self._send_broadcast(msg)
        except Exception as e:
            logger.error(f"发送 ADMIN_STATUS 失败：{e}")

    def _send_broadcast_ack(self, broadcast_msg: Message):
        try:
            content = broadcast_msg.content
            broadcast_id = content.get("broadcast_id") if isinstance(content, dict) else None
            if not broadcast_id:
                logger.debug("[广播] 广播消息无 broadcast_id，跳过 ACK")
                return
            logger.debug(f"[广播] 发送 ACK：广播ID={broadcast_id}")
            ack_content = {
                "broadcast_id": broadcast_id,
                "client_id": self._my_id,
                "client_name": self._my_name
            }
            msg = Message.create(MessageType.BROADCAST_ACK, self._my_id, self._my_name, broadcast_msg.sender_id, ack_content)
            self._send_broadcast(msg)
        except Exception as e:
            logger.error(f"发送 ACK 失败：{e}")

    def _cleanup_clients(self):
        if self._running:
            logger.debug("[广播] 执行客户端超时清理")
            self.client_mgr.cleanup_timeout(90)
        else:
            logger.debug("[广播] 服务未运行，跳过清理")

    def _get_local_ip(self) -> str:
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
            s.close()
            logger.debug(f"[广播] 本机IP：{ip}")
            return ip if ip and ip != "127.0.0.1" else "127.0.0.1"
        except Exception as e:
            logger.warning(f"[广播] 获取本机IP失败：{e}")
            return "127.0.0.1"

    def _get_subnet_broadcast(self) -> str:
        ip = self._local_ip
        if ip and ip != "127.0.0.1":
            parts = ip.split('.')
            if len(parts) == 4:
                bc = f"{parts[0]}.{parts[1]}.{parts[2]}.255"
                logger.debug(f"[广播] 子网广播地址：{bc}")
                return bc
        return ""