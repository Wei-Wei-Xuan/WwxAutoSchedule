"""
core/power_scheduler.py - 电源调度器（带用户交互信号）
【7.5 修复】state 语义统一：UI 中 0=开机，1=关机，调度器检测 state==1
【7.5 新增】支持跨天时段（如 23:00~01:00）
【7.5 新增】详细日志输出，便于调试
【7.5 新增】reload_config() 方法，保存配置后立即生效
"""
import time
import threading
import os
import sys
from datetime import datetime
from typing import List, Dict, Any

from PyQt5.QtCore import QObject, pyqtSignal, QTimer

from core.config_manager import ConfigManager
from utils.logger import get_logger

logger = get_logger(__name__)


class PowerScheduler(QObject):
    """电源调度器单例，在独立线程中运行"""

    request_shutdown = pyqtSignal(int)

    _instance = None
    _lock = threading.Lock()

    def __new__(cls):
        with cls._lock:
            if cls._instance is None:
                cls._instance = super().__new__(cls)
                cls._instance._initialized = False
            return cls._instance

    def __init__(self):
        if self._initialized:
            return
        super().__init__()
        self._initialized = True
        self.config_mgr = ConfigManager()
        self.running = False
        self.thread = None
        self._stop_event = threading.Event()
        self._is_shutting_down = False

        self._today_cancelled = False
        self._last_check_date = None

        self.delay_timer = None
        self._postpone_pending = False

        # 用于控制日志频率
        self._last_debug_log = 0
        self._check_counter = 0

        logger.info("电源调度器初始化完成（7.5 修复版）")

    def set_delay_timer(self, timer: QTimer):
        self.delay_timer = timer
        if timer:
            timer.timeout.connect(self._on_postpone_timeout)

    def _on_postpone_timeout(self):
        self.delay_timer.stop()
        self._today_cancelled = False
        self._postpone_pending = False
        logger.info("推迟时间已到，重新检查关机状态")
        self._check_and_act()

    def start(self):
        if self.running:
            return
        self.running = True
        self._stop_event.clear()
        self.thread = threading.Thread(target=self._loop, daemon=True)
        self.thread.start()
        logger.info("电源调度线程已启动")

    def stop(self):
        self.running = False
        self._stop_event.set()
        if self.thread and self.thread.is_alive():
            self.thread.join(timeout=1.0)
        if self.delay_timer:
            self.delay_timer.stop()
        logger.info("电源调度线程已停止")

    def reload_config(self):
        """重新加载配置（UI 保存后调用，使配置立即生效）"""
        logger.info("电源调度：配置已更新，下次检查将使用新配置")
        # 重置取消状态，让新配置立即生效
        self._today_cancelled = False
        self._postpone_pending = False
        # 强制刷新日期状态
        self._last_check_date = None
        logger.debug("电源调度：已重置今日取消状态和日期缓存")

    def _loop(self):
        """后台主循环，每秒检查一次，但每 30 秒执行一次有效检查"""
        self._check_counter = 0
        while not self._stop_event.is_set():
            try:
                self._check_counter += 1
                today = datetime.now().date()

                # 新的一天重置状态
                if self._last_check_date != today:
                    self._last_check_date = today
                    self._today_cancelled = False
                    self._postpone_pending = False
                    logger.info(f"电源调度：新的一天 ({today})，重置取消状态")

                # 每 30 秒执行一次检查（每秒循环，但只在第 30 秒执行）
                # 这样既保持响应性，又减少 CPU 开销
                if not self._postpone_pending and self._check_counter % 30 == 0:
                    self._check_and_act()

                # 推迟等待期间，每 30 秒输出一次状态
                if self._postpone_pending and self._check_counter % 30 == 0:
                    logger.debug("电源调度：推迟等待中...")

                # 每 600 次检查（约 5 小时）输出一次存活状态
                if self._check_counter % 600 == 0:
                    logger.debug("电源调度：后台线程运行正常")

                # 等待 1 秒，但可被中断
                for _ in range(5):
                    if self._stop_event.is_set():
                        break
                    time.sleep(0.2)

            except Exception as e:
                logger.error(f"电源调度检查异常: {e}", exc_info=True)
                time.sleep(1)

    def _format_minutes(self, mins: int) -> str:
        """将分钟数格式化为 HH:MM"""
        h = mins // 60
        m = mins % 60
        return f"{h:02d}:{m:02d}"

    def _check_and_act(self):
        """检查当前时间是否在关机时段内（支持跨天）"""
        if self._is_shutting_down:
            return
        if self._today_cancelled:
            return
        if self._postpone_pending:
            return

        config = self.config_mgr.get("power_schedule", {})
        if not config.get("enabled", False):
            return

        now = datetime.now()
        current_minutes = now.hour * 60 + now.minute

        segments: List[Dict] = config.get("segments", [])
        if not segments:
            return

        # 仅当有时段配置时输出调试日志（每 5 分钟一次）
        now_ts = int(time.time())
        if now_ts - self._last_debug_log > 300:  # 5 分钟
            self._last_debug_log = now_ts
            logger.debug(f"电源调度：检查时间 {now.strftime('%H:%M')}，共 {len(segments)} 个时段")

        for seg in segments:
            start = seg.get("start", 0)
            end = seg.get("end", 0)
            state = seg.get("state", 0)

            # 【核心修复】只检测关机时段 (state == 1)
            # UI 中 0=开机，1=关机
            if state != 1:
                continue

            # 判断当前时间是否在时段内（支持跨天）
            if start <= end:
                # 普通时段：start <= current < end
                in_range = start <= current_minutes < end
            else:
                # 跨天时段：如 23:00 ~ 01:00
                # 当前时间 >= start 或 当前时间 < end
                in_range = current_minutes >= start or current_minutes < end

            if in_range:
                logger.info(
                    f"✅ 检测到关机时段 {self._format_minutes(start)}-{self._format_minutes(end)}，"
                    f"当前 {now.strftime('%H:%M')}，发射请求信号"
                )
                self.request_shutdown.emit(current_minutes)
                return

    def execute_shutdown(self):
        """执行系统关机"""
        self._is_shutting_down = True
        try:
            logger.info(f"执行关机于 {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
            if sys.platform == "win32":
                os.system("shutdown /s /t 10")
            else:
                os.system("shutdown -h now")
        except Exception as e:
            logger.error(f"关机执行失败: {e}", exc_info=True)
        finally:
            self._is_shutting_down = False

    def cancel_today(self):
        """取消今日所有关机"""
        self._today_cancelled = True
        self._postpone_pending = False
        if self.delay_timer:
            self.delay_timer.stop()
        logger.info("今日自动关机已取消")

    def postpone(self, minutes: int):
        """推迟关机 minutes 分钟"""
        self._postpone_pending = True
        self._today_cancelled = True
        if self.delay_timer:
            self.delay_timer.start(minutes * 60 * 1000)
            logger.info(f"关机推迟 {minutes} 分钟")

    def reset_daily_cancel(self):
        """重置今日取消状态（供外部调用）"""
        self._today_cancelled = False
        self._postpone_pending = False
        logger.debug("电源调度：重置每日取消状态")