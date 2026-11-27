"""
network/message_server.py - 消息投递（T4 重写）

旧版：自建 TCP 长度/换行帧，`recv(8192)+split('\n')`，无序列号、无去重、
离线队列只在内存。问题见 `_docs/design/T4-调研-局域网选型.md` R4。

新版：
- 传输 = HTTP POST /api/message（Content-Length 保证帧边界，状态码给出确定交付结果）；
- 失败 = 进持久化发件箱（network/outbox.py），指数退避重发，重启不丢；
- 收到 = 按 message_id 去重（LRU + messages.db 的 UNIQUE 双保险）；
- 仍然对外暴露旧 API：send_message / message_received / flush_pending_messages /
  client_connected / client_disconnected / TCP_PORT，UI 与 admin 层一行不用改。

保留 `TCP_PORT = 12346` 这个名字：现在 12346 跑的是 HTTP，不是裸 TCP，
但端口号没变，旧文档/防火墙规则不用动。
"""

import threading
import time
from collections import OrderedDict
from typing import Optional

from PyQt5.QtCore import QObject, pyqtSignal

from . import netinfo
from .client_manager import ClientManager
from .http_server import LanHttpServer
from .outbox import Outbox
from .protocol import Message, PROTOCOL_VERSION
from utils.file_utils import FileUtils
from utils.logger import get_logger

logger = get_logger(__name__)

TCP_PORT = netinfo.API_PORT  # 兼容旧名字
MAX_SEEN = 4096


