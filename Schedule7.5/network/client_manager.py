"""
network/client_manager.py - 客户端管理

包含：
- ClientInfo: 客户端信息数据类
- ClientManager: 单例，管理在线客户端列表，支持固定管理员
"""

import os
from datetime import datetime
from typing import Optional, List, Dict
from dataclasses import dataclass

from PyQt5.QtCore import QObject, pyqtSignal

from .protocol import Protocol
from utils.logger import get_logger

logger = get_logger(__name__)


@dataclass
class ClientInfo:
    """客户端信息"""
    id: str
    name: str
    ip: str
    port: int
    is_admin: bool = False
    is_online: bool = True
    last_seen: str = ""
    computer_name: str = ""

    def __post_init__(self):
        if not self.last_seen:
            self.last_seen = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        if not self.computer_name:
            _, self.computer_name = Protocol.parse_id(self.id)

    def is_timeout(self, timeout_seconds: int = 90) -> bool:
        """检查是否超时离线"""
        if not self.last_seen:
            return True
        try:
            last = datetime.strptime(self.last_seen, "%Y-%m-%d %H:%M:%S")
            elapsed = (datetime.now() - last).total_seconds()
            if elapsed > timeout_seconds:
                logger.debug(f"[超时] {self.id} 最后在线 {elapsed:.0f}s 前，超时阈值 {timeout_seconds}s")
                return True
            return False
        except Exception as e:
            logger.debug(f"[超时] {self.id} 检查超时异常：{e}")
            return True

    def update_seen(self):
        """更新最后在线时间"""
        self.last_seen = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self.is_online = True


