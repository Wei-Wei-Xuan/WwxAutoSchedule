"""
network/protocol.py - 消息协议定义（T4 重写）

与旧版保持 JSON 结构兼容：
    {type, sender_id, sender_name, target_id, content, timestamp, message_id}

重写点：
1. 新增 PROTOCOL_VERSION，广播/健康检查里带版本，便于混跑期排障；
2. from_dict / from_json 容错：缺字段补默认值、多余字段忽略，
   避免旧版本多塞一个字段就把新版本解析打崩；
3. Message 提供 to_dict()，发件箱持久化直接复用。

消息类型枚举值**不得改动**：UDP 广播包、messages.db 里的历史记录都依赖它。
"""

import json
import uuid
import os
from enum import Enum
from dataclasses import dataclass, asdict
from datetime import datetime
from typing import Any, Optional, Tuple


# 局域网协议版本：2 = HTTP 传输 + 持久化发件箱（本文件所在版本）
PROTOCOL_VERSION = 2

# 端口约定（旧版沿用，新增 HTTP 只换协议不换端口）
UDP_DISCOVERY_PORT = 12345
HTTP_API_PORT = 12346
HTTP_FILE_PORT = 12347


class MessageType(Enum):
    """消息类型枚举（实测 20 种，值不可改；旧文档称 21 种，以代码为准）"""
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
    # ===== 管理员相关 =====
    ADMIN_SET_REQUEST = "admin_set_request"
    ADMIN_SET_CONFIRM = "admin_set_confirm"
    ADMIN_UNSET = "admin_unset"
    ADMIN_STATUS = "admin_status"
    ADMIN_BROADCAST = "admin_broadcast"
    BROADCAST_ACK = "broadcast_ack"


def now_str() -> str:
    """本地时间字符串，与历史数据格式一致"""
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


@dataclass
class Message:
    """消息数据类"""
    type: str
    sender_id: str
    sender_name: str
    target_id: str
    content: Any
    timestamp: str
    message_id: str

    @classmethod
    def create(
        cls,
        msg_type: MessageType,
        sender_id: str,
        sender_name: str,
        target_id: str,
        content: Any,
        timestamp: Optional[str] = None,
        message_id: Optional[str] = None
    ) -> "Message":
        """工厂方法：创建 Message 实例"""
        return cls(
            type=msg_type.value if isinstance(msg_type, MessageType) else str(msg_type),
            sender_id=sender_id,
            sender_name=sender_name,
            target_id=target_id,
            content=content,
            timestamp=timestamp or now_str(),
            message_id=message_id or str(uuid.uuid4())
        )

    def to_dict(self) -> dict:
        return asdict(self)

    def to_json(self) -> str:
        """序列化为 JSON 字符串"""
        return json.dumps(asdict(self), ensure_ascii=False)

    @classmethod
    def from_dict(cls, data: dict) -> "Message":
        """从字典构建（容错：缺字段补默认，未知字段丢弃）"""
        if not isinstance(data, dict):
            raise ValueError(f"消息必须是对象，实际为 {type(data).__name__}")

        msg_type = data.get("type")
        if not msg_type:
            raise ValueError("消息缺少 type 字段")

        return cls(
            type=str(msg_type),
            sender_id=str(data.get("sender_id") or ""),
            sender_name=str(data.get("sender_name") or ""),
            target_id=str(data.get("target_id") or "all"),
            content=data.get("content"),
            timestamp=str(data.get("timestamp") or now_str()),
            message_id=str(data.get("message_id") or uuid.uuid4()),
        )

    @classmethod
    def from_json(cls, json_str: str) -> "Message":
        """从 JSON 字符串反序列化（兼容旧版多字段/少字段）"""
        return cls.from_dict(json.loads(json_str))

    def is_broadcast(self) -> bool:
        """判断是否为广播消息"""
        return self.target_id == "all"

    def is_for_me(self, my_id: str) -> bool:
        """判断消息是否发给自己"""
        return self.target_id == "all" or self.target_id == my_id


class Protocol:
    """协议工具类"""

    @staticmethod
    def get_local_id(class_name: str, computer_name: str = None) -> str:
        """生成本地唯一ID：班级名@计算机名"""
        computer_name = computer_name or os.environ.get("COMPUTERNAME", "UNKNOWN")
        return f"{class_name}@{computer_name}"

    @staticmethod
    def parse_id(full_id: str) -> Tuple[str, str]:
        """解析ID，返回 (班级名, 计算机名)"""
        if "@" in full_id:
            return full_id.split("@", 1)
        return full_id, ""

    @staticmethod
    def get_display_name(full_id: str) -> str:
        """获取显示名称（班级名部分）"""
        return Protocol.parse_id(full_id)[0]
