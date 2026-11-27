"""
network/broadcast_server.py - UDP 发现与管理员配置同步（T4 重写）

与旧版的差别（对外类名/信号/方法保持不变）：
1. 广播地址不再硬编码 x.x.x.255（旧版假设 /24）：由 netinfo 枚举每张网卡，
   算出真正的定向广播地址，多网卡/非 /24 网段都能通。
2. 心跳 jitter ±1s，避免整班电脑同一毫秒发包互相撞。
3. 收到广播包按 message_id 去重，重复包不再触发 UI 刷新。
4. 心跳改为独立线程（旧版用 QTimer，依赖 Qt 事件循环；无 GUI 场景/测试下不发包）。
5. ADMIN_STATUS 只有在"文件服务自检通过 + ZIP 存在"时才携带更新信息，
   避免把客户端引到一个下载不了的地址（旧版只判断 meta.json 存在）。
6. 停止时发两遍 offline 并等待线程退出，减少"幽灵在线"。

职责边界（和旧版一致）：
- 发现：ANNOUNCE 上线/心跳/下线；
- 管理员配置同步：ADMIN_SET_CONFIRM / ADMIN_UNSET / ADMIN_STATUS；
- 管理员广播的 UDP 确认：ADMIN_BROADCAST / BROADCAST_ACK。
不做消息投递（那是 message_server 的事）。
"""

import json
import os
import random
import socket
import threading
import time
from collections import OrderedDict
from typing import Callable, Optional

from PyQt5.QtCore import QObject, pyqtSignal

from . import netinfo
from .client_manager import ClientManager
from .protocol import Message, MessageType, PROTOCOL_VERSION
from utils.file_utils import get_data_path
from utils.logger import get_logger

logger = get_logger(__name__)


