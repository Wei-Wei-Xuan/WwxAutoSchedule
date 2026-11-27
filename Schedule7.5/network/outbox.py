"""
network/outbox.py - 持久化发件箱（T4 新增）

旧版消息发送失败只是塞进 `MessageServer._pending_messages` 这个内存字典：
程序一重启就没了，而且 `flush_pending_messages` 只在"对方主动连上来"时才触发，
对方永远不连就永远发不出去。设置窗口 45 秒自动关闭、学生关机，
都足以让这条消息人间蒸发。

发件箱把"待投递"落到磁盘，语义变成 store-and-forward：
- 消息成功（HTTP 200）才出队；
- 失败按指数退避重试（5s → 300s，最多 20 次）；
- 重启后继续投递；
- 上限 500 条 / TTL 7 天，防止无限膨胀；
- 原子写（.tmp + os.replace），断电不会留下半个 JSON。

注意：这里只做"排队与重试"，怎么发由 MessageServer 决定（HTTP POST）。
"""

import json
import os
import threading
import time
from typing import Dict, List, Optional

from utils.logger import get_logger

logger = get_logger(__name__)

MAX_ITEMS = 500
TTL_SECONDS = 7 * 24 * 3600
MAX_ATTEMPTS = 20


class OutboxEntry:
    """一条待投递消息（target 是收件人 ID，msg 里保留原始 Message）"""

    __slots__ = ("key", "msg", "target", "attempts", "next_try", "created")

    def __init__(self, key: str, msg: dict, target: str, attempts: int = 0,
                 next_try: float = 0.0, created: float = 0.0):
        self.key = key
        self.msg = msg
        self.target = target
        self.attempts = attempts
        self.next_try = next_try or 0.0
        self.created = created or time.time()

    def to_dict(self) -> dict:
        return {
            "key": self.key,
            "msg": self.msg,
            "target": self.target,
            "attempts": self.attempts,
            "next_try": self.next_try,
            "created": self.created,
        }

    @classmethod
    def from_dict(cls, data: dict) -> Optional["OutboxEntry"]:
        try:
            key = str(data["key"])
            msg = data["msg"]
            target = str(data["target"])
            if not isinstance(msg, dict) or not target:
                return None
            return cls(
                key=key,
                msg=msg,
                target=target,
                attempts=int(data.get("attempts", 0)),
                next_try=float(data.get("next_try", 0.0)),
                created=float(data.get("created", time.time())),
            )
        except Exception:
            return None


class Outbox:
    """线程安全的持久化队列"""

    def __init__(self, path: str):
        self._path = path
        self._lock = threading.RLock()
        self._items: Dict[str, OutboxEntry] = {}
        os.makedirs(os.path.dirname(path), exist_ok=True)
        self._load()

    # ---------- 持久化 ----------
    def _load(self):
        if not os.path.exists(self._path):
            return
        try:
            with open(self._path, "r", encoding="utf-8") as f:
                data = json.load(f)
            raw_items = data.get("items", []) if isinstance(data, dict) else []
        except Exception as e:
            logger.warning(f"[发件箱] 读取失败，重新开始：{e}")
            try:
                os.replace(self._path, self._path + ".corrupt")
            except Exception:
                pass
            return

        now = time.time()
        dropped = 0
        for raw in raw_items:
            entry = OutboxEntry.from_dict(raw)
            if entry is None:
                continue
            if now - entry.created > TTL_SECONDS or entry.attempts >= MAX_ATTEMPTS:
                dropped += 1
                continue
            self._items[entry.key] = entry
        if dropped:
            logger.info(f"[发件箱] 启动清理：丢弃 {dropped} 条过期/超次消息")
        if self._items:
            logger.info(f"[发件箱] 恢复 {len(self._items)} 条待投递消息")

    def _save(self) -> None:
        """调用方须持锁"""
        data = {"version": 2, "items": [e.to_dict() for e in self._items.values()]}
        tmp = self._path + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, self._path)
        except Exception as e:
            logger.error(f"[发件箱] 落盘失败：{e}")
            try:
                if os.path.exists(tmp):
                    os.remove(tmp)
            except Exception:
                pass

    # ---------- 队列操作 ----------
    @staticmethod
    def make_key(message_id: str, target: str) -> str:
        return f"{message_id}@{target}"

    def enqueue(self, msg: dict, target: str, delay: float = 0.0) -> bool:
        """入队一条消息；同一 (message_id, target) 只保留一条"""
        message_id = str(msg.get("message_id") or "")
        if not message_id or not target:
            return False
        key = self.make_key(message_id, target)

        with self._lock:
            if key in self._items:
                return True
            if len(self._items) >= MAX_ITEMS:
                # 丢最老的，保证不无限增长
                oldest = min(self._items.values(), key=lambda e: e.created)
                self._items.pop(oldest.key, None)
                logger.warning(f"[发件箱] 已满 {MAX_ITEMS}，丢弃最早消息：{oldest.key}")
            self._items[key] = OutboxEntry(
                key=key, msg=msg, target=target, next_try=time.time() + max(0.0, delay)
            )
            self._save()
            size = len(self._items)
        logger.debug(f"[发件箱] 入队 {key}，当前 {size} 条")
        return True

    def due(self, now: Optional[float] = None, limit: int = 20) -> List[OutboxEntry]:
        """取出到期的条目（按 next_try 排序）"""
        now = now or time.time()
        with self._lock:
            expired = [e for e in self._items.values()
                       if now - e.created > TTL_SECONDS or e.attempts >= MAX_ATTEMPTS]
            for entry in expired:
                self._items.pop(entry.key, None)
            if expired:
                self._save()
                logger.info(f"[发件箱] 清理 {len(expired)} 条过期/超次消息")

            ready = [e for e in self._items.values() if e.next_try <= now]
            ready.sort(key=lambda e: e.next_try)
            return ready[:limit]

    def mark_sent(self, entry: OutboxEntry) -> None:
        with self._lock:
            self._items.pop(entry.key, None)
            self._save()
        logger.debug(f"[发件箱] 投递成功，出队 {entry.key}")

    def mark_failed(self, entry: OutboxEntry) -> int:
        """投递失败：次数 +1、指数退避，返回累计次数"""
        with self._lock:
            entry.attempts += 1
            delay = min(300.0, 5.0 * (2 ** min(entry.attempts - 1, 6)))
            entry.next_try = time.time() + delay
            if entry.attempts >= MAX_ATTEMPTS:
                self._items.pop(entry.key, None)
                logger.error(f"[发件箱] {entry.key} 连续失败 {entry.attempts} 次，放弃投递")
            else:
                self._items[entry.key] = entry
            self._save()
            attempts = entry.attempts
        logger.info(f"[发件箱] {entry.key} 投递失败（第 {attempts} 次），{delay:.0f}s 后重试")
        return attempts

    def size(self) -> int:
        with self._lock:
            return len(self._items)

    def clear(self) -> None:
        with self._lock:
            self._items.clear()
            self._save()

    def snapshot(self) -> List[dict]:
        """排障用：当前队列内容"""
        with self._lock:
            return [e.to_dict() for e in self._items.values()]
