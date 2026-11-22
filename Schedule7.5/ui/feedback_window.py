"""
ui/feedback_window.py - 普通用户意见反馈窗口

职责：
- 显示当前管理员状态
- 向管理员发送消息
- 接收并显示管理员回复
- 接收广播通知
- 接收并处理更新通知
- 【新增】接收 ADMIN_LOG_REQUEST 并响应远程日志
- 配色：青蓝色系（强调色 #40A9FF）
【7.1 修改】静默更新：移除更新成功/失败后的 QMessageBox 弹窗
【7.3 适配】_on_update_cancel() 改为调用 updater.cancel() 适配新版更新器
【7.3 清理】移除死代码 UPDATE_AVAILABLE 处理（该消息类型已废弃）
"""

import os
import sys
import socket
import threading
import time
from datetime import datetime

from PyQt5.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QWidget, QLabel,
    QPushButton, QTextEdit, QMessageBox, QProgressDialog,
    QApplication, QSizePolicy
)
from PyQt5.QtCore import Qt, pyqtSignal, QTimer, QEvent
from PyQt5.QtGui import QTextCursor

from ui.base_window import BaseWindow
from core.config_manager import ConfigManager
from network.network_manager import NetworkManager
from network.client_manager import ClientManager
from network.protocol import Message, MessageType
from admin.admin_auth import AdminAuth
from admin.message_store import MessageStore
from update.updater import Updater
from utils.logger import get_logger
from utils.file_utils import get_data_path

logger = get_logger(__name__)