class BroadcastServer(QObject):
    """UDP 广播发现服务（单例）"""

    _instance = None
    broadcast_received = pyqtSignal(Message)

    BROADCAST_PORT = netinfo.UDP_PORT
    BROADCAST_ADDRESS = "255.255.255.255"

    HEARTBEAT_INTERVAL = 5.0
    CLEANUP_INTERVAL = 30.0
    CLIENT_TIMEOUT = 35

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

        self._running = False
        self._socket: Optional[socket.socket] = None
        self._listen_thread: Optional[threading.Thread] = None
        self._tick_thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._seen_lock = threading.Lock()
        self._seen: "OrderedDict[str, float]" = OrderedDict()

        self._heartbeat_count = 0
        self._received_count = 0
        self._seq = 0
        self._local_ip = netinfo.get_primary_ip()

        # NetworkManager 注入：文件服务是否真的可用（决定要不要广播更新信息）
        self.file_ready_provider: Optional[Callable[[], bool]] = None

        logger.info(f"广播服务初始化，ID：{self.client_mgr.get_my_id()}，IP：{self._local_ip}")
        self.start()

    # ---------- 对外 ----------
    def get_local_ip(self) -> str:
        self._local_ip = netinfo.get_primary_ip()
        return self._local_ip

    def send_admin_status_now(self, reason: str = "手动"):
        if not self._running:
            logger.warning("[广播] 服务未运行，无法发送管理员状态")
            return False
        logger.info(f"[广播] {reason}触发管理员状态广播")
        return self._send_admin_status()

    # ---------- 生命周期 ----------
    def start(self) -> bool:
        if self._running:
            return True
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            try:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 256 * 1024)
            except Exception:
                pass
            sock.bind(("", self.BROADCAST_PORT))
            sock.settimeout(1.0)
            self._socket = sock
            self._running = True
            self._stop_event.clear()

            self._listen_thread = threading.Thread(
                target=self._listen_loop, name="udp-discovery-rx", daemon=True
            )
            self._listen_thread.start()
            self._tick_thread = threading.Thread(
                target=self._tick_loop, name="udp-discovery-tx", daemon=True
            )
            self._tick_thread.start()

            self._send_announce("online")
            logger.info(f"UDP 广播服务已启动，端口 {self.BROADCAST_PORT}，广播目标 {netinfo.get_broadcast_targets()}")
            return True
        except Exception as e:
            self._running = False
            logger.error(f"启动广播服务失败（端口 {self.BROADCAST_PORT}）：{e}", exc_info=True)
            return False

    def stop(self):
        if not self._running:
            return
        self._running = False
        self._stop_event.set()

        # 下线通知发两遍：局域网 UDP 丢包是常态
        for _ in range(2):
            try:
                self._send_announce("offline")
            except Exception:
                pass
            time.sleep(0.05)

        try:
            if self._socket:
                self._socket.close()
        except Exception:
            pass

        for thread in (self._listen_thread, self._tick_thread):
            if thread and thread.is_alive():
                thread.join(timeout=3.0)
                if thread.is_alive():
                    logger.warning(f"[广播] 线程 {thread.name} 未在 3 秒内结束")

        logger.info(
            f"UDP 广播服务已停止（发送心跳 {self._heartbeat_count} 次，收到广播 {self._received_count} 次）"
        )

    # ---------- 收发线程 ----------
    def _tick_loop(self):
        """心跳线程：每 5s ±1s 发一次，30s 清一次超时"""
        last_cleanup = time.time()
        while not self._stop_event.is_set():
            delay = self.HEARTBEAT_INTERVAL + random.uniform(-1.0, 1.0)
            if self._stop_event.wait(max(0.5, delay)):
                break
            try:
                self._send_announce("online")
                self._send_admin_status()
            except Exception as e:
                logger.error(f"[广播] 心跳发送异常：{e}", exc_info=True)

            if time.time() - last_cleanup >= self.CLEANUP_INTERVAL:
                last_cleanup = time.time()
                try:
                    removed = self.client_mgr.cleanup_timeout(self.CLIENT_TIMEOUT)
                    if removed:
                        logger.info(f"[广播] 超时清理：{removed} 个客户端离线")
                except Exception as e:
                    logger.error(f"[广播] 清理异常：{e}", exc_info=True)

    def _listen_loop(self):
        while self._running and not self._stop_event.is_set():
            try:
                data, addr = self._socket.recvfrom(65535)
                self._received_count += 1
                self._process_broadcast(data, addr)
            except socket.timeout:
                continue
            except OSError:
                # stop() 关闭 socket 时会走到这里
                if self._running:
                    logger.debug("[广播] socket 已关闭")
                break
            except Exception as e:
                if self._running:
                    logger.error(f"接收广播失败：{e}", exc_info=True)

    # ---------- 解析 ----------
    def _process_broadcast(self, data: bytes, addr: tuple):
        try:
            msg = Message.from_json(data.decode("utf-8"))
        except Exception as e:
            logger.debug(f"[广播] 无法解析来自 {addr} 的数据包：{e}")
            return

        if msg.sender_id == self.client_mgr.get_my_id():
            return
        if self._is_duplicate(msg.message_id):
            return

        try:
            handler = {
                MessageType.ANNOUNCE.value: self._handle_announce,
                MessageType.ADMIN_SET_CONFIRM.value: self._handle_admin_set_confirm,
                MessageType.ADMIN_UNSET.value: self._handle_admin_unset,
                MessageType.ADMIN_STATUS.value: self._handle_admin_status,
                MessageType.ADMIN_BROADCAST.value: self._handle_admin_broadcast,
                MessageType.BROADCAST_ACK.value: self._handle_broadcast_ack,
            }.get(msg.type)
            if handler is None:
                logger.debug(f"[广播] 忽略类型 {msg.type}（来自 {msg.sender_id}）")
                return
            handler(msg, addr)
        except Exception as e:
            logger.error(f"处理广播包失败（{msg.type} 来自 {msg.sender_id}）：{e}", exc_info=True)

    def _handle_announce(self, msg: Message, addr: tuple):
        content = msg.content if isinstance(msg.content, dict) else {}
        status = content.get("status", "online")
        port = int(content.get("port") or netinfo.API_PORT)
        is_admin = bool(content.get("is_admin", False))
        name = msg.sender_name or content.get("name") or ""

        if status == "offline":
            self.client_mgr.mark_offline(msg.sender_id)
        else:
            self.client_mgr.update_client(msg.sender_id, addr[0], port, is_admin, name=name)
        self.broadcast_received.emit(msg)

    def _handle_admin_set_confirm(self, msg: Message, addr: tuple):
        self.apply_admin_set_confirm(msg)
        self.broadcast_received.emit(msg)

    def apply_admin_set_confirm(self, msg: Message) -> bool:
        """
        应用"设置固定管理员"（UDP 与 HTTP 两条路径共用）。
        旧版只处理 UDP，但管理员窗口实际是通过 send_message（TCP）发的，
        等于这条同步从来没生效过，只靠 5 秒一次的 ADMIN_STATUS 兜底。
        """
        content = msg.content if isinstance(msg.content, dict) else {}
        admin_id = content.get("admin_id")
        admin_ip = content.get("admin_ip")
        config_version = int(content.get("config_version", 0) or 0)
        if not admin_id or not admin_ip:
            logger.warning(f"[广播] ADMIN_SET_CONFIRM 内容不完整：{content}")
            return False

        self.client_mgr.set_primary_admin(admin_id, admin_ip)
        try:
            from core.config_manager import ConfigManager
            config_mgr = ConfigManager()
            if config_version > config_mgr.get_config_version():
                logger.info(f"[广播] 同步管理员配置：{admin_id}，版本 -> {config_version}")
                config_mgr.set_manual_admin(admin_id, admin_ip)
        except Exception as e:
            logger.error(f"[广播] 保存管理员配置失败：{e}")
        return True

    def _handle_admin_unset(self, msg: Message, addr: tuple):
        self.apply_admin_unset(msg)
        self.broadcast_received.emit(msg)

    def apply_admin_unset(self, msg: Message) -> bool:
        """应用"取消管理员"（UDP 与 HTTP 共用）"""
        self.client_mgr.clear_primary_admin()
        try:
            from core.config_manager import ConfigManager
            config_mgr = ConfigManager()
            manual = config_mgr.get_manual_admin()
            if manual.get("is_set") and manual.get("admin_id") == msg.sender_id:
                logger.info(f"[广播] 清除本地管理员配置：{msg.sender_id}")
                config_mgr.clear_manual_admin()
        except Exception as e:
            logger.error(f"[广播] 清除管理员配置失败：{e}")
        return True

    def _handle_admin_status(self, msg: Message, addr: tuple):
        content = msg.content if isinstance(msg.content, dict) else {}
        admin_id = content.get("admin_id")
        admin_ip = content.get("admin_ip")
        config_version = int(content.get("config_version", 0) or 0)
        if not admin_id:
            return
        try:
            from core.config_manager import ConfigManager
            config_mgr = ConfigManager()
            if config_version > config_mgr.get_config_version():
                logger.info(f"[广播] 同步管理员配置：{admin_id}，版本 -> {config_version}")
                self.client_mgr.set_primary_admin(admin_id, admin_ip)
                config_mgr.set_manual_admin(admin_id, admin_ip)
        except Exception as e:
            logger.error(f"[广播] 处理 ADMIN_STATUS 失败：{e}")
        self.broadcast_received.emit(msg)

    def _handle_admin_broadcast(self, msg: Message, addr: tuple):
        content = msg.content if isinstance(msg.content, dict) else {}
        logger.info(f"[广播] ADMIN_BROADCAST：{content.get('broadcast_id')}，来自 {msg.sender_id}")
        self.broadcast_received.emit(msg)
        self._send_broadcast_ack(msg)

    def _handle_broadcast_ack(self, msg: Message, addr: tuple):
        self.broadcast_received.emit(msg)

    def _is_duplicate(self, message_id: str) -> bool:
        with self._seen_lock:
            if message_id in self._seen:
                return True
            self._seen[message_id] = time.time()
            while len(self._seen) > 1024:
                self._seen.popitem(last=False)
        return False

    # ---------- 发送 ----------
    def _broadcast_targets(self) -> list:
        targets = list(netinfo.get_broadcast_targets())
        # 兜底：极端情况下（无网卡/枚举失败）仍尝试受限广播
        if self.BROADCAST_ADDRESS not in targets:
            targets.insert(0, self.BROADCAST_ADDRESS)
        return targets

    def _send_broadcast(self, message: Message) -> bool:
        if not self._socket:
            return False
        data = message.to_json().encode("utf-8")
        ok = False
        for target in self._broadcast_targets():
            try:
                self._socket.sendto(data, (target, self.BROADCAST_PORT))
                ok = True
            except Exception as e:
                logger.debug(f"[广播] 发送到 {target} 失败：{e}")
        if not ok:
            logger.debug(f"[广播] 所有广播地址均发送失败（类型 {message.type}）")
        return ok

    def _send_announce(self, status: str = "online"):
        try:
            from admin.admin_auth import AdminAuth
            is_admin = bool(AdminAuth().is_admin_mode)
        except Exception:
            is_admin = False

        try:
            from core.config_manager import ConfigManager
            version = ConfigManager().get_app_version()
        except Exception:
            version = ""

        self._local_ip = netinfo.get_primary_ip()
        self._seq += 1
        self._heartbeat_count += 1
        msg = Message.create(
            MessageType.ANNOUNCE,
            self.client_mgr.get_my_id(),
            self.client_mgr.get_my_name(),
            "all",
            {
                "status": status,
                "ip": self._local_ip,
                "port": netinfo.API_PORT,
                "file_port": netinfo.FILE_PORT,
                "is_admin": is_admin,
                "version": version,
                "protocol": PROTOCOL_VERSION,
                "seq": self._seq,
            },
        )
        if status == "offline":
            logger.debug("[广播] 发送下线通知")
        self._send_broadcast(msg)

    def _send_admin_status(self) -> bool:
        """管理员状态（含更新信息）。非管理员直接跳过"""
        if not self._running:
            return False
        try:
            from admin.admin_auth import AdminAuth
            is_admin_mode = bool(AdminAuth().is_admin_mode)
        except Exception:
            is_admin_mode = False

        try:
            from core.config_manager import ConfigManager
            config_mgr = ConfigManager()
            manual = config_mgr.get_manual_admin()
        except Exception as e:
            logger.debug(f"[广播] 读取配置失败：{e}")
            return False

        is_fixed_admin = bool(manual.get("is_set", False))
        if not is_fixed_admin and not is_admin_mode:
            return False

        admin_id = manual.get("admin_id") if is_fixed_admin else self.client_mgr.get_my_id()
        admin_ip = manual.get("admin_ip") if is_fixed_admin else netinfo.get_primary_ip()
        config_version = config_mgr.get_config_version()

        content = {
            "admin_id": admin_id,
            "admin_ip": admin_ip,
            "config_version": config_version,
            "latest_update": "",
            "broadcast_history": [],
            "api_port": netinfo.API_PORT,
            "protocol": PROTOCOL_VERSION,
        }

        update_info = self._build_update_info()
        if update_info:
            content.update(update_info)

        msg = Message.create(
            MessageType.ADMIN_STATUS,
            self.client_mgr.get_my_id(),
            self.client_mgr.get_my_name(),
            "all",
            content,
        )
        return self._send_broadcast(msg)

    def _build_update_info(self) -> Optional[dict]:
        """
        只有"ZIP 存在 + 文件服务真的能服务"时才返回更新信息。
        宁可少发一次通知，也不要把客户端引到一个 404/连接拒绝的地址。
        """
        meta_path = os.path.join(get_data_path(), "update", "meta.json")
        if not os.path.exists(meta_path):
            return None
        try:
            with open(meta_path, "r", encoding="utf-8") as f:
                meta = json.load(f)
            version = meta.get("version")
            zip_name = meta.get("zip_name")
            sha256 = meta.get("sha256")
            size = meta.get("size")
            if not all([version, zip_name, sha256]):
                logger.warning(f"[广播] meta.json 字段不完整，暂不广播更新：{meta}")
                return None
            zip_path = os.path.join(get_data_path(), "update", zip_name)
            if not os.path.isfile(zip_path):
                logger.warning(f"[广播] 更新包不存在，暂不广播：{zip_path}")
                return None

            ready = True
            if self.file_ready_provider is not None:
                try:
                    ready = bool(self.file_ready_provider())
                except Exception as e:
                    logger.warning(f"[广播] 文件服务状态检查失败：{e}")
                    ready = False
            if not ready:
                logger.warning("[广播] 文件服务未就绪，暂不广播更新")
                return None

            return {
                "update_version": version,
                "update_zip_name": zip_name,
                "update_sha256": sha256,
                "update_size": size,
                "update_file_url": f"http://{netinfo.get_primary_ip()}:{netinfo.FILE_PORT}/{zip_name}",
                "server_ip": netinfo.get_primary_ip(),
                # 多网卡（有线+无线+虚拟网卡）时客户端不一定够得着主 IP，
                # 把本机所有 IPv4 都给出去，客户端会逐个探测可用的那个。
                "server_ips": self._candidate_server_ips(),
                "server_port": netinfo.FILE_PORT,
            }
        except Exception as e:
            logger.warning(f"[广播] 读取 meta.json 失败：{e}")
            return None

    def _candidate_server_ips(self) -> list:
        primary = netinfo.get_primary_ip()
        ips = [primary] if primary and primary != "127.0.0.1" else []
        for ip in netinfo.get_local_ips():
            if ip not in ips:
                ips.append(ip)
        return ips

    def _send_broadcast_ack(self, broadcast_msg: Message):
        try:
            content = broadcast_msg.content if isinstance(broadcast_msg.content, dict) else {}
            broadcast_id = content.get("broadcast_id")
            if not broadcast_id:
                return
            ack = Message.create(
                MessageType.BROADCAST_ACK,
                self.client_mgr.get_my_id(),
                self.client_mgr.get_my_name(),
                broadcast_msg.sender_id,
                {
                    "broadcast_id": broadcast_id,
                    "client_id": self.client_mgr.get_my_id(),
                    "client_name": self.client_mgr.get_my_name(),
                },
            )
            self._send_broadcast(ack)
            logger.debug(f"[广播] 已确认 ADMIN_BROADCAST：{broadcast_id}")
        except Exception as e:
            logger.error(f"[广播] 发送 ACK 失败：{e}")
