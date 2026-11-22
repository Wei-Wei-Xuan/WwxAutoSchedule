"""
admin/log_service.py - 后台日志服务（无 UI 依赖）

职责：
- 监听网络消息，静默响应 ADMIN_LOG_REQUEST
- 读取本地日志，启动文件服务器，返回下载地址
- 不依赖任何窗口，程序启动即生效
"""

import os
import socket
import time
from datetime import datetime
from typing import Optional

from PyQt5.QtCore import QObject, pyqtSignal, QTimer

from network.network_manager import NetworkManager
from network.protocol import Message, MessageType
from utils.logger import get_logger
from utils.file_utils import get_data_path

logger = get_logger(__name__)


class LogService(QObject):
    """后台日志服务（单例，由 main.py 实例化）"""
    _instance = None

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

        self.network_mgr = NetworkManager()
        self._cached_local_ip = None

        # 连接网络消息信号
        self.network_mgr.message_received.connect(self._on_message_received)
        logger.info("LogService 已初始化，开始监听日志请求")

    # ---------- 核心处理 ----------
    def _on_message_received(self, msg: Message):
        """处理收到的消息（只处理远程日志请求）"""
        if msg.type != MessageType.ADMIN_LOG_REQUEST.value:
            return

        logger.info(f"[日志服务] 收到日志请求，来自：{msg.sender_id}")
        self._handle_log_request(msg)

    def _handle_log_request(self, msg: Message):
        """处理日志请求（静默响应，无 UI）- 读取最近7天日志，限制5MB"""
        content = msg.content
        if not isinstance(content, dict):
            logger.warning(f"[日志服务] 请求内容格式错误：{content}")
            return

        request_id = content.get("request_id")
        request_time = content.get("request_time", "未知")
        if not request_id:
            logger.warning("[日志服务] 请求缺少 request_id")
            return

        # ========== 1. 读取最近 7 天的所有日志（合并） ==========
        log_dir = os.path.join(get_data_path(), "logs")
        log_content = ""
        total_size = 0
        MAX_SIZE_BYTES = 5 * 1024 * 1024  # 5MB
        file_count = 0

        if os.path.exists(log_dir):
            # 获取所有 app.log* 文件
            all_files = []
            for f in os.listdir(log_dir):
                if f.startswith("app.log"):
                    full_path = os.path.join(log_dir, f)
                    try:
                        mtime = os.path.getmtime(full_path)
                        all_files.append((mtime, full_path))
                    except OSError:
                        continue

            # 按时间降序排序（最新的在前）
            all_files.sort(key=lambda x: x[0], reverse=True)

            # 只取最近 7 个文件
            recent_files = [fp for _, fp in all_files[:7]]
            file_count = len(recent_files)
            logger.info(f"[日志服务] 准备合并 {file_count} 个日志文件")

            for file_path in recent_files:
                try:
                    with open(file_path, 'r', encoding='utf-8') as f:
                        content_chunk = f.read()
                        chunk_size = len(content_chunk)

                        # 检查总大小限制
                        if total_size + chunk_size > MAX_SIZE_BYTES:
                            remaining = MAX_SIZE_BYTES - total_size
                            if remaining > 0:
                                # 只取该文件最后 remaining 字节
                                log_content += content_chunk[-remaining:]
                                logger.warning(f"[日志服务] 已达到大小限制 {MAX_SIZE_BYTES}，截断 {os.path.basename(file_path)}")
                            else:
                                logger.warning(f"[日志服务] 已达到大小限制，跳过剩余文件")
                            break

                        log_content += content_chunk
                        total_size += chunk_size

                        # 添加分隔线（方便区分哪天）
                        log_content += f"\n\n======= 文件结束: {os.path.basename(file_path)} =======\n\n"

                except Exception as e:
                    logger.warning(f"[日志服务] 读取 {file_path} 失败：{e}")

            logger.info(f"[日志服务] 合并完成，共 {file_count} 个文件，总大小 {total_size} 字节")
        else:
            log_content = f"日志目录不存在：{log_dir}"

        # 如果日志为空，填充提示
        if not log_content.strip():
            log_content = "（日志文件为空或不存在）"

        # ========== 2. 后续流程不变（写临时文件、启动服务器、返回响应） ==========
        try:
            update_dir = os.path.join(get_data_path(), "update")
            os.makedirs(update_dir, exist_ok=True)
            temp_filename = f"log_{request_id}.txt"
            temp_path = os.path.join(update_dir, temp_filename)
            with open(temp_path, 'w', encoding='utf-8') as f:
                f.write(log_content)
            logger.info(f"[日志服务] 临时日志文件已创建：{temp_path}")
        except Exception as e:
            logger.error(f"[日志服务] 创建临时文件失败：{e}")
            self._send_error_response(msg, request_id, f"创建临时文件失败：{e}")
            return

        # 3. 确保文件服务器已启动
        if not self.network_mgr.is_file_server_running():
            self.network_mgr.start_file_server()
            time.sleep(0.3)
            logger.info("[日志服务] 已启动文件服务器")

        # 4. 获取 IP
        local_ip = self._get_local_ip()
        download_url = f"http://{local_ip}:12347/{temp_filename}"

        # 5. 发送响应
        response_content = {
            "request_id": request_id,
            "request_time": request_time,
            "download_url": download_url,
            "is_last": True
        }
        response = Message.create(
            MessageType.ADMIN_LOG_RESPONSE,
            self.network_mgr.get_my_id(),
            self.network_mgr.get_my_name(),
            msg.sender_id,
            response_content
        )
        self.network_mgr.send_message(response)
        logger.info(f"[日志服务] 响应已发送，下载地址：{download_url}")

        # 6. 定时删除临时文件（10分钟后）
        def delete_temp():
            try:
                if os.path.exists(temp_path):
                    os.remove(temp_path)
                    logger.debug(f"[日志服务] 临时文件已删除：{temp_path}")
            except Exception as e:
                logger.warning(f"[日志服务] 删除临时文件失败：{e}")

        QTimer.singleShot(600 * 1000, delete_temp)

    def _send_error_response(self, req_msg: Message, request_id: str, error_msg: str):
        """发送错误响应"""
        error_content = {
            "request_id": request_id,
            "error": error_msg,
            "is_last": True
        }
        response = Message.create(
            MessageType.ADMIN_LOG_RESPONSE,
            self.network_mgr.get_my_id(),
            self.network_mgr.get_my_name(),
            req_msg.sender_id,
            error_content
        )
        self.network_mgr.send_message(response)

    # ---------- IP 获取（同 FeedbackWindow） ----------
    def _get_local_ip(self) -> str:
        """获取稳定的局域网 IP（带缓存）"""
        if self._cached_local_ip and self._cached_local_ip != "127.0.0.1":
            return self._cached_local_ip

        ip = "127.0.0.1"
        # 方法1：主机名
        try:
            hostname = socket.gethostname()
            ip = socket.gethostbyname(hostname)
            if ip and ip != "127.0.0.1":
                self._cached_local_ip = ip
                return ip
        except Exception:
            pass

        # 方法2：从 BroadcastServer 获取
        try:
            from network.broadcast_server import BroadcastServer
            bs = BroadcastServer()
            if hasattr(bs, '_local_ip') and bs._local_ip and bs._local_ip != "127.0.0.1":
                self._cached_local_ip = bs._local_ip
                return bs._local_ip
        except Exception:
            pass

        # 方法3：连接外部地址
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
            s.close()
            if ip and ip != "127.0.0.1":
                self._cached_local_ip = ip
                return ip
        except Exception:
            pass

        self._cached_local_ip = "127.0.0.1"
        return "127.0.0.1"