class MessageServer(QObject):
    """消息服务器（单例）"""

    _instance = None

    message_received = pyqtSignal(object)
    client_connected = pyqtSignal(str)
    client_disconnected = pyqtSignal(str)

    TCP_PORT = TCP_PORT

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
        self._stop_event = threading.Event()
        self._wake = threading.Event()
        self._retry_thread: Optional[threading.Thread] = None
        self._seen_lock = threading.Lock()
        self._seen: "OrderedDict[str, float]" = OrderedDict()
        self._stats_lock = threading.Lock()
        self._sent_ok = 0
        self._sent_queued = 0
        self._received = 0
        self._version_cache = ("", 0.0)

        outbox_path = FileUtils().get_data_path("network/outbox.json")
        self._outbox = Outbox(outbox_path)

        self._http = LanHttpServer(
            netinfo.API_PORT,
            node_name="api",
            message_handler=self._on_http_message,
            health_provider=self.health_payload,
        )

        # 客户端重新上线时立刻尝试补发，不用等下一个退避周期
        self._on_client_online_signal = self._on_client_online
        try:
            self.client_mgr.client_online.connect(self._on_client_online_signal)
        except Exception as e:
            logger.debug(f"[消息] 连接 client_online 信号失败：{e}")

        self.start()
        logger.info(f"消息服务初始化完成，本机ID：{self.client_mgr.get_my_id()}，端口 {self.TCP_PORT}")

    # ---------- 生命周期 ----------
    def start(self):
        if self._running:
            return
        self._running = True
        self._stop_event.clear()
        ok = self._http.start()
        if not ok:
            logger.error(f"[消息] HTTP 服务启动失败（端口 {self.TCP_PORT}），本机将收不到消息")
        self._retry_thread = threading.Thread(target=self._retry_loop, name="msg-outbox", daemon=True)
        self._retry_thread.start()

    def stop(self):
        if not self._running:
            return
        self._running = False
        self._stop_event.set()
        self._wake.set()
        try:
            self._http.stop()
        except Exception as e:
            logger.warning(f"[消息] 停止 HTTP 服务异常：{e}")
        if self._retry_thread and self._retry_thread.is_alive():
            self._retry_thread.join(timeout=3.0)
            if self._retry_thread.is_alive():
                logger.warning("[消息] 发件箱线程未在 3 秒内结束")
        logger.info(
            f"消息服务已停止（发送成功 {self._sent_ok}，转队列 {self._sent_queued}，"
            f"接收 {self._received}，发件箱剩余 {self._outbox.size()}）"
        )

    def is_running(self) -> bool:
        return self._running and self._http.is_running()

    # ---------- 健康检查 ----------
    def health_payload(self) -> dict:
        version = self._get_app_version()
        is_admin = False
        try:
            from admin.admin_auth import AdminAuth
            is_admin = bool(AdminAuth().is_admin_mode)
        except Exception:
            pass
        return {
            "ok": True,
            "app": "WwxAutoSchedule",
            "protocol": PROTOCOL_VERSION,
            "id": self.client_mgr.get_my_id(),
            "name": self.client_mgr.get_my_name(),
            "version": version,
            "admin": is_admin,
            "outbox": self._outbox.size(),
        }

    def _get_app_version(self) -> str:
        """带 10 秒缓存：health 可能被反复探测"""
        now = time.time()
        if now - self._version_cache[1] < 10.0 and self._version_cache[0]:
            return self._version_cache[0]
        version = ""
        try:
            from core.config_manager import ConfigManager
            version = ConfigManager().get_app_version()
        except Exception:
            version = ""
        self._version_cache = (version, now)
        return version

    # ---------- 发送 ----------
    def send_message(self, msg: Message) -> bool:
        """
        发送消息。语义：
        - True  = 已投递 或 已进入持久化发件箱（稍后自动重试）；
        - False = 连收件人是谁都不知道（无法排队）。
        与旧版一致：离线不算失败。
        """
        target = msg.target_id
        if not target:
            logger.warning("[发送] 目标为空，丢弃")
            return False

        if target == self.client_mgr.get_my_id():
            self._emit_received(msg)
            return True

        if target == "all":
            clients = self.client_mgr.get_online_clients()
            if not clients:
                logger.info("[发送] 广播时无在线客户端")
                return True
            for client in clients:
                if client.id == self.client_mgr.get_my_id():
                    continue
                self._deliver_or_queue(msg, client)
            return True

        client = self.client_mgr.get_client(target)
        if client is None:
            # 旧版行为：目标不在线也要入队。没有地址信息，只能按 ID 记着，
            # 等它下次广播出现（发件箱里的 target 用 ID，重试时再解析）。
            logger.info(f"[发送] 目标未知（可能离线）：{target}，转入发件箱等待其上线")
            self._outbox.enqueue(msg.to_dict(), target)
            self._sent_queued += 1
            return True

        self._deliver_or_queue(msg, client)
        return True

    def _deliver_or_queue(self, msg: Message, client) -> bool:
        if self._post_to(client, msg):
            self._sent_ok += 1
            return True
        self._outbox.enqueue(msg.to_dict(), client.id)
        self._sent_queued += 1
        logger.info(f"[发送] {client.id} 暂时不可达，已入发件箱重试")
        return False

    def _session(self):
        """requests.Session 不是线程安全的：每线程一个"""
        session = getattr(self._tls, "session", None)
        if session is None:
            import requests
            from requests.adapters import HTTPAdapter
            from urllib3.util.retry import Retry

            session = requests.Session()
            retry = Retry(
                total=1, connect=1, read=1, backoff_factor=0.3,
                status_forcelist=(502, 503, 504),
                allowed_methods=frozenset(["POST"]),
                raise_on_status=False,
            )
            adapter = HTTPAdapter(max_retries=retry, pool_connections=8, pool_maxsize=8)
            session.mount("http://", adapter)
            self._tls.session = session
        return session

    _tls = threading.local()

    def _post_to(self, client, msg: Message) -> bool:
        if not getattr(client, "ip", ""):
            logger.debug(f"[发送] {client.id} 没有可用地址，跳过")
            return False
        port = int(client.port or netinfo.API_PORT)
        if not (0 < port < 65536):
            port = netinfo.API_PORT
        url = f"http://{client.ip}:{port}/api/message"
        try:
            resp = self._session().post(
                url,
                data=msg.to_json().encode("utf-8"),
                headers={"Content-Type": "application/json; charset=utf-8"},
                timeout=(2.5, 8.0),
            )
            if resp.status_code == 200:
                try:
                    data = resp.json()
                except Exception:
                    data = {}
                if data.get("ok"):
                    logger.debug(f"[发送] 成功 -> {client.id}（{msg.message_id[:8]}）")
                    return True
            logger.warning(f"[发送] {client.id} 返回 HTTP {resp.status_code}：{resp.text[:200]}")
            return False
        except Exception as e:
            logger.info(f"[发送] {client.id} 失败：{e}")
            return False

    # ---------- 接收 ----------
    def _on_http_message(self, data: dict, client_ip: str = "") -> dict:
        try:
            msg = Message.from_dict(data)
        except Exception as e:
            logger.warning(f"[接收] 消息解析失败，来自 {client_ip}：{e}")
            return {"ok": False, "error": f"invalid message: {e}"}

        if msg.sender_id == self.client_mgr.get_my_id():
            # 自己发给自己的回环（防御）
            return {"ok": True, "duplicate": True}

        if self._is_duplicate(msg.message_id):
            logger.debug(f"[接收] 重复消息，忽略：{msg.message_id[:8]}")
            return {"ok": True, "duplicate": True}

        self._received += 1

        # 能收到 HTTP 就说明对方在线（UDP 广播被防火墙挡住时也能靠这条续命）
        try:
            self.client_mgr.touch_client(msg.sender_id, client_ip, netinfo.API_PORT)
        except Exception:
            pass

        if msg.target_id not in (self.client_mgr.get_my_id(), "all"):
            logger.info(f"[接收] 消息目标不是本机（{msg.target_id}），忽略：{msg.message_id[:8]}")
            return {"ok": True, "ignored": True}

        logger.info(f"[接收] {msg.sender_id} -> {msg.target_id}，类型：{msg.type}，ID：{msg.message_id[:8]}")
        self._emit_received(msg)
        return {"ok": True, "duplicate": False}

    def _emit_received(self, msg: Message):
        try:
            self.message_received.emit(msg)
        except Exception as e:
            logger.error(f"[接收] 信号发射失败：{e}", exc_info=True)

    def _is_duplicate(self, message_id: str) -> bool:
        now = time.time()
        with self._seen_lock:
            if message_id in self._seen:
                return True
            self._seen[message_id] = now
            while len(self._seen) > MAX_SEEN:
                self._seen.popitem(last=False)
        return False

    # ---------- 发件箱重试 ----------
    def _on_client_online(self, client_id: str):
        logger.debug(f"[发件箱] 客户端上线 {client_id}，立即尝试补发")
        self._wake.set()

    def _retry_loop(self):
        while not self._stop_event.is_set():
            try:
                self._retry_once()
            except Exception as e:
                logger.error(f"[发件箱] 重试循环异常：{e}", exc_info=True)
            self._wake.wait(timeout=3.0)
            self._wake.clear()
        logger.debug("[发件箱] 重试线程退出")

    def _retry_once(self):
        entries = self._outbox.due(limit=20)
        for entry in entries:
            if self._stop_event.is_set():
                return
            try:
                msg = Message.from_dict(entry.msg)
            except Exception as e:
                logger.warning(f"[发件箱] 条目损坏，丢弃 {entry.key}：{e}")
                self._outbox.mark_sent(entry)
                continue

            client = self.client_mgr.get_client(entry.target)
            if client is None or not client.ip:
                self._outbox.mark_failed(entry)
                continue

            if self._post_to(client, msg):
                self._outbox.mark_sent(entry)
                self._sent_ok += 1
            else:
                self._outbox.mark_failed(entry)

    # ---------- 兼容旧 API ----------
    def flush_pending_messages(self, client_id: str) -> int:
        """
        旧版：把内存队列推给刚连上的客户端。
        新版：发件箱自动重试，这里只负责"立刻唤醒"，返回待发数量供日志参考。
        """
        self._wake.set()
        return 0

    def outbox_size(self) -> int:
        return self._outbox.size()

    def outbox_snapshot(self):
        return self._outbox.snapshot()
