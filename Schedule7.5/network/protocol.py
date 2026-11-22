"""
network/protocol.py - 消息协议定义

包含：
- MessageType: 所有消息类型枚举（21种）
- Message: 消息数据类，支持 JSON 序列化
- Protocol: 工具方法（生成ID、解析ID、显示名）
"""

import json
import uuid
import os
from enum import Enum
from dataclasses import dataclass, asdict
from datetime import datetime
from typing import Any, Optional, Tuple


class MessageType(Enum):
    """消息类型枚举"""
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
            type=msg_type.value,
            sender_id=sender_id,
            sender_name=sender_name,
            target_id=target_id,
            content=content,
            timestamp=timestamp or datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            message_id=message_id or str(uuid.uuid4())
        )

    def to_json(self) -> str:
        """序列化为 JSON 字符串"""
        return json.dumps(asdict(self), ensure_ascii=False)

    @classmethod
    def from_json(cls, json_str: str) -> "Message":
        """从 JSON 字符串反序列化"""
        data = json.loads(json_str)
        return cls(**data)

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