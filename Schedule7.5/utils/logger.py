# utils/logger.py
"""
统一日志管理模块
日志文件保存在 %APPDATA%\WwxAutoSchedule\logs\app.log
按天滚动，保留最近7天
【7.4 改进】增加 FlushingFileHandler，每条日志立即落盘
"""

import os
import sys
import logging
from logging.handlers import TimedRotatingFileHandler
from datetime import datetime

def get_appdata_log_dir():
    if sys.platform == "win32":
        appdata = os.getenv("APPDATA")
        if not appdata:
            appdata = os.path.expanduser("~")
        log_dir = os.path.join(appdata, "WwxAutoSchedule", "logs")
    else:
        log_dir = os.path.join(os.path.expanduser("~"), ".config", "WwxAutoSchedule", "logs")
    return log_dir

# ----- 自定义 Handler：强制刷新 -----
class FlushingFileHandler(TimedRotatingFileHandler):
    def emit(self, record):
        super().emit(record)
        self.flush()   # 立即写入磁盘

_logger = None

def init_logging(level=logging.DEBUG):
    global _logger
    if _logger is not None:
        return

    log_dir = get_appdata_log_dir()
    os.makedirs(log_dir, exist_ok=True)
    log_file = os.path.join(log_dir, "app.log")

    logger = logging.getLogger()
    logger.setLevel(level)

    if logger.handlers:
        return

    formatter = logging.Formatter(
        fmt="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S"
    )

    # 使用自定义 Handler
    file_handler = FlushingFileHandler(
        log_file,
        when="midnight",
        interval=1,
        backupCount=7,
        encoding="utf-8"
    )
    file_handler.setFormatter(formatter)
    file_handler.setLevel(logging.DEBUG)

    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setFormatter(formatter)
    console_handler.setLevel(logging.INFO)

    logger.addHandler(file_handler)
    logger.addHandler(console_handler)

    _logger = logger
    logger.info("=" * 60)
    logger.info(f"日志系统初始化完成，日志文件：{log_file}")
    logger.info(f"程序启动于 {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")

def get_logger(name: str = None):
    if _logger is None:
        init_logging()
    return logging.getLogger(name) if name else _logger

# 便捷函数
def debug(msg, *args, **kwargs):
    get_logger().debug(msg, *args, **kwargs)

def info(msg, *args, **kwargs):
    get_logger().info(msg, *args, **kwargs)

def warning(msg, *args, **kwargs):
    get_logger().warning(msg, *args, **kwargs)

def error(msg, *args, **kwargs):
    get_logger().error(msg, *args, **kwargs)

def critical(msg, *args, **kwargs):
    get_logger().critical(msg, *args, **kwargs)