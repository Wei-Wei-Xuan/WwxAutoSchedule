"""
core/homework_store.py - 晚自习作业与常用语存储（纯业务，不依赖 UI）

存储位置：%APPDATA%\\WwxAutoSchedule\\homework.json
结构：
{
  "version": 1,
  "phrases": ["小本_页", "练习册 P_"],
  "days": {
     "2026-12-04": {
        "化学": ["小本 16 页", "整理错题"],
        "数学": ["卷子一张"]
     }
  }
}
"""
import os
import re
from datetime import date, datetime, timedelta
from typing import Dict, List, Optional

from utils.file_utils import get_data_path, safe_read_json, safe_write_json
from utils.logger import get_logger

logger = get_logger(__name__)

MAX_DAYS = 120
PLACEHOLDER = "_"


class HomeworkStore:
    """作业本/常用语读写。无状态，可随用随建。"""

    def __init__(self, path: Optional[str] = None):
        self.path = path or get_data_path("homework.json")
        self._data = self._load()

    # ---------- 基础 ----------
    def _load(self) -> Dict:
        data = safe_read_json(self.path, default={})
        if not isinstance(data, dict):
            data = {}
        data.setdefault("version", 1)
        if not isinstance(data.get("phrases"), list):
            data["phrases"] = []
        if not isinstance(data.get("days"), dict):
            data["days"] = {}
        return data

    def reload(self):
        self._data = self._load()

    def save(self) -> bool:
        self._prune_days()
        return safe_write_json(self.path, self._data)

    def _prune_days(self):
        """只保留最近 MAX_DAYS 天，避免文件无限长。"""
        days = self._data.get("days") or {}
        if len(days) <= MAX_DAYS:
            return
        keep = sorted(days.keys(), reverse=True)[:MAX_DAYS]
        self._data["days"] = {k: days[k] for k in keep}

    @staticmethod
    def date_key(d: Optional[date] = None) -> str:
        return (d or date.today()).strftime("%Y-%m-%d")

    # ---------- 作业 ----------
    def get_day(self, d: Optional[date] = None) -> Dict[str, List[str]]:
        result = self._data.get("days", {}).get(self.date_key(d), {})
        if not isinstance(result, dict):
            return {}
        cleaned = {}
        for subject, items in result.items():
            if isinstance(items, list):
                cleaned[str(subject)] = [str(x) for x in items if str(x).strip()]
            elif items:
                cleaned[str(subject)] = [str(items)]
        return cleaned

    def set_day(self, d: Optional[date], items: Dict[str, List[str]]) -> bool:
        key = self.date_key(d)
        cleaned = {}
        for subject, values in (items or {}).items():
            if not str(subject).strip():
                continue
            if isinstance(values, str):
                values = [values]
            texts = [str(v).strip() for v in values if str(v).strip()]
            if texts:
                cleaned[str(subject)] = texts
        if cleaned:
            self._data.setdefault("days", {})[key] = cleaned
        else:
            self._data.get("days", {}).pop(key, None)
        return self.save()

    def add_item(self, subject: str, text: str, d: Optional[date] = None) -> bool:
        text = (text or "").strip()
        if not subject or not text:
            return False
        day = self.get_day(d)
        day.setdefault(subject, []).append(text)
        return self.set_day(d, day)

    def remove_item(self, subject: str, index: int, d: Optional[date] = None) -> bool:
        day = self.get_day(d)
        if subject in day and 0 <= index < len(day[subject]):
            day[subject].pop(index)
            return self.set_day(d, day)
        return False

    def replace_subject(self, subject: str, texts: List[str], d: Optional[date] = None) -> bool:
        day = self.get_day(d)
        texts = [str(t).strip() for t in (texts or []) if str(t).strip()]
        if texts:
            day[subject] = texts
        else:
            day.pop(subject, None)
        return self.set_day(d, day)

    def has_homework(self, d: Optional[date] = None) -> bool:
        return bool(self.get_day(d))

    def build_marquee_text(self, subjects: Optional[List[str]] = None,
                           d: Optional[date] = None) -> str:
        """
        8.0：把当天作业拼成一行字幕（晚自习横条用）。
        :param subjects: 当天的课程顺序，作业按这个顺序排；没登记作业的科目自动跳过
        :return: 空字符串表示当天还没配置作业
        """
        day = self.get_day(d)
        if not day:
            return ""
        order = [s for s in (subjects or []) if s in day]
        order += [s for s in day if s not in order]
        parts = []
        for subject in order:
            texts = [t for t in day.get(subject, []) if t]
            if texts:
                parts.append(f"{subject}：{'、'.join(texts)}")
        return "　｜　".join(parts)

    # ---------- 常用语 ----------
    def get_phrases(self) -> List[str]:
        return [str(p) for p in self._data.get("phrases", []) if str(p).strip()]

    def add_phrase(self, text: str, smart_number: bool = True) -> bool:
        text = (text or "").strip()
        if not text:
            return False
        if smart_number:
            # "小本 16 页" -> "小本 _ 页"；保留原来的空格风格
            text = re.sub(r"\d+", PLACEHOLDER, text)
        phrases = self.get_phrases()
        if text in phrases:
            return True
        phrases.append(text)
        self._data["phrases"] = phrases[:80]
        return self.save()

    def remove_phrase(self, text: str) -> bool:
        phrases = [p for p in self.get_phrases() if p != text]
        self._data["phrases"] = phrases
        return self.save()

    # ---------- 常用语里的占位符 ----------
    @staticmethod
    def has_placeholder(text: str) -> bool:
        return PLACEHOLDER in (text or "")

    @staticmethod
    def fill_placeholder(text: str, value: str) -> str:
        return (text or "").replace(PLACEHOLDER, value or "", 1)


# ---------- 与课表联动的小工具 ----------
def tomorrow_date(today: Optional[date] = None) -> date:
    return (today or date.today()) + timedelta(days=1)
