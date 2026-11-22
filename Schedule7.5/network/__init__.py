"""
network - 网络通信核心模块

包含：
- protocol: 消息协议定义
- client_manager: 在线客户端管理
- broadcast_server: UDP 广播发现
- message_server: TCP 即时消息
- file_server: HTTP 文件服务
- network_manager: 网络服务统一管理
"""

from .protocol import MessageType, Message, Protocol
from .client_manager import ClientInfo, ClientManager
from .broadcast_server import BroadcastServer
from .message_server import MessageServer
from .file_server import FileServer
from .network_manager import NetworkManager

__all__ = [
    "MessageType",
    "Message",
    "Protocol",
    "ClientInfo",
    "ClientManager",
    "BroadcastServer",
    "MessageServer",
    "FileServer",
    "NetworkManager",
]