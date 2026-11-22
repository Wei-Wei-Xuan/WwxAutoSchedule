"""
network/message_server.py - TCP 即时消息服务
【7.4 改进】stop() 等待所有线程结束；异常堆栈完整记录
"""

import socket
import threading
from typing import Optional, Dict, List

from PyQt5.QtCore import QObject, pyqtSignal

from .protocol import Message, MessageType
from .client_manager import ClientManager
from utils.logger import get_logger

logger = get_logger(__name__)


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
        self._pending_messages: Dict[str, List[Message]] = {}
        self._client_threads: List[threading.Thread] = []   # 跟踪处理线程

        self.start()
        logger.info(f"TCP消息服务器初始化完成，本机ID：{self._my_id}")

    def start(self):
        if self._running:
            logger.debug("[TCP] 服务已在运行")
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
            logger.debug("[TCP] 服务已停止，无需重复停止")
            return
        self._running = False
        self._stop_event.set()

        # 关闭所有客户端连接
        with self._connection_lock:
            for client_id, sock in list(self._connections.items()):
                try:
                    sock.close()
                    logger.debug(f"[TCP] 关闭连接：{client_id}")
                except Exception as e:
                    logger.debug(f"[TCP] 关闭连接失败 {client_id}：{e}")
            self._connections.clear()

        # 关闭服务器套接字
        if self._server_socket:
            try:
                self._server_socket.close()
            except Exception as e:
                logger.debug(f"[TCP] 关闭服务端套接字失败：{e}")

        # 等待服务器线程结束
        if self._server_thread and self._server_thread.is_alive():
            logger.debug("[TCP] 等待服务器线程结束...")
            self._server_thread.join(timeout=3.0)
            if self._server_thread.is_alive():
                logger.warning("[TCP] 服务器线程未能在3秒内结束")

        # 等待所有客户端处理线程结束（最多3秒）
        for t in self._client_threads:
            if t.is_alive():
                t.join(timeout=0.5)
        self._client_threads.clear()

        logger.info("TCP消息服务器已停止")

    def _accept_loop(self):
        while self._running and not self._stop_event.is_set():
            try:
                client_sock, addr = self._server_socket.accept()
                logger.debug(f"[TCP] 接受连接，地址：{addr}")
                t = threading.Thread(target=self._handle_client, args=(client_sock, addr), daemon=True)
                t.start()
                with self._connection_lock:
                    self._client_threads.append(t)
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
                        logger.debug(f"[TCP] {client_id or addr} 连接已关闭（recv 返回空）")
                        break
                    for line in data.decode('utf-8').split('\n'):
                        if not line.strip():
                            continue
                        msg = Message.from_json(line)
                        if not client_id:
                            client_id = msg.sender_id
                            with self._connection_lock:
                                self._connections[client_id] = client_sock
                            logger.info(f"[TCP] 客户端连接建立：{client_id}，地址：{addr}")
                            self.client_connected.emit(client_id)
                            count = self.flush_pending_messages(client_id)
                            if count > 0:
                                logger.info(f"[TCP] 推送 {count} 条离线消息给 {client_id}")
                        self._process_incoming_message(msg, client_sock)
                except socket.timeout:
                    continue
                except Exception as e:
                    logger.error(f"[TCP] 处理客户端数据异常：{e}", exc_info=True)
                    break
        except Exception as e:
            logger.error(f"[TCP] 客户端处理异常：{e}", exc_info=True)
        finally:
            if client_id:
                with self._connection_lock:
                    self._connections.pop(client_id, None)
                self.client_disconnected.emit(client_id)
                logger.info(f"[TCP] 客户端断开：{client_id}")
            try:
                client_sock.close()
            except Exception:
                pass

    def _process_incoming_message(self, msg: Message, sock: socket.socket):
        logger.info(f"[消息] 收到：{msg.sender_id} -> {msg.target_id}，类型：{msg.type}，消息ID：{msg.message_id[:8]}")
        if msg.target_id == self._my_id or msg.target_id == "all":
            logger.debug(f"[消息] 目标匹配本机，转发到 message_received 信号")
            self.message_received.emit(msg)
        else:
            logger.debug(f"[消息] 目标不是本机，尝试转发到 {msg.target_id}")
            self._forward_message(msg)

    def _forward_message(self, msg: Message):
        target_id = msg.target_id
        if target_id == self._my_id:
            return

        with self._connection_lock:
            target_sock = self._connections.get(target_id)

        if target_sock:
            logger.debug(f"[转发] 目标在线 {target_id}，直接发送")
            self._send_to_socket(target_sock, msg)
        else:
            pending = self._pending_messages.setdefault(target_id, [])
            pending.append(msg)
            logger.info(f"[转发] 目标离线 {target_id}，存入队列（当前 {len(pending)} 条）")

    def _send_to_socket(self, sock: socket.socket, msg: Message) -> bool:
        try:
            data = (msg.to_json() + '\n').encode('utf-8')
            sock.sendall(data)
            logger.debug(f"[发送] 成功，消息ID：{msg.message_id[:8]}，目标：{msg.target_id}")
            return True
        except Exception as e:
            logger.error(f"[发送] 失败，消息ID：{msg.message_id[:8]}，错误：{e}")
            return False

    def _connect_to_client(self, target_id: str) -> Optional[socket.socket]:
        client_info = self.client_mgr.get_client(target_id)
        if not client_info:
            logger.warning(f"[连接] 目标不存在：{target_id}")
            return None
        if not client_info.is_online:
            logger.warning(f"[连接] 目标不在线：{target_id}")
            return None

        with self._connection_lock:
            if target_id in self._connections:
                logger.debug(f"[连接] 目标 {target_id} 已有连接，复用")
                return self._connections[target_id]

        try:
            logger.info(f"[连接] 主动连接到 {target_id} ({client_info.ip}:{self.TCP_PORT})")
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.settimeout(5.0)
            sock.connect((client_info.ip, self.TCP_PORT))

            with self._connection_lock:
                self._connections[target_id] = sock

            t = threading.Thread(target=self._handle_client, args=(sock, (client_info.ip, self.TCP_PORT)), daemon=True)
            t.start()
            with self._connection_lock:
                self._client_threads.append(t)

            logger.info(f"[连接] 连接成功：{target_id}")
            return sock

        except socket.timeout:
            logger.warning(f"[连接] 连接超时：{target_id}")
            return None
        except ConnectionRefusedError:
            logger.warning(f"[连接] 连接被拒绝：{target_id}（目标未监听或防火墙阻挡）")
            return None
        except Exception as e:
            logger.error(f"[连接] 连接失败 {target_id}：{e}")
            return None

    def send_message(self, msg: Message) -> bool:
        target_id = msg.target_id
        msg_id_short = msg.message_id[:8]
        logger.info(f"[发送] 开始：{msg.sender_id} -> {target_id}，类型：{msg.type}，ID：{msg_id_short}")

        if target_id == self._my_id:
            logger.debug(f"[发送] 目标为本机，触发 message_received 信号")
            self.message_received.emit(msg)
            return True

        if target_id == "all":
            success = True
            with self._connection_lock:
                client_count = len(self._connections)
                logger.debug(f"[广播] 发送到 {client_count} 个在线客户端")
                for client_id, sock in list(self._connections.items()):
                    if not self._send_to_socket(sock, msg):
                        success = False
                        logger.warning(f"[广播] 发送到 {client_id} 失败")
            logger.info(f"[发送] 广播完成，成功：{success}")
            return success

        if not self.client_mgr.is_online(target_id):
            pending = self._pending_messages.setdefault(target_id, [])
            pending.append(msg)
            logger.info(f"[发送] 目标离线，存入队列 {target_id}（当前 {len(pending)} 条）")
            return True

        with self._connection_lock:
            target_sock = self._connections.get(target_id)

        if not target_sock:
            logger.debug(f"[发送] 目标在线但无现有连接，尝试主动连接 {target_id}")
            target_sock = self._connect_to_client(target_id)

        if target_sock:
            if self._send_to_socket(target_sock, msg):
                logger.info(f"[发送] 成功：{target_id}，ID：{msg_id_short}")
                return True
            else:
                pending = self._pending_messages.setdefault(target_id, [])
                pending.append(msg)
                logger.warning(f"[发送] 发送失败，存入队列 {target_id}")
                return True
        else:
            pending = self._pending_messages.setdefault(target_id, [])
            pending.append(msg)
            logger.warning(f"[发送] 无法连接，存入队列 {target_id}")
            return True

    def flush_pending_messages(self, client_id: str) -> int:
        with self._connection_lock:
            sock = self._connections.get(client_id)
        if not sock:
            logger.debug(f"[离线队列] {client_id} 无连接，无法推送")
            return 0

        pending = self._pending_messages.pop(client_id, [])
        if not pending:
            logger.debug(f"[离线队列] {client_id} 无待推送消息")
            return 0

        logger.info(f"[离线队列] 开始推送 {len(pending)} 条消息给 {client_id}")
        count = 0
        for msg in pending:
            if self._send_to_socket(sock, msg):
                count += 1
                logger.debug(f"[离线队列] 推送成功：{msg.message_id[:8]}")
            else:
                logger.warning(f"[离线队列] 推送失败：{msg.message_id[:8]}")
        logger.info(f"[离线队列] 完成，成功 {count}/{len(pending)} 条")
        return count