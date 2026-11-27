"""
network - 网络通信核心模块（T4 重写版）

包含：
- protocol: 消息协议定义（JSON 结构向后兼容）
- netinfo: 本机 IP / 网卡广播地址（唯一事实来源）
- client_manager: 在线客户端管理（线程安全）
- outbox: 持久化发件箱（store-and-forward）
- http_server: ThreadingHTTPServer + Range/断点续传
- broadcast_server: UDP 广播发现 + 管理员配置同步
- message_server: HTTP 消息投递 + 重试 + 去重
- file_server: 12347 文件服务（更新包 / 日志）
- network_manager: 网络服务统一管理

传输层说明：消息与文件都走 HTTP（端口 12346 / 12347），
不再使用自建 TCP 帧协议；端口号沿用旧值，防火墙规则无需变更。
"""

from .protocol import MessageType, Message, Protocol, PROTOCOL_VERSION
from .client_manager import ClientInfo, ClientManager
from .broadcast_server import BroadcastServer
from .message_server import MessageServer
from .file_server import FileServer
from .network_manager import NetworkManager

__all__ = [
    "MessageType",
    "Message",
    "Protocol",
    "PROTOCOL_VERSION",
    "ClientInfo",
    "ClientManager",
    "BroadcastServer",
    "MessageServer",
    "FileServer",
    "NetworkManager",
]
