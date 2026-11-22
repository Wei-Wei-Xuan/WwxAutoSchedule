"""
admin/broadcast_manager.py - 广播与 ACK 管理

职责：
- 发送管理员广播（ADMIN_BROADCAST）
- 收集客户端 ACK 确认
- 超时重发（10秒，最多3次）
- 保留最近10条广播历史
"""

import time
from typing import List, Dict

from PyQt5.QtCore import QObject, pyqtSignal, QTimer

from network.protocol import Message, MessageType
from network.client_manager import ClientManager
from utils.logger import get_logger

logger = get_logger(__name__)


class AdminBroadcastManager(QObject):
    """管理员广播管理器（由 AdminWindow 实例化）"""
    broadcast_status_updated = pyqtSignal(dict)

    def __init__(self):
        super().__init__()
        self._broadcast_history: List[dict] = []
        self._pending_acks: Dict[str, dict] = {}
        self._broadcast_counter = 0
        self._total_retries = 0

        self._client_mgr = ClientManager()
        self._network_mgr = None

        # 定时检查超时重发（3秒一次）
        self._retry_timer = QTimer()
        self._retry_timer.timeout.connect(self._check_pending_acks)
        self._retry_timer.start(3000)

        logger.info("AdminBroadcastManager 初始化完成")

    def _get_network_mgr(self):
        """延迟获取 NetworkManager 单例"""
        if self._network_mgr is None:
            from network.network_manager import NetworkManager
            self._network_mgr = NetworkManager()
            logger.debug("[广播管理器] 获取 NetworkManager 实例")
        return self._network_mgr

    def send_broadcast(self, content: str, sender_id: str, sender_name: str):
        """发送一条广播"""
        self._broadcast_counter += 1
        broadcast_id = f"bcast_{self._broadcast_counter}_{int(time.time())}"
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        logger.info(f"[广播管理器] 发送广播 #{broadcast_id}，内容：{content[:30]}...")

        # 记录历史
        self._broadcast_history.append({
            "id": broadcast_id,
            "content": content[:50] + ("..." if len(content) > 50 else ""),
            "full_content": content,
            "time": timestamp,
            "sender": sender_name
        })
        if len(self._broadcast_history) > 10:
            removed = self._broadcast_history.pop(0)
            logger.debug(f"[广播管理器] 历史已满，移除最早记录：{removed['id']}")

        # 构造广播消息
        broadcast_content = {
            "broadcast_id": broadcast_id,
            "content": content,
            "timestamp": timestamp
        }
        msg = Message.create(
            MessageType.ADMIN_BROADCAST,
            sender_id,
            sender_name,
            "all",
            broadcast_content
        )

        # 发送
        success = self._get_network_mgr().send_message(msg)
        logger.debug(f"[广播管理器] 发送结果：{success}")

        # 加入待确认列表
        online_clients = self._client_mgr.get_online_clients()
        pending_clients = {
            c.id: {"name": c.name, "acked": False}
            for c in online_clients if c.id != sender_id
        }
        self._pending_acks[broadcast_id] = {
            "total": len(pending_clients),
            "clients": pending_clients,
            "start_time": time.time(),
            "content": content[:30],
            "retry_count": 0
        }
        logger.info(f"[广播管理器] #{broadcast_id} 等待 {len(pending_clients)} 个客户端确认")
        if len(pending_clients) > 0:
            pending_names = [c["name"] for c in pending_clients.values()]
            logger.debug(f"[广播管理器] #{broadcast_id} 待确认客户端：{pending_names}")
        self._emit_status(broadcast_id)

    def handle_ack(self, broadcast_id: str, client_id: str, client_name: str):
        """处理客户端 ACK"""
        if broadcast_id not in self._pending_acks:
            logger.debug(f"[广播管理器] #{broadcast_id} 不在待确认列表（可能已超时）")
            return

        pending = self._pending_acks[broadcast_id]
        if client_id in pending["clients"]:
            if not pending["clients"][client_id]["acked"]:
                pending["clients"][client_id]["acked"] = True
                logger.info(f"[广播管理器] {client_name} 已确认 #{broadcast_id}")
                acked_count = sum(1 for c in pending["clients"].values() if c["acked"])
                logger.debug(f"[广播管理器] #{broadcast_id} 当前确认：{acked_count}/{pending['total']}")
                self._emit_status(broadcast_id)
            else:
                logger.debug(f"[广播管理器] {client_name} 重复确认 #{broadcast_id}（已忽略）")
        else:
            logger.debug(f"[广播管理器] {client_name} 不在 #{broadcast_id} 的待确认列表")

    def get_broadcast_status(self, broadcast_id: str) -> dict:
        """获取广播确认状态"""
        if broadcast_id not in self._pending_acks:
            logger.debug(f"[广播管理器] #{broadcast_id} 状态不存在")
            return {}

        pending = self._pending_acks[broadcast_id]
        total = pending["total"]
        acked_count = sum(1 for c in pending["clients"].values() if c["acked"])
        pending_list = [c["name"] for cid, c in pending["clients"].items() if not c["acked"]]

        logger.debug(f"[广播管理器] #{broadcast_id} 状态：{acked_count}/{total}，待确认：{pending_list}")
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
        """检查超时确认"""
        now = time.time()
        for bcast_id, pending in list(self._pending_acks.items()):
            elapsed = now - pending["start_time"]

            # 10秒超时且未超过3次重试
            if elapsed > 10 and pending["retry_count"] < 3:
                unacked = [cid for cid, c in pending["clients"].items() if not c["acked"]]
                if unacked:
                    retry_num = pending["retry_count"] + 1
                    logger.info(f"[广播管理器] #{bcast_id} 重发（第 {retry_num} 次），未确认：{len(unacked)} 个")

                    for hist in self._broadcast_history:
                        if hist["id"] == bcast_id:
                            broadcast_content = {
                                "broadcast_id": bcast_id,
                                "content": hist.get("full_content", hist["content"]),
                                "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                                "retry": True
                            }
                            msg = Message.create(
                                MessageType.ADMIN_BROADCAST,
                                self._client_mgr.get_my_id(),
                                self._client_mgr.get_my_name(),
                                "all",
                                broadcast_content
                            )
                            self._get_network_mgr().send_message(msg)
                            pending["retry_count"] = retry_num
                            pending["start_time"] = now
                            self._total_retries += 1
                            logger.debug(f"[广播管理器] #{bcast_id} 重发完成，重试次数：{retry_num}")
                            break
                else:
                    logger.debug(f"[广播管理器] #{bcast_id} 已全部确认，无需重发")

            # 30秒超时放弃
            if elapsed > 30:
                unacked_names = [c["name"] for cid, c in pending["clients"].items() if not c["acked"]]
                logger.warning(f"[广播管理器] #{bcast_id} 超时放弃，未确认客户端：{unacked_names}")
                del self._pending_acks[bcast_id]
                self._emit_status(bcast_id, finished=True)

    def _emit_status(self, broadcast_id: str, finished: bool = False):
        """发射状态更新信号"""
        status = self.get_broadcast_status(broadcast_id)
        if status:
            status["broadcast_id"] = broadcast_id
            status["finished"] = finished
            logger.debug(f"[广播管理器] 发射状态更新：{broadcast_id}，完成={finished}")
            self.broadcast_status_updated.emit(status)
        else:
            logger.debug(f"[广播管理器] #{broadcast_id} 状态为空，跳过更新")


# 补充导入（解决上方 datetime 引用）
from datetime import datetime