class FeedbackWindow(QDialog, BaseWindow):
    """普通用户反馈窗口"""

    # 青蓝色系配色（固定，不跟随全局主题）
    COLOR_PRIMARY = "#40A9FF"
    COLOR_PRIMARY_HOVER = "#2D8FD9"
    COLOR_PRIMARY_PRESSED = "#1A7ABF"
    COLOR_BG = "#F0F8FF"
    COLOR_TEXT = "#1A3A5C"
    COLOR_BORDER = "#B8D8F0"

    def __init__(self, parent=None):
        super().__init__(parent)

        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Window | Qt.WindowMinMaxButtonsHint)
        self.resize(500, 600)
        self.setAttribute(Qt.WA_DeleteOnClose)

        self.drag_pos = None

        self.network_mgr = NetworkManager()
        self.client_mgr = ClientManager()
        self.message_store = MessageStore()
        self.admin_auth = AdminAuth()
        self.config_mgr = ConfigManager()

        self._my_id = self.client_mgr.get_my_id()
        self._my_name = self.client_mgr.get_my_name()
        self._admin_window = None
        self._progress_dialog = None
        self._current_log_request_id = None
        self._cached_local_ip = None

        # 更新器
        self.updater = Updater()
        self.updater.update_status.connect(self._on_update_status)
        self.updater.update_progress.connect(self._on_update_progress)
        self.updater.update_complete.connect(self._on_update_complete)

        # 如果是管理员模式，直接切换到管理员窗口
        if self.admin_auth.is_admin_mode:
            self._open_admin_window()
            return

        self._init_ui_normal()
        self._connect_signals()
        self._load_history()

        self._status_timer = QTimer()
        self._status_timer.timeout.connect(self._update_admin_status)
        self._status_timer.start(5000)

        self._apply_theme()

        logger.info("反馈窗口已打开（普通模式）")

    # ---------- UI 初始化 ----------
    def _init_ui_normal(self):
        """初始化普通用户界面"""
        self.title_bar = self.setup_custom_title_bar("💬 意见反馈", show_minimize=True)

        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)
        main_layout.addWidget(self.title_bar)

        self.info_label = QLabel("💡 您正在向管理员发送反馈")
        self.info_label.setStyleSheet("color: #666; padding: 8px; background: #E8F4FD; border-radius: 4px;")
        self.info_label.setWordWrap(True)
        self.info_label.setMinimumHeight(30)
        main_layout.addWidget(self.info_label)

        self.chat_display = QTextEdit()
        self.chat_display.setReadOnly(True)
        self.chat_display.setStyleSheet("border: 1px solid #dce1e8; border-radius: 6px; background: #fafafa;")
        main_layout.addWidget(self.chat_display, stretch=1)

        input_widget = QWidget()
        input_widget.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Minimum)
        input_layout = QHBoxLayout(input_widget)
        input_layout.setContentsMargins(10, 5, 10, 5)

        self.msg_input = QTextEdit()
        self.msg_input.setPlaceholderText("输入反馈内容... (Ctrl+Enter 发送)")
        self.msg_input.setMinimumHeight(60)
        self.msg_input.setMaximumHeight(120)
        self.msg_input.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.MinimumExpanding)
        self.msg_input.installEventFilter(self)

        send_btn = QPushButton("发送")
        send_btn.setFixedSize(80, 60)
        send_btn.clicked.connect(self._send_message)

        input_layout.addWidget(self.msg_input, stretch=1)
        input_layout.addWidget(send_btn)
        main_layout.addWidget(input_widget)

        hint = QLabel("⏱ 消息会发送给在线管理员")
        hint.setStyleSheet("color: #999; font-size: 11px;")
        hint.setAlignment(Qt.AlignCenter)
        main_layout.addWidget(hint)

        screen = QApplication.primaryScreen().availableGeometry()
        self.move((screen.width() - self.width()) // 2, (screen.height() - self.height()) // 2)

        logger.debug("[反馈窗口] UI 初始化完成")

    def _apply_theme(self):
        """应用青蓝色系固定样式"""
        self.setStyleSheet(f"""
            QDialog {{
                background-color: {self.COLOR_BG};
            }}
            QLabel {{
                color: {self.COLOR_TEXT};
                font-family: "Microsoft YaHei";
            }}
            QTextEdit {{
                background-color: white;
                border: 1px solid {self.COLOR_BORDER};
                border-radius: 6px;
                font-family: "Microsoft YaHei";
                font-size: 13px;
            }}
            QPushButton {{
                background-color: {self.COLOR_PRIMARY};
                color: white;
                border: none;
                border-radius: 4px;
                padding: 6px 14px;
                font-family: "Microsoft YaHei";
                font-size: 13px;
            }}
            QPushButton:hover {{
                background-color: {self.COLOR_PRIMARY_HOVER};
            }}
            QPushButton:pressed {{
                background-color: {self.COLOR_PRIMARY_PRESSED};
            }}
            QScrollBar:vertical {{
                background-color: #E8F4FD;
                width: 10px;
                border-radius: 5px;
            }}
            QScrollBar::handle:vertical {{
                background-color: {self.COLOR_BORDER};
                border-radius: 5px;
                min-height: 20px;
            }}
            QScrollBar::handle:vertical:hover {{
                background-color: {self.COLOR_PRIMARY_HOVER};
            }}
        """)

    # ---------- 信号连接 ----------
    def _connect_signals(self):
        self.network_mgr.message_received.connect(self._on_message_received)
        self.client_mgr.clients_changed.connect(self._update_admin_status)
        logger.debug("[反馈窗口] 信号连接完成")

    def eventFilter(self, obj, event):
        if obj == self.msg_input and event.type() == QEvent.KeyPress:
            if event.key() == Qt.Key_Return and (event.modifiers() & Qt.ControlModifier):
                self._send_message()
                return True
        return super().eventFilter(obj, event)

    # ---------- 历史加载 ----------
    def _load_history(self):
        """加载聊天历史"""
        self.chat_display.clear()
        msgs = self.message_store.get_messages(self._my_id, limit=100)

        primary_admin = self.client_mgr.get_primary_admin()
        primary_admin_id = primary_admin.id if primary_admin else None

        filtered_msgs = []
        for m in msgs:
            if m["sender_id"] != self._my_id and m["target_id"] != self._my_id:
                continue

            other_id = m["sender_id"] if m["sender_id"] != self._my_id else m["target_id"]
            other = self.client_mgr.get_client(other_id)

            is_admin = False

            if other and other.is_admin:
                is_admin = True
            elif primary_admin_id and other_id == primary_admin_id:
                is_admin = True
            elif other_id == "all":
                sender = self.client_mgr.get_client(m["sender_id"])
                if sender and sender.is_admin:
                    is_admin = True
                elif primary_admin_id and m["sender_id"] == primary_admin_id:
                    is_admin = True
                elif m["sender_id"] == self._my_id:
                    is_admin = True
            else:
                try:
                    from core.config_manager import ConfigManager
                    config_mgr = ConfigManager()
                    manual = config_mgr.get_manual_admin()
                    if manual.get("is_set") and manual.get("admin_id") == other_id:
                        is_admin = True
                except Exception:
                    pass

            if not is_admin:
                continue
            filtered_msgs.append(m)

        if not filtered_msgs:
            self.chat_display.setText("暂无聊天记录")
            return

        for m in filtered_msgs:
            from_me = m["sender_id"] == self._my_id
            sender_name = "我" if from_me else f"管理员 ({m['sender_name']})"
            color = "#40A9FF" if from_me else "#e67e22"
            bg = "#D6EEFF" if from_me else "#FDEBD0"
            align = "right" if from_me else "left"
            html = f"""
            <div style="margin: 6px 0; padding: 4px 8px; text-align: {align};">
                <span style="color: {color}; font-weight: bold;">{sender_name}</span>
                <span style="color: #999; font-size: 11px; margin-left: 8px;">{m['timestamp']}</span>
                <br>
                <span style="background: {bg}; padding: 6px 12px; border-radius: 8px; display: inline-block; max-width: 70%; word-wrap: break-word; white-space: pre-wrap;">
                    {m['content']}
                </span>
            </div>
            """
            self.chat_display.insertHtml(html)

        cursor = self.chat_display.textCursor()
        cursor.movePosition(QTextCursor.End)
        self.chat_display.setTextCursor(cursor)

        admin_clients = [c for c in self.client_mgr.get_online_clients() if c.is_admin]
        for admin in admin_clients:
            self.message_store.mark_as_read(self._my_id, admin.id)
        primary = self.client_mgr.get_primary_admin()
        if primary and primary.id not in [c.id for c in admin_clients]:
            self.message_store.mark_as_read(self._my_id, primary.id)
        for m in msgs:
            if m["target_id"] == "all" and m["sender_id"] != self._my_id:
                sender = self.client_mgr.get_client(m["sender_id"])
                if sender and sender.is_admin:
                    self.message_store.mark_as_read(self._my_id, "all")
            elif m["target_id"] == "all" and m["sender_id"] == self._my_id:
                self.message_store.mark_as_read(self._my_id, "all")

    # ---------- 消息处理 ----------
    def _on_message_received(self, msg):
        """收到消息"""
        logger.debug(f"[反馈窗口] 收到消息：{msg.type}，{msg.sender_id} -> {msg.target_id}")

        # 【7.3 清理】UPDATE_AVAILABLE 消息类型已废弃，改为通过 ADMIN_STATUS 广播触发更新
        # 保留此分支仅用于兼容旧版本（7.2及以下），但实际不会收到该类型消息
        if msg.type == MessageType.UPDATE_AVAILABLE.value:
            logger.info("收到更新通知（旧版消息类型，已废弃）")
            self.updater.on_update_available(msg)
            return

        if msg.type == MessageType.ADMIN_BROADCAST.value:
            content = msg.content
            if isinstance(content, dict):
                broadcast_content = content.get("content", "（空内容）")
                timestamp = content.get("timestamp", msg.timestamp)
                logger.debug(f"[反馈窗口] 收到广播：{broadcast_content[:30]}...")
                html = f"""
                <div style="margin: 12px 0; padding: 8px 12px; text-align: center; background: #FEF9E7; border: 1px solid #F9E79F; border-radius: 8px;">
                    <span style="color: #E67E22; font-weight: bold;">📢 广播通知</span>
                    <span style="color: #999; font-size: 11px; margin-left: 8px;">{timestamp}</span>
                    <br>
                    <span style="color: #333; font-size: 14px; display: block; margin-top: 4px;">
                        {broadcast_content}
                    </span>
                </div>
                """
                self.chat_display.insertHtml(html)
                cursor = self.chat_display.textCursor()
                cursor.movePosition(QTextCursor.End)
                self.chat_display.setTextCursor(cursor)

                # 【7.3 修复】发送 ACK 确认，让管理员知道已收到广播
                broadcast_id = content.get("broadcast_id")
                if broadcast_id:
                    ack_content = {
                        "broadcast_id": broadcast_id,
                        "client_id": self._my_id,
                        "client_name": self._my_name
                    }
                    ack_msg = Message.create(
                        MessageType.BROADCAST_ACK,
                        self._my_id,
                        self._my_name,
                        msg.sender_id,  # 回复给发送者（管理员）
                        ack_content
                    )
                    self.network_mgr.send_message(ack_msg)
                    logger.debug(f"[反馈窗口] 已发送广播 ACK：{broadcast_id}")
                return

        if msg.sender_id == self._my_id:
            return

        client = self.client_mgr.get_client(msg.sender_id)
        if not client or not client.is_admin:
            logger.debug(f"[反馈窗口] 消息来自非管理员：{msg.sender_id}")
            return
        if not msg.is_for_me(self._my_id):
            logger.debug(f"[反馈窗口] 消息不是发给我的：{msg.target_id}")
            return

        logger.info(f"[反馈窗口] 收到管理员消息：{msg.sender_id} -> {self._my_id}")
        self.message_store.save_message(msg)
        self._load_history()
        self.setWindowTitle("💬 意见反馈 *")

    # ---------- 远程日志响应 ----------
    def _on_log_request(self, msg: Message):
        """处理远程日志请求（HTTP方式）- 读取最近7天日志，限制5MB"""
        content = msg.content
        if not isinstance(content, dict):
            logger.warning(f"[远程日志] 请求内容格式错误：{content}")
            return

        request_id = content.get("request_id")
        request_time = content.get("request_time", "未知")

        if not request_id:
            logger.warning("[远程日志] 请求缺少 request_id")
            return

        logger.info(f"[远程日志] 处理请求：{request_id}，来自：{msg.sender_id}")

        log_dir = os.path.join(get_data_path(), "logs")
        log_content = ""
        total_size = 0
        MAX_SIZE_BYTES = 5 * 1024 * 1024
        file_count = 0

        if os.path.exists(log_dir):
            all_files = []
            for f in os.listdir(log_dir):
                if f.startswith("app.log"):
                    full_path = os.path.join(log_dir, f)
                    try:
                        mtime = os.path.getmtime(full_path)
                        all_files.append((mtime, full_path))
                    except OSError:
                        continue

            all_files.sort(key=lambda x: x[0], reverse=True)
            recent_files = [fp for _, fp in all_files[:7]]
            file_count = len(recent_files)
            logger.info(f"[远程日志] 准备合并 {file_count} 个日志文件")

            for file_path in recent_files:
                try:
                    with open(file_path, 'r', encoding='utf-8') as f:
                        content_chunk = f.read()
                        chunk_size = len(content_chunk)

                        if total_size + chunk_size > MAX_SIZE_BYTES:
                            remaining = MAX_SIZE_BYTES - total_size
                            if remaining > 0:
                                log_content += content_chunk[-remaining:]
                                logger.warning(f"[远程日志] 已达到大小限制，截断 {os.path.basename(file_path)}")
                            break

                        log_content += content_chunk
                        total_size += chunk_size
                        log_content += f"\n\n======= 文件结束: {os.path.basename(file_path)} =======\n\n"

                except Exception as e:
                    logger.warning(f"[远程日志] 读取 {file_path} 失败：{e}")

            logger.info(f"[远程日志] 合并完成，共 {file_count} 个文件，总大小 {total_size} 字节")
        else:
            log_content = f"日志目录不存在：{log_dir}"

        if not log_content.strip():
            log_content = "（日志文件为空或不存在）"

        try:
            update_dir = os.path.join(get_data_path(), "update")
            os.makedirs(update_dir, exist_ok=True)
            temp_filename = f"log_{request_id}.txt"
            temp_path = os.path.join(update_dir, temp_filename)
            with open(temp_path, 'w', encoding='utf-8') as f:
                f.write(log_content)
            logger.info(f"[远程日志] 临时日志文件已创建：{temp_path}")

            if not self.network_mgr.is_file_server_running():
                self.network_mgr.start_file_server()
                time.sleep(0.3)
                logger.info("[远程日志] 已启动文件服务器")

            local_ip = self._get_local_ip()
            base_url = f"http://{local_ip}:12347/"
            download_url = base_url + temp_filename

            response_content = {
                "request_id": request_id,
                "request_time": request_time,
                "download_url": download_url,
                "is_last": True
            }
            response = Message.create(
                MessageType.ADMIN_LOG_RESPONSE,
                self._my_id,
                self._my_name,
                msg.sender_id,
                response_content
            )
            self.network_mgr.send_message(response)
            logger.info(f"[远程日志] 响应已发送，下载地址：{download_url}")

            sender = self.client_mgr.get_client(msg.sender_id)
            sender_name = sender.name if sender else msg.sender_name
            self.chat_display.insertHtml(f"""
            <div style="margin: 8px 0; padding: 6px 12px; text-align: center; background: #E8F4FD; border-radius: 6px; border-left: 4px solid #40A9FF;">
                <span style="color: #1A3A5C;">📤 已向 <b>{sender_name}</b> 提供日志下载（最近7天，{file_count}个文件）</span>
            </div>
            """)
            cursor = self.chat_display.textCursor()
            cursor.movePosition(QTextCursor.End)
            self.chat_display.setTextCursor(cursor)

            def delete_temp():
                try:
                    if os.path.exists(temp_path):
                        os.remove(temp_path)
                        logger.info(f"[远程日志] 临时文件已删除：{temp_path}")
                except Exception as e:
                    logger.warning(f"[远程日志] 删除临时文件失败：{e}")

            QTimer.singleShot(600 * 1000, delete_temp)

        except Exception as e:
            logger.error(f"[远程日志] HTTP 方式处理失败：{e}", exc_info=True)
            error_response = {
                "request_id": request_id,
                "error": f"生成日志下载失败：{e}",
                "is_last": True
            }
            response = Message.create(
                MessageType.ADMIN_LOG_RESPONSE,
                self._my_id,
                self._my_name,
                msg.sender_id,
                error_response
            )
            self.network_mgr.send_message(response)

    def _get_local_ip(self) -> str:
        """获取稳定的局域网 IP（带缓存）"""
        if self._cached_local_ip and self._cached_local_ip != "127.0.0.1":
            return self._cached_local_ip

        ip = "127.0.0.1"

        try:
            hostname = socket.gethostname()
            ip = socket.gethostbyname(hostname)
            if ip and ip != "127.0.0.1":
                self._cached_local_ip = ip
                logger.debug(f"[获取IP] 方法1(gethostbyname)成功：{ip}")
                return ip
        except Exception as e:
            logger.debug(f"[获取IP] 方法1失败：{e}")

        try:
            from network.broadcast_server import BroadcastServer
            bs = BroadcastServer()
            if hasattr(bs, '_local_ip') and bs._local_ip and bs._local_ip != "127.0.0.1":
                self._cached_local_ip = bs._local_ip
                logger.debug(f"[获取IP] 方法2(BroadcastServer)成功：{bs._local_ip}")
                return bs._local_ip
        except Exception as e:
            logger.debug(f"[获取IP] 方法2失败：{e}")

        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
            s.close()
            if ip and ip != "127.0.0.1":
                self._cached_local_ip = ip
                logger.debug(f"[获取IP] 方法3(外部连接)成功：{ip}")
                return ip
        except Exception as e:
            logger.debug(f"[获取IP] 方法3失败：{e}")

        self._cached_local_ip = "127.0.0.1"
        logger.warning("[获取IP] 所有方法均失败，使用 127.0.0.1")
        return "127.0.0.1"

    def _send_message(self):
        """发送消息"""
        content = self.msg_input.toPlainText().strip()
        if not content:
            return

        target = None
        primary_admin = self.client_mgr.get_primary_admin()
        if primary_admin:
            if primary_admin.is_online:
                target = primary_admin
            else:
                QMessageBox.warning(self, "提示", "管理员当前不在线，消息已暂存，上线后自动发送")
                target = primary_admin

        if not target:
            target = self.client_mgr.get_first_online_admin()
            if not target:
                QMessageBox.warning(self, "提示", "当前没有在线管理员，无法发送消息")
                return

        target_id = target.id
        msg = Message.create(MessageType.MESSAGE, self._my_id, self._my_name, target_id, content)

        success = self.network_mgr.send_message(msg)

        self.message_store.save_message(msg)
        self._load_history()
        self.msg_input.clear()
        self.setWindowTitle("💬 意见反馈")

        if not success:
            logger.warning(f"[反馈窗口] 消息发送失败，但已保存到本地：{content[:30]}...")
            self.chat_display.insertHtml(f"""
            <div style="margin: 4px 0; padding: 2px 10px; text-align: right; color: #e74c3c; font-size: 11px;">
                ⚠️ 消息已保存，但发送失败（管理员可能离线）
            </div>
            """)
            cursor = self.chat_display.textCursor()
            cursor.movePosition(QTextCursor.End)
            self.chat_display.setTextCursor(cursor)

    # ---------- 管理员状态 ----------
    def _update_admin_status(self):
        """更新管理员状态显示"""
        primary = self.client_mgr.get_primary_admin()
        if primary:
            name = primary.name
            status = "在线" if primary.is_online else "离线"
            self.info_label.setText(f"✅ 当前管理员：{name} ({status})")
            self.info_label.setStyleSheet("color: #27ae60; padding: 8px; background: #E8F8F5; border-radius: 4px;")
        else:
            admins = self.client_mgr.get_online_admin()
            if admins:
                names = [a.name for a in admins]
                self.info_label.setText(f"✅ 在线管理员：{', '.join(names)}")
                self.info_label.setStyleSheet("color: #27ae60; padding: 8px; background: #E8F8F5; border-radius: 4px;")
            else:
                self.info_label.setText("⚠️ 当前没有在线管理员")
                self.info_label.setStyleSheet("color: #e67e22; padding: 8px; background: #FEF9E7; border-radius: 4px;")

    # ---------- 管理员模式切换 ----------
    def _open_admin_window(self):
        """打开管理员窗口"""
        if self._admin_window is not None:
            try:
                self._admin_window.raise_()
                self._admin_window.activateWindow()
                return
            except Exception:
                self._admin_window = None

        self.hide()

        from ui.admin_window import AdminWindow
        self._admin_window = AdminWindow(None)
        self._admin_window.window_closed.connect(self._on_admin_closed)
        self._admin_window.show()
        logger.info("管理员窗口已打开（独立窗口）")

    def _on_admin_closed(self):
        """管理员窗口关闭"""
        self._admin_window = None

        if self.admin_auth.is_admin_mode:
            reply = QMessageBox.question(
                self,
                "确认退出",
                "管理员U盘仍在插入，关闭窗口将退出程序。\n确定要退出吗？",
                QMessageBox.Yes | QMessageBox.No
            )
            if reply == QMessageBox.Yes:
                QApplication.quit()
            else:
                self._open_admin_window()
            return

        self.show()
        self.raise_()
        self.activateWindow()
        logger.info("反馈窗口已重新显示")

    # ---------- 【7.1 修改】静默更新 ----------
    def _on_update_status(self, status):
        """更新状态"""
        if self._progress_dialog is not None:
            self._progress_dialog.setLabelText(status)
            if not self._progress_dialog.isVisible():
                self._progress_dialog.show()
        else:
            self._progress_dialog = QProgressDialog(status, "取消", 0, 0, self)
            self._progress_dialog.setWindowModality(Qt.WindowModal)
            self._progress_dialog.setMinimumDuration(0)
            self._progress_dialog.canceled.connect(self._on_update_cancel)
            self._progress_dialog.show()
            QApplication.processEvents()

    def _on_update_progress(self, current, total):
        """更新进度"""
        if self._progress_dialog:
            self._progress_dialog.setMaximum(total)
            self._progress_dialog.setValue(current)

    def _on_update_complete(self, success, message):
        """
        【7.1 修改】静默更新完成：
        - 不再弹出 QMessageBox 弹窗
        - 仅通过日志记录和状态提示
        - 失败时在聊天区域显示提示
        """
        if self._progress_dialog:
            try:
                self._progress_dialog.canceled.disconnect(self._on_update_cancel)
            except Exception:
                pass
            self._progress_dialog.close()
            self._progress_dialog = None

        if success:
            logger.info(f"[更新] 成功：{message}")
            # 在聊天区域显示成功信息
            self.chat_display.insertHtml(f"""
            <div style="margin: 8px 0; padding: 6px 12px; text-align: center; background: #D5F5E3; border-radius: 6px; border-left: 4px solid #27ae60;">
                <span style="color: #27ae60;">✅ 更新成功，程序即将重启</span>
            </div>
            """)
            # 延迟退出（让用户看到提示）
            QTimer.singleShot(2000, QApplication.quit)
        else:
            logger.warning(f"[更新] 失败：{message}")
            # 在聊天区域显示失败信息（含杀毒软件提示）
            self.chat_display.insertHtml(f"""
            <div style="margin: 8px 0; padding: 6px 12px; text-align: center; background: #FDEBD0; border-radius: 6px; border-left: 4px solid #E67E22;">
                <span style="color: #E67E22;">⚠️ 更新失败：{message}</span>
                <br>
                <span style="color: #E67E22; font-size: 12px;">💡 提示：如果更新失败，请暂时关闭杀毒软件后重试</span>
            </div>
            """)

    # ---------- 【7.3 修改】取消更新适配新版更新器 ----------
    def _on_update_cancel(self):
        """取消更新"""
        if hasattr(self, 'updater') and self.updater:
            self.updater.cancel()
        if self._progress_dialog:
            self._progress_dialog.close()
            self._progress_dialog = None

    # ---------- 窗口关闭 ----------
    def closeEvent(self, event):
        if hasattr(self, '_status_timer'):
            self._status_timer.stop()
        event.accept()