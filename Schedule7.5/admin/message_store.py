"""
admin/message_store.py - SQLite 消息存储

职责：
- 保存/查询聊天消息
- 未读计数、标记已读
- 消息同步（去重、增量同步）
"""

import os
import sqlite3
from typing import List, Dict, Any, Optional

from utils.file_utils import FileUtils
from utils.logger import get_logger
from network.protocol import Message

logger = get_logger(__name__)


class MessageStore:
    """消息存储（单例）"""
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

        data_dir = FileUtils().get_data_path()
        os.makedirs(data_dir, exist_ok=True)
        self._db_path = os.path.join(data_dir, "messages.db")
        self._init_db()
        logger.info(f"消息存储初始化完成：{self._db_path}")

    def _init_db(self):
        """初始化数据库表"""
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
            logger.debug("[消息存储] 数据库表初始化完成")
        except Exception as e:
            logger.error(f"初始化消息数据库失败：{e}")
        finally:
            if conn:
                conn.close()

    def _get_connection(self):
        return sqlite3.connect(self._db_path, timeout=10)

    def save_message(self, msg: Message) -> bool:
        """保存消息（去重）"""
        conn = None
        msg_id_short = msg.message_id[:8]
        try:
            conn = self._get_connection()
            cursor = conn.cursor()
            cursor.execute("SELECT 1 FROM messages WHERE message_id = ?", (msg.message_id,))
            if cursor.fetchone():
                logger.debug(f"[消息存储] 消息已存在，跳过：{msg_id_short}")
                return True

            cursor.execute("""
                INSERT INTO messages (message_id, sender_id, sender_name, target_id, content, timestamp, is_read, is_synced)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                msg.message_id,
                msg.sender_id,
                msg.sender_name,
                msg.target_id,
                msg.content if isinstance(msg.content, str) else str(msg.content),
                msg.timestamp,
                0,
                0
            ))
            conn.commit()
            logger.debug(f"[消息存储] 保存成功：{msg_id_short}，{msg.sender_id} -> {msg.target_id}")
            return True
        except Exception as e:
            logger.error(f"保存消息失败：{e}，消息ID：{msg_id_short}")
            return False
        finally:
            if conn:
                conn.close()

    def get_messages(
        self,
        my_id: str,
        target_id: Optional[str] = None,
        limit: int = 100,
        offset: int = 0
    ) -> List[Dict[str, Any]]:
        """查询消息历史"""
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
                logger.debug(f"[消息存储] 查询与 {target_id} 的对话，限制 {limit} 条")
            else:
                cursor.execute("""
                    SELECT message_id, sender_id, sender_name, target_id, content, timestamp, is_read
                    FROM messages WHERE sender_id = ? OR target_id = ? OR target_id = 'all'
                    ORDER BY timestamp ASC LIMIT ? OFFSET ?
                """, (my_id, my_id, limit, offset))
                logger.debug(f"[消息存储] 查询所有对话，限制 {limit} 条")

            rows = cursor.fetchall()
            result = [{
                "message_id": r[0],
                "sender_id": r[1],
                "sender_name": r[2],
                "target_id": r[3],
                "content": r[4],
                "timestamp": r[5],
                "is_read": bool(r[6])
            } for r in rows]
            logger.debug(f"[消息存储] 查询返回 {len(result)} 条记录")
            return result
        except Exception as e:
            logger.error(f"查询消息失败：{e}")
            return []
        finally:
            if conn:
                conn.close()

    def get_unread_count(self, my_id: str, target_id: Optional[str] = None) -> int:
        """获取未读消息数量"""
        conn = None
        try:
            conn = self._get_connection()
            cursor = conn.cursor()
            if target_id:
                cursor.execute(
                    "SELECT COUNT(*) FROM messages WHERE sender_id = ? AND target_id = ? AND is_read = 0",
                    (target_id, my_id)
                )
                logger.debug(f"[消息存储] 查询与 {target_id} 的未读数")
            else:
                cursor.execute(
                    "SELECT COUNT(*) FROM messages WHERE target_id = ? AND is_read = 0",
                    (my_id,)
                )
                logger.debug(f"[消息存储] 查询所有未读数")

            count = cursor.fetchone()[0]
            logger.debug(f"[消息存储] 未读消息数：{count}")
            return count
        except Exception as e:
            logger.error(f"获取未读计数失败：{e}")
            return 0
        finally:
            if conn:
                conn.close()

    def mark_as_read(self, my_id: str, target_id: str) -> bool:
        """标记某对话为已读"""
        conn = None
        try:
            conn = self._get_connection()
            cursor = conn.cursor()
            cursor.execute(
                "UPDATE messages SET is_read = 1 WHERE sender_id = ? AND target_id = ? AND is_read = 0",
                (target_id, my_id)
            )
            affected = cursor.rowcount
            conn.commit()
            logger.debug(f"[消息存储] 标记已读：{target_id} -> {my_id}，影响 {affected} 条")
            return True
        except Exception as e:
            logger.error(f"标记已读失败：{e}")
            return False
        finally:
            if conn:
                conn.close()

    def mark_as_synced(self, message_ids: List[str]) -> int:
        """标记消息为已同步"""
        if not message_ids:
            return 0
        conn = None
        try:
            conn = self._get_connection()
            cursor = conn.cursor()
            placeholders = ",".join(["?"] * len(message_ids))
            cursor.execute(
                f"UPDATE messages SET is_synced = 1 WHERE message_id IN ({placeholders})",
                message_ids
            )
            affected = cursor.rowcount
            conn.commit()
            logger.debug(f"[消息存储] 标记已同步：{affected} 条")
            return affected
        except Exception as e:
            logger.error(f"标记已同步失败：{e}")
            return 0
        finally:
            if conn:
                conn.close()

    def get_unsynced_messages(self, my_id: str, limit: int = 1000) -> List[Dict[str, Any]]:
        """获取未同步的消息"""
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
            result = [{
                "message_id": r[0],
                "sender_id": r[1],
                "sender_name": r[2],
                "target_id": r[3],
                "content": r[4],
                "timestamp": r[5],
                "is_read": bool(r[6])
            } for r in rows]
            logger.debug(f"[消息存储] 获取未同步消息：{len(result)} 条")
            return result
        except Exception as e:
            logger.error(f"获取未同步消息失败：{e}")
            return []
        finally:
            if conn:
                conn.close()

    def sync_messages(
        self,
        my_id: str,
        remote_id: str,
        remote_message_ids: List[str]
    ) -> List[Dict[str, Any]]:
        """同步消息：返回本地有但对方没有的消息"""
        conn = None
        try:
            conn = self._get_connection()
            cursor = conn.cursor()
            cursor.execute("""
                SELECT message_id, sender_id, sender_name, target_id, content, timestamp, is_read
                FROM messages
                WHERE (sender_id = ? AND target_id = ?) OR (sender_id = ? AND target_id = ?)
            """, (my_id, remote_id, remote_id, my_id))
            rows = cursor.fetchall()
            logger.debug(f"[消息存储] 同步 {remote_id}：本地有 {len(rows)} 条记录")

            missing = []
            remote_set = set(remote_message_ids)
            for r in rows:
                if r[0] not in remote_set:
                    missing.append({
                        "message_id": r[0],
                        "sender_id": r[1],
                        "sender_name": r[2],
                        "target_id": r[3],
                        "content": r[4],
                        "timestamp": r[5],
                        "is_read": bool(r[6])
                    })

            logger.debug(f"[消息存储] 同步 {remote_id}：需要发送 {len(missing)} 条缺失消息")
            return missing
        except Exception as e:
            logger.error(f"同步消息失败：{e}")
            return []
        finally:
            if conn:
                conn.close()