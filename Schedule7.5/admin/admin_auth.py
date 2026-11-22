"""
admin/admin_auth.py - 管理员U盘密钥认证
【7.4 改进】增加 stop() 方法，异常堆栈记录
"""

import os
import re
import socket
import threading
from typing import List

from PyQt5.QtCore import QObject, pyqtSignal, QTimer

from core.config_manager import ConfigManager
from utils.logger import get_logger

logger = get_logger(__name__)


class AdminAuth(QObject):
    _instance = None

    admin_status_changed = pyqtSignal(bool)
    admin_activated = pyqtSignal()
    admin_deactivated = pyqtSignal()

    ADMIN_KEY = "2025010797@wwx"
    KEY_FILE_NAME = "课表.txt"

    def __new__(cls):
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
        self._is_admin_mode = False
        self._valid_key_drives = []
        self._is_admin_computer = self.config_mgr.get("network.is_admin_computer", False)
        self._scan_count = 0

        self._scan_timer = QTimer()
        self._scan_timer.timeout.connect(self._scan_drives)
        self._scan_timer.start(2000)

        logger.info("管理员认证模块初始化完成，开始U盘扫描")

    @property
    def is_admin_mode(self) -> bool:
        return self._is_admin_mode

    @property
    def is_admin_computer(self) -> bool:
        return self._is_admin_computer

    def stop(self):
        """停止U盘扫描（程序退出时调用）"""
        if self._scan_timer:
            self._scan_timer.stop()
            logger.info("U盘扫描已停止")

    def _scan_drives(self):
        self._scan_count += 1
        try:
            drives = self._get_removable_drives()
            logger.debug(f"[U盘扫描] 第 {self._scan_count} 次扫描，检测到 {len(drives)} 个可移动驱动器")

            found = []
            for drive in drives:
                key_path = os.path.join(drive, self.KEY_FILE_NAME)
                key_exists = os.path.exists(key_path)
                if key_exists:
                    is_valid = self._verify_key_file(key_path)
                    logger.debug(f"[U盘扫描] {drive}：密钥文件{'存在' if key_exists else '不存在'}，{'有效' if is_valid else '无效'}")
                    if is_valid:
                        found.append(drive)
                else:
                    logger.debug(f"[U盘扫描] {drive}：无密钥文件")

            old_valid = self._valid_key_drives
            old_mode = self._is_admin_mode

            if self._valid_key_drives and not found:
                logger.info(f"[U盘扫描] 密钥U盘已拔出：{self._valid_key_drives}")
                self._exit_admin_mode()
            elif not self._valid_key_drives and found:
                logger.info(f"[U盘扫描] 检测到密钥U盘：{found[0]}")
                self._enter_admin_mode(found[0])
            elif set(self._valid_key_drives) != set(found):
                if found:
                    logger.info(f"[U盘扫描] U盘变更：{self._valid_key_drives} -> {found}")
                    self._enter_admin_mode(found[0])
                else:
                    self._exit_admin_mode()

            self._valid_key_drives = found

            if old_mode != self._is_admin_mode:
                logger.info(f"[U盘扫描] 管理员模式变化：{old_mode} -> {self._is_admin_mode}")

        except Exception as e:
            logger.error(f"扫描U盘失败：{e}", exc_info=True)

    def _get_removable_drives(self) -> List[str]:
        drives = []
        for letter in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
            path = f"{letter}:\\"
            if os.path.exists(path) and os.path.isdir(path):
                try:
                    import ctypes
                    drive_type = ctypes.windll.kernel32.GetDriveTypeW(path)
                    if drive_type == 2:
                        drives.append(path)
                        logger.debug(f"[U盘扫描] 发现可移动驱动器：{path}，类型：{drive_type}")
                except Exception as e:
                    if path.lower() != "c:\\":
                        drives.append(path)
                        logger.debug(f"[U盘扫描] 发现疑似可移动驱动器：{path}（API调用失败）")
        return drives

    def _verify_key_file(self, file_path: str) -> bool:
        try:
            with open(file_path, 'r', encoding='utf-8-sig') as f:
                content = f.read().strip()
            content_clean = re.sub(r'[\s\r\n]+', '', content)
            is_valid = content_clean == self.ADMIN_KEY
            if is_valid:
                logger.debug(f"[U盘扫描] 密钥验证成功：{file_path}")
            else:
                logger.debug(f"[U盘扫描] 密钥验证失败：{file_path}，内容长度 {len(content_clean)}，期望长度 {len(self.ADMIN_KEY)}")
            return is_valid
        except UnicodeDecodeError:
            logger.warning(f"[U盘扫描] 密钥文件编码异常：{file_path}")
            return False
        except Exception as e:
            logger.warning(f"[U盘扫描] 读取密钥文件失败：{file_path}，错误：{e}")
            return False

    def _enter_admin_mode(self, drive: str):
        if not self._is_admin_mode:
            self._is_admin_mode = True
            self.config_mgr.update({"network.is_admin_computer": True})
            if not self.config_mgr.get("network.first_admin_ip"):
                try:
                    ip = socket.gethostbyname(socket.gethostname())
                    self.config_mgr.update({"network.first_admin_ip": ip})
                    logger.debug(f"[U盘扫描] 记录本机IP：{ip}")
                except Exception as e:
                    logger.warning(f"[U盘扫描] 获取本机IP失败：{e}")
            self.admin_status_changed.emit(True)
            self.admin_activated.emit()
            logger.info(f"管理员模式已激活（U盘：{drive}）")
        else:
            logger.debug(f"[U盘扫描] 已是管理员模式，忽略重复激活")

    def _exit_admin_mode(self):
        if self._is_admin_mode:
            self._is_admin_mode = False
            self.admin_status_changed.emit(False)
            self.admin_deactivated.emit()
            logger.info("管理员模式已退出")
        else:
            logger.debug("[U盘扫描] 已非管理员模式，忽略重复退出")