class ClientManager(QObject):
    """
    客户端管理器（单例）
    维护在线客户端列表，提供固定管理员（primary_admin）管理
    """
    _instance = None

    clients_changed = pyqtSignal()
    client_online = pyqtSignal(str)
    client_offline = pyqtSignal(str)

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
        self._clients: Dict[str, ClientInfo] = {}
        # 固定管理员（手动设置）
        self._primary_admin_id: Optional[str] = None
        self._primary_admin_ip: Optional[str] = None
        # 加载本机信息
        self._load_my_info()
        # 【修复】从配置文件加载固定管理员
        self._load_primary_admin_from_config()

        logger.info(f"ClientManager 初始化完成，本机ID：{self._my_id}")

    def _load_my_info(self):
        """加载本机班级名和ID（延迟注入，由 main.py 调用 set_class_name 更新）"""
        # 注意：此处暂用 "测试班级" 占位，启动后由 main.py 调用 set_class_name 更新
        self._my_name = "测试班级"
        self._my_id = Protocol.get_local_id(self._my_name)
        logger.debug(f"[加载] 本机初始ID：{self._my_id}")

    def _load_primary_admin_from_config(self):
        """从配置文件加载固定管理员"""
        try:
            from core.config_manager import ConfigManager
            config_mgr = ConfigManager()
            manual = config_mgr.get_manual_admin()
            if manual.get("is_set"):
                admin_id = manual.get("admin_id")
                admin_ip = manual.get("admin_ip")
                if admin_id and admin_ip:
                    self.set_primary_admin(admin_id, admin_ip)
                    logger.info(f"[配置加载] 固定管理员：{admin_id}，IP：{admin_ip}")
                else:
                    logger.debug(f"[配置加载] manual_admin 数据不完整：{manual}")
            else:
                logger.debug("[配置加载] 无固定管理员配置")
        except Exception as e:
            # 配置可能不存在，静默处理
            logger.debug(f"[配置加载] 加载固定管理员配置异常：{e}")

    def set_class_name(self, class_name: str):
        """设置班级名（由主程序注入）"""
        if class_name and class_name.strip():
            old_name = self._my_name
            old_id = self._my_id
            self._my_name = class_name.strip()
            self._my_id = Protocol.get_local_id(self._my_name)
            logger.info(f"[注入] 班级名：{old_name} -> {self._my_name}，ID：{old_id} -> {self._my_id}")
        else:
            logger.warning(f"[注入] 班级名为空，跳过设置")

    def get_my_id(self) -> str:
        return self._my_id

    def get_my_name(self) -> str:
        return self._my_name

    # ---------- 客户端管理 ----------
    def update_client(self, client_id: str, ip: str, port: int, is_admin: bool = False) -> bool:
        """更新或新增客户端，返回 True 表示新加入"""
        if client_id == self._my_id:
            logger.debug(f"[跳过] 忽略自身：{client_id}")
            return False

        if client_id in self._clients:
            client = self._clients[client_id]
            changed = False
            if client.ip != ip:
                logger.debug(f"[更新] {client_id} IP：{client.ip} -> {ip}")
                client.ip = ip
                changed = True
            if client.port != port:
                logger.debug(f"[更新] {client_id} 端口：{client.port} -> {port}")
                client.port = port
                changed = True
            if client.is_admin != is_admin:
                logger.info(f"[更新] {client_id} 管理员状态：{client.is_admin} -> {is_admin}")
                client.is_admin = is_admin
                changed = True
            client.is_online = True
            client.update_seen()
            if changed:
                logger.debug(f"[更新] {client_id} 已更新")
                self.clients_changed.emit()
            else:
                logger.debug(f"[心跳] {client_id} 状态无变化")
            return False
        else:
            name = Protocol.get_display_name(client_id)
            client = ClientInfo(id=client_id, name=name, ip=ip, port=port, is_admin=is_admin)
            self._clients[client_id] = client
            logger.info(f"[新增] 客户端加入：{client_id}，IP：{ip}，管理员：{is_admin}")
            self.client_online.emit(client_id)
            self.clients_changed.emit()
            return True

    def mark_offline(self, client_id: str):
        """标记客户端离线"""
        if client_id in self._clients:
            if self._clients[client_id].is_online:
                logger.info(f"[离线] 客户端离线：{client_id}")
                self._clients[client_id].is_online = False
                self.clients_changed.emit()
            else:
                logger.debug(f"[离线] 客户端已离线：{client_id}")
        else:
            logger.debug(f"[离线] 客户端不存在：{client_id}")

    def get_client(self, client_id: str) -> Optional[ClientInfo]:
        client = self._clients.get(client_id)
        if client:
            logger.debug(f"[查询] 找到客户端：{client_id}，在线：{client.is_online}")
        else:
            logger.debug(f"[查询] 客户端不存在：{client_id}")
        return client

    def get_online_clients(self) -> List[ClientInfo]:
        online = [c for c in self._clients.values() if c.is_online]
        logger.debug(f"[统计] 在线客户端：{len(online)}/{len(self._clients)}")
        return online

    def get_online_admin(self) -> List[ClientInfo]:
        admins = [c for c in self._clients.values() if c.is_admin and c.is_online]
        logger.debug(f"[统计] 在线管理员：{len(admins)}")
        return admins

    def get_first_online_admin(self) -> Optional[ClientInfo]:
        admins = self.get_online_admin()
        result = admins[0] if admins else None
        logger.debug(f"[查询] 首位在线管理员：{result.id if result else 'None'}")
        return result

    def is_online(self, client_id: str) -> bool:
        client = self._clients.get(client_id)
        result = client is not None and client.is_online
        logger.debug(f"[查询] {client_id} 在线状态：{result}")
        return result

    def cleanup_timeout(self, timeout_seconds: int = 90):
        """清理超时客户端"""
        offline_count = 0
        for client_id, client in list(self._clients.items()):
            if client.is_online and client.is_timeout(timeout_seconds):
                client.is_online = False
                offline_count += 1
                logger.info(f"[超时清理] {client_id} 已超时，标记离线")
                self.client_offline.emit(client_id)
                self.clients_changed.emit()
        if offline_count > 0:
            logger.debug(f"[超时清理] 共标记 {offline_count} 个客户端离线")
        else:
            logger.debug(f"[超时清理] 无超时客户端")

    # ---------- 固定管理员 ----------
    def get_primary_admin(self) -> Optional[ClientInfo]:
        """获取固定管理员"""
        if self._primary_admin_id:
            client = self.get_client(self._primary_admin_id)
            if client and client.is_online:
                if self._primary_admin_ip and client.ip != self._primary_admin_ip:
                    logger.debug(f"[固定管理员] 更新 IP：{client.ip} -> {self._primary_admin_ip}")
                    client.ip = self._primary_admin_ip
                logger.debug(f"[固定管理员] 返回：{client.id}，在线：{client.is_online}")
                return client
            if client:
                logger.debug(f"[固定管理员] 离线：{client.id}")
                return client
            logger.debug(f"[固定管理员] 客户端不存在：{self._primary_admin_id}")
            return None
        logger.debug("[固定管理员] 未设置")
        return None

    def set_primary_admin(self, admin_id: str, admin_ip: str):
        """设置固定管理员"""
        logger.info(f"[固定管理员] 设置：{admin_id}，IP：{admin_ip}")
        self._primary_admin_id = admin_id
        self._primary_admin_ip = admin_ip
        if admin_id not in self._clients:
            name = Protocol.get_display_name(admin_id)
            client = ClientInfo(id=admin_id, name=name, ip=admin_ip, port=12346, is_admin=True)
            self._clients[admin_id] = client
            logger.debug(f"[固定管理员] 创建新客户端记录：{admin_id}")
        else:
            self._clients[admin_id].ip = admin_ip
            self._clients[admin_id].is_admin = True
            logger.debug(f"[固定管理员] 更新现有客户端：{admin_id}")
        self.clients_changed.emit()

    def clear_primary_admin(self):
        """清除固定管理员"""
        logger.info(f"[固定管理员] 清除：{self._primary_admin_id}")
        self._primary_admin_id = None
        self._primary_admin_ip = None
        self.clients_changed.emit()