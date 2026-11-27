"""
ui/admin_window.py - 管理员控制台主窗口

职责：
- 显示在线班级列表
- 聊天（单聊/广播）
- 上传新版本、推送更新
- 设置/取消本机为固定管理员
- 接收广播 ACK 状态反馈
- 【核心】U盘未拔出时禁止关闭窗口
- 配色：蓝紫色系（强调色 #7B61FF）
【7.1 修改】IP获取优化：优先使用 BroadcastServer.get_local_ip()
【7.3 修改】上传新版本改为全量 ZIP + 版本号输入，移除 manifest_builder 依赖
"""

import os
import sys
import socket
import json
import zipfile
import hashlib
from datetime import datetime
from typing import Optional

from PyQt5.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QWidget, QLabel,
    QPushButton, QListWidget, QListWidgetItem, QTextEdit,
    QSplitter, QFileDialog, QMessageBox, QProgressDialog,
    QApplication, QSizePolicy, QInputDialog
)
from PyQt5.QtCore import Qt, pyqtSignal, QTimer, QEvent
from PyQt5.QtGui import QFont, QTextCursor

from ui.base_window import BaseWindow
from ui.admin_status_bar import AdminStatusBar
from core.config_manager import ConfigManager
from network.network_manager import NetworkManager
from network.client_manager import ClientManager
from network.protocol import Message, MessageType
from admin.admin_auth import AdminAuth
from admin.message_store import MessageStore
from admin.broadcast_manager import AdminBroadcastManager
from utils.logger import get_logger
from utils.file_utils import get_data_path

logger = get_logger(__name__)


class AdminWindow(QDialog, BaseWindow):
    """管理员控制台窗口"""

    window_closed = pyqtSignal()

    # 蓝紫色系配色（固定，不跟随全局主题）
    COLOR_PRIMARY = "#7B61FF"
    COLOR_PRIMARY_HOVER = "#6A4FD1"
    COLOR_PRIMARY_PRESSED = "#5A3FB8"
    COLOR_BG = "#F5F3FF"
    COLOR_TEXT = "#2D2A3E"
    COLOR_BORDER = "#D8D0F0"

    def __init__(self, parent=None):
        super().__init__(parent)

        self.setWindowFlags(
            Qt.FramelessWindowHint |
            Qt.Window |
            Qt.WindowMinMaxButtonsHint |
            Qt.WindowStaysOnTopHint
        )
        self.resize(1100, 700)
        self.setAttribute(Qt.WA_DeleteOnClose)

        # 初始化核心模块
        self.network_mgr = NetworkManager()
        self.client_mgr = ClientManager()
        self.message_store = MessageStore()
        self.admin_auth = AdminAuth()
        self.config_mgr = ConfigManager()

        self._my_id = self.client_mgr.get_my_id()
        self._my_name = self.client_mgr.get_my_name()
        self._current_target = None
        self._server_url = ""
        self._log_request_id = None
        self._selected_log_dir = None

        # 广播管理器
        self.broadcast_manager = AdminBroadcastManager()
        self.broadcast_manager.broadcast_status_updated.connect(self._on_broadcast_status_updated)

        # 监听管理员退出信号
        self.admin_auth.admin_deactivated.connect(self._on_admin_deactivated)

        self._init_ui()
        self._connect_signals()
        self._load_conversations()
        self._start_auto_refresh()
        self._update_admin_ui_state()
        self._refresh_class_list()

        # 应用蓝紫色系样式
        self._apply_theme()

        logger.info("管理员窗口已打开")

    # ---------- UI 初始化 ----------
    def _init_ui(self):
        """初始化 UI 布局"""
        # 标题栏
        self.title_bar = self.setup_custom_title_bar("📢 管理员控制台", show_minimize=True)

        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)
        main_layout.addWidget(self.title_bar)

        self.drag_pos = None
        self.title_bar.mousePressEvent = self._on_title_bar_press
        self.title_bar.mouseMoveEvent = self._on_title_bar_move

        # 1. 状态栏
        self.status_bar = AdminStatusBar()
        self.status_bar.setMinimumHeight(30)
        main_layout.addWidget(self.status_bar)

        # 2. 功能按钮栏
        func_widget = QWidget()
        func_widget.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Minimum)
        func_layout = QHBoxLayout(func_widget)
        func_layout.setContentsMargins(10, 5, 10, 5)
        func_layout.setSpacing(6)

        self.btn_set_admin = QPushButton("🔑 设置本机为管理员")
        self.btn_set_admin.clicked.connect(self._on_set_admin_clicked)

        self.btn_unset_admin = QPushButton("❌ 取消管理员")
        self.btn_unset_admin.clicked.connect(self._on_unset_admin_clicked)
        self.btn_unset_admin.setVisible(False)

        self.btn_broadcast = QPushButton("📢 广播给所有人")
        self.btn_broadcast.clicked.connect(self._send_broadcast)

        self.btn_log = QPushButton("📄 远程日志")
        self.btn_log.clicked.connect(self._request_remote_log)

        self.btn_upload = QPushButton("📤 上传新版本")
        self.btn_upload.clicked.connect(self._upload_new_version)

        self.btn_push_update = QPushButton("📦 推送更新")
        self.btn_push_update.clicked.connect(self._push_update)
        self.btn_push_update.setEnabled(False)

        self.btn_local_log = QPushButton("💻 提取本机日志")
        self.btn_local_log.clicked.connect(self._extract_local_log)
        func_layout.addWidget(self.btn_local_log)

        func_layout.addWidget(self.btn_set_admin)
        func_layout.addWidget(self.btn_unset_admin)
        func_layout.addWidget(self.btn_broadcast)
        func_layout.addWidget(self.btn_log)
        func_layout.addWidget(self.btn_upload)
        func_layout.addWidget(self.btn_push_update)
        func_layout.addStretch()

        main_layout.addWidget(func_widget)

        # 3. 主体区域（左侧列表 + 右侧聊天）
        splitter = QSplitter(Qt.Horizontal)
        splitter.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

        # 左侧：班级列表
        left = QWidget()
        left.setMinimumWidth(200)
        left.setMaximumWidth(400)
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(10, 10, 10, 10)

        title = QLabel("📋 在线班级")
        title.setFont(QFont("Microsoft YaHei", 14, QFont.Bold))
        left_layout.addWidget(title)

        self.class_list = QListWidget()
        self.class_list.itemClicked.connect(self._on_class_selected)
        left_layout.addWidget(self.class_list)

        self.status_label = QLabel("在线: 0 | 管理员: 0")
        self.status_label.setStyleSheet("color: #666; font-size: 12px;")
        left_layout.addWidget(self.status_label)

        # 右侧：聊天区域
        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(10, 10, 10, 10)

        self.chat_title = QLabel("请选择班级")
        self.chat_title.setFont(QFont("Microsoft YaHei", 14, QFont.Bold))
        right_layout.addWidget(self.chat_title)

        self.chat_display = QTextEdit()
        self.chat_display.setReadOnly(True)
        right_layout.addWidget(self.chat_display, stretch=1)

        # 输入区
        input_widget = QWidget()
        input_widget.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Minimum)
        input_layout = QHBoxLayout(input_widget)
        input_layout.setContentsMargins(0, 5, 0, 5)

        self.msg_input = QTextEdit()
        self.msg_input.setPlaceholderText("输入消息... (Ctrl+Enter 发送)")
        self.msg_input.setMinimumHeight(60)
        self.msg_input.setMaximumHeight(120)
        self.msg_input.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.MinimumExpanding)
        self.msg_input.installEventFilter(self)

        send_btn = QPushButton("发送")
        send_btn.setFixedSize(80, 60)
        send_btn.clicked.connect(self._send_message)

        input_layout.addWidget(self.msg_input, stretch=1)
        input_layout.addWidget(send_btn)
        right_layout.addWidget(input_widget)

        splitter.addWidget(left)
        splitter.addWidget(right)
        splitter.setSizes([280, 820])

        main_layout.addWidget(splitter, stretch=1)

        # 窗口居中
        screen = QApplication.primaryScreen().availableGeometry()
        self.move((screen.width() - self.width()) // 2, (screen.height() - self.height()) // 2)

        self.showNormal()
        logger.debug("[管理员窗口] UI 初始化完成")

    def _on_title_bar_press(self, event):
        if event.button() == Qt.LeftButton:
            self.drag_pos = event.globalPos() - self.frameGeometry().topLeft()
            event.accept()

    def _on_title_bar_move(self, event):
        if event.buttons() == Qt.LeftButton and self.drag_pos is not None:
            self.move(event.globalPos() - self.drag_pos)
            event.accept()

    def _apply_theme(self):
        """应用蓝紫色系固定样式"""
        self.setStyleSheet(f"""
            QDialog {{
                background-color: {self.COLOR_BG};
            }}
            QLabel {{
                color: {self.COLOR_TEXT};
                font-family: "Microsoft YaHei";
            }}
            QListWidget {{
                background-color: white;
                border: 1px solid {self.COLOR_BORDER};
                border-radius: 6px;
            }}
            QListWidget::item {{
                padding: 8px 10px;
                border-bottom: 1px solid #F0EDF8;
            }}
            QListWidget::item:selected {{
                background-color: {self.COLOR_PRIMARY};
                color: white;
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
            QPushButton:disabled {{
                background-color: #C8C0D8;
                color: #888;
            }}
            QSplitter::handle {{
                background-color: {self.COLOR_BORDER};
                width: 2px;
            }}
            QScrollBar:vertical {{
                background-color: #F0EDF8;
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
        self.client_mgr.clients_changed.connect(self._refresh_class_list)
        self.network_mgr.message_received.connect(self._on_message_received)

        from network.broadcast_server import BroadcastServer
        self._broadcast_server = BroadcastServer()
        self._broadcast_server.broadcast_received.connect(self._on_broadcast_received)

        logger.debug("[管理员窗口] 信号连接完成")

    def eventFilter(self, obj, event):
        if obj == self.msg_input and event.type() == QEvent.KeyPress:
            if event.key() == Qt.Key_Return and (event.modifiers() & Qt.ControlModifier):
                self._send_message()
                return True
        return super().eventFilter(obj, event)

    # ---------- 班级列表 ----------
    def _refresh_class_list(self):
        """刷新在线班级列表"""
        self.class_list.clear()
        for client in sorted(self.client_mgr.get_online_clients(), key=lambda c: c.name):
            if client.id == self._my_id:
                continue
            display = client.name
            if client.is_admin:
                display += " 👑"
            unread = self.message_store.get_unread_count(self._my_id, client.id)
            if unread:
                display += f" ({unread}条未读)"
            item = QListWidgetItem(display)
            item.setData(Qt.UserRole, client.id)
            self.class_list.addItem(item)

        admins = len([c for c in self.client_mgr.get_online_clients() if c.is_admin])
        total = len(self.client_mgr.get_online_clients())
        self.status_label.setText(f"在线: {total} | 管理员: {admins}")

        self.status_bar.update_client_count(total, len([c for c in self.client_mgr.get_online_clients() if c.is_online]))
        self.status_bar.update_config_version(self.config_mgr.get_config_version())

    def _on_class_selected(self, item):
        """选择班级"""
        target = item.data(Qt.UserRole)
        if not target:
            return
        self._current_target = target
        client = self.client_mgr.get_client(target)
        self.chat_title.setText(f"💬 {client.name if client else target}")
        self.message_store.mark_as_read(self._my_id, target)
        self._load_chat_history(target)
        self._refresh_class_list()
        logger.debug(f"[管理员窗口] 选择班级：{target}")

    def _load_chat_history(self, target_id: str):
        """加载聊天历史"""
        self.chat_display.clear()
        msgs = self.message_store.get_messages(self._my_id, target_id, limit=100)
        if not msgs:
            self.chat_display.setText("暂无聊天记录")
            return

        for msg in msgs:
            from_me = msg["sender_id"] == self._my_id
            sender = "我" if from_me else msg["sender_name"]
            color = "#7B61FF" if from_me else "#27ae60"
            align = "right" if from_me else "left"
            bg = "#EDE8FF" if from_me else "#D5F5E3"
            html = f"""
            <div style="margin: 6px 0; padding: 4px 8px; text-align: {align};">
                <span style="color: {color}; font-weight: bold;">{sender}</span>
                <span style="color: #999; font-size: 11px; margin-left: 8px;">{msg['timestamp']}</span>
                <br>
                <span style="background: {bg}; padding: 6px 12px; border-radius: 8px; display: inline-block; max-width: 70%; word-wrap: break-word; white-space: pre-wrap;">
                    {msg['content']}
                </span>
            </div>
            """
            self.chat_display.insertHtml(html)

        cursor = self.chat_display.textCursor()
        cursor.movePosition(QTextCursor.End)
        self.chat_display.setTextCursor(cursor)

    def _load_conversations(self):
        """加载对话列表"""
        if self.class_list.count() > 0:
            self.class_list.setCurrentRow(0)
            self._on_class_selected(self.class_list.currentItem())

    def _start_auto_refresh(self):
        """自动刷新定时器"""
        self._refresh_timer = QTimer(self)
        self._refresh_timer.timeout.connect(self._refresh_class_list)
        self._refresh_timer.start(10000)
        logger.debug("[管理员窗口] 自动刷新定时器已启动，间隔10秒")

    # ---------- 消息处理 ----------
    def _on_broadcast_received(self, msg):
        """处理 UDP 广播消息（包括 ACK）"""
        if msg.type == MessageType.BROADCAST_ACK.value:
            content = msg.content
            if isinstance(content, dict):
                broadcast_id = content.get("broadcast_id")
                client_id = content.get("client_id")
                client_name = content.get("client_name", client_id)
                if broadcast_id and client_id:
                    logger.debug(f"[管理员窗口] 收到 ACK：广播ID={broadcast_id}，来自={client_name}")
                    self.broadcast_manager.handle_ack(broadcast_id, client_id, client_name)

    def _on_message_received(self, msg):
        """收到消息"""
        logger.debug(f"[管理员窗口] 收到消息：{msg.type}，{msg.sender_id} -> {msg.target_id}")

        if msg.type == MessageType.BROADCAST_ACK.value:
            return

        if msg.type == MessageType.ADMIN_LOG_RESPONSE.value:
            self._on_log_response(msg)
            return

        if not msg.is_for_me(self._my_id) and msg.target_id != "all":
            return

        self.message_store.save_message(msg)

        if msg.sender_id == self._current_target:
            self._load_chat_history(self._current_target)
            self.message_store.mark_as_read(self._my_id, self._current_target)
        elif msg.sender_id != self._my_id and self._current_target is None:
            target = msg.sender_id
            if target != "all" and target != self._my_id:
                client = self.client_mgr.get_client(target)
                if client:
                    for i in range(self.class_list.count()):
                        item = self.class_list.item(i)
                        if item.data(Qt.UserRole) == target:
                            self.class_list.setCurrentRow(i)
                            self._on_class_selected(item)
                            break

        self._refresh_class_list()

    # ---------- 远程日志 ----------
    def _request_remote_log(self):
        """请求远程日志"""
        if not self._current_target:
            logger.warning("[远程日志] 未选择目标班级")
            QMessageBox.warning(self, "提示", "请先在左侧选择一个班级")
            return

        if not self.client_mgr.is_online(self._current_target):
            logger.warning(f"[远程日志] 目标不在线：{self._current_target}")
            QMessageBox.warning(self, "提示", "目标不在线")
            return

        dir_path = QFileDialog.getExistingDirectory(
            self,
            "选择日志保存位置（如U盘）",
            "",
            QFileDialog.ShowDirsOnly
        )
        if not dir_path:
            logger.info("[远程日志] 用户取消了选择，操作中止")
            return

        self._selected_log_dir = dir_path
        logger.info(f"[远程日志] 选择保存目录：{dir_path}")

        import time
        self._log_request_id = f"log_{self._my_id}_{self._current_target}_{int(time.time())}"

        logger.info(f"[远程日志] 请求 {self._current_target} 的日志，请求ID：{self._log_request_id}")

        msg = Message.create(
            MessageType.ADMIN_LOG_REQUEST,
            self._my_id,
            self._my_name,
            self._current_target,
            {
                "request_id": self._log_request_id,
                "request_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            }
        )
        self.network_mgr.send_message(msg)

        self.chat_display.insertHtml(f"""
        <div style="margin: 8px 0; padding: 6px 12px; text-align: center; background: #E8F0FE; border-radius: 6px;">
            <span style="color: #4A6FA5;">📤 已发送日志请求，等待 {self.client_mgr.get_client(self._current_target).name if self._current_target else '目标'} 响应...</span>
        </div>
        """)
        cursor = self.chat_display.textCursor()
        cursor.movePosition(QTextCursor.End)
        self.chat_display.setTextCursor(cursor)

        QMessageBox.information(self, "提示", "日志请求已发送，等待目标响应")

    def _extract_local_log(self):
        """提取本机日志"""
        dir_path = QFileDialog.getExistingDirectory(
            self,
            "选择日志保存位置（如U盘）",
            "",
            QFileDialog.ShowDirsOnly
        )
        if not dir_path:
            logger.info("[本机日志] 用户取消了选择，操作中止")
            return

        logger.info(f"[本机日志] 选择保存目录：{dir_path}")

        class_name = self.client_mgr.get_my_name()
        if not class_name or class_name == "测试班级":
            class_name = socket.gethostname()
            logger.debug(f"[本机日志] 班级名未设置，使用计算机名：{class_name}")

        now_str = datetime.now().strftime("%Y%m%d_%H%M%S")
        folder_name = f"{class_name}_{now_str}"
        save_dir = os.path.join(dir_path, folder_name)
        try:
            os.makedirs(save_dir, exist_ok=True)
            logger.info(f"[本机日志] 创建目录：{save_dir}")
        except Exception as e:
            logger.error(f"[本机日志] 创建目录失败：{e}")
            QMessageBox.critical(self, "错误", f"创建目录失败：{e}")
            return

        log_path = os.path.join(get_data_path(), "logs", "app.log")
        if not os.path.exists(log_path):
            QMessageBox.warning(self, "提示", f"本机日志文件不存在：{log_path}")
            return

        try:
            with open(log_path, 'r', encoding='utf-8') as f:
                lines = f.readlines()
                if len(lines) > 2000:
                    lines = lines[-2000:]
                log_content = ''.join(lines)
        except Exception as e:
            logger.error(f"[本机日志] 读取日志失败：{e}")
            QMessageBox.critical(self, "错误", f"读取日志失败：{e}")
            return

        log_filename = f"app_{now_str}.log"
        save_path = os.path.join(save_dir, log_filename)
        try:
            with open(save_path, 'w', encoding='utf-8') as f:
                f.write(log_content)
            logger.info(f"[本机日志] 日志已保存到：{save_path}")
            QMessageBox.information(self, "成功", f"本机日志已提取到：\n{save_path}")
        except Exception as e:
            logger.error(f"[本机日志] 保存失败：{e}")
            QMessageBox.critical(self, "错误", f"保存日志失败：{e}")

    def _on_log_response(self, msg: Message):
        """处理远程日志响应"""
        content = msg.content
        if not isinstance(content, dict):
            logger.warning(f"[远程日志] 响应内容格式错误：{content}")
            return

        request_id = content.get("request_id")
        request_time = content.get("request_time", "未知")
        download_url = content.get("download_url")
        error = content.get("error")

        if error:
            self.chat_display.insertHtml(f"""
            <div style="margin: 8px 0; padding: 6px 12px; text-align: center; background: #FDEBD0; border-radius: 6px; border-left: 4px solid #E67E22;">
                <span style="color: #E67E22;">⚠️ 日志请求失败：{error}</span>
            </div>
            """)
            return

        if not download_url:
            logger.warning("[远程日志] 响应缺少 download_url")
            return

        logger.info(f"[远程日志] 收到下载地址：{download_url}")

        if not self._selected_log_dir:
            QMessageBox.warning(self, "提示", "未选择保存目录，无法保存日志")
            return

        sender = self.client_mgr.get_client(msg.sender_id)
        sender_name = sender.name if sender else msg.sender_name

        now_str = datetime.now().strftime("%Y%m%d_%H%M%S")
        folder_name = f"{sender_name}_{now_str}"
        save_dir = os.path.join(self._selected_log_dir, folder_name)

        try:
            os.makedirs(save_dir, exist_ok=True)
            logger.info(f"[远程日志] 创建目录：{save_dir}")
        except Exception as e:
            logger.error(f"[远程日志] 创建目录失败：{e}")
            desktop = os.path.expanduser("~/Desktop")
            fallback_dir = os.path.join(desktop, folder_name)
            reply = QMessageBox.question(
                self,
                "目录错误",
                f"所选目录（{save_dir}）无法写入，是否保存到桌面？\n\n{fallback_dir}",
                QMessageBox.Yes | QMessageBox.No
            )
            if reply == QMessageBox.Yes:
                save_dir = fallback_dir
                try:
                    os.makedirs(save_dir, exist_ok=True)
                    logger.info(f"[远程日志] 回退到桌面目录：{save_dir}")
                except Exception as e2:
                    QMessageBox.critical(self, "错误", f"桌面目录也无法创建：{e2}")
                    return
            else:
                return

        self.chat_display.insertHtml(f"""
        <div style="margin: 8px 0; padding: 6px 12px; text-align: center; background: #E8F0FE; border-radius: 6px;">
            <span style="color: #4A6FA5;">📥 正在下载日志到 {save_dir} ...</span>
        </div>
        """)
        QApplication.processEvents()

        try:
            import requests
            resp = requests.get(download_url, timeout=30)
            if resp.status_code != 200:
                raise Exception(f"HTTP {resp.status_code}")

            log_content = resp.text

            log_filename = f"app_{now_str}.log"
            log_path = os.path.join(save_dir, log_filename)
            with open(log_path, 'w', encoding='utf-8') as f:
                f.write(log_content)
            logger.info(f"[远程日志] 日志已保存到：{log_path}")

            self.chat_display.insertHtml(f"""
            <div style="margin: 8px 0; padding: 6px 12px; background: #D5F5E3; border-radius: 6px; border-left: 4px solid #27ae60;">
                <div style="font-weight: bold; color: #27ae60;">✅ 日志已保存</div>
                <div style="color: #333; font-size: 12px;">班级：{sender_name}</div>
                <div style="color: #333; font-size: 12px;">位置：{log_path}</div>
                <div style="color: #999; font-size: 11px;">请求时间：{request_time}</div>
            </div>
            """)

            if hasattr(self, '_log_request_id') and self._log_request_id == request_id:
                self._log_request_id = None
                logger.info(f"[远程日志] 请求 {request_id} 完成")

        except Exception as e:
            logger.error(f"[远程日志] 下载或保存失败：{e}", exc_info=True)
            self.chat_display.insertHtml(f"""
            <div style="margin: 8px 0; padding: 6px 12px; text-align: center; background: #FADBD8; border-radius: 6px; border-left: 4px solid #E74C3C;">
                <span style="color: #E74C3C;">❌ 日志处理失败：{str(e)}</span>
            </div>
            """)

        cursor = self.chat_display.textCursor()
        cursor.movePosition(QTextCursor.End)
        self.chat_display.setTextCursor(cursor)

        self._selected_log_dir = None

    def _send_message(self):
        """发送消息"""
        if not self._current_target:
            QMessageBox.warning(self, "提示", "请先在左侧选择一个班级")
            return

        content = self.msg_input.toPlainText().strip()
        if not content:
            return

        msg = Message.create(MessageType.MESSAGE, self._my_id, self._my_name, self._current_target, content)
        self.network_mgr.send_message(msg)
        self.message_store.save_message(msg)
        self._load_chat_history(self._current_target)
        self.msg_input.clear()

    # ---------- 广播 ----------
    def _send_broadcast(self):
        """发送广播"""
        content = self.msg_input.toPlainText().strip()
        if not content:
            QMessageBox.warning(self, "提示", "请输入广播内容")
            return

        if QMessageBox.question(self, "确认", f"确定广播？\n\n{content}", QMessageBox.Yes | QMessageBox.No) == QMessageBox.Yes:
            self.broadcast_manager.send_broadcast(content, self._my_id, self._my_name)
            self.msg_input.clear()
            QMessageBox.information(self, "成功", "广播已发送，等待班级确认")

    def _on_broadcast_status_updated(self, status):
        """广播状态更新"""
        self.status_bar.update_broadcast_status(status)

    # ---------- 更新（核心重写） ----------
    def _upload_new_version(self):
        """上传新版本（全量 ZIP + 版本号输入）"""
        # 1. 选择 ZIP 文件
        zip_path, _ = QFileDialog.getOpenFileName(
            self,
            "选择打包好的 main.dist ZIP 文件",
            "",
            "ZIP Files (*.zip);;All Files (*)"
        )
        if not zip_path:
            return

        # 2. 校验是否为合法 ZIP
        if not zipfile.is_zipfile(zip_path):
            QMessageBox.critical(self, "错误", "选中的文件不是有效的 ZIP 文件")
            return

        # 3. 获取版本号
        version, ok = QInputDialog.getText(
            self,
            "输入版本号",
            "请输入新版本号（例如：1.2.3）：",
            text=datetime.now().strftime("%Y%m%d")
        )
        if not ok or not version.strip():
            return
        version = version.strip()

        # 4. 计算 SHA-256 和大小
        progress = QProgressDialog("正在计算文件哈希...", "取消", 0, 0, self)
        progress.setWindowModality(Qt.WindowModal)
        progress.show()
        QApplication.processEvents()

        try:
            sha256 = hashlib.sha256()
            file_size = os.path.getsize(zip_path)
            with open(zip_path, 'rb') as f:
                while True:
                    chunk = f.read(8192)
                    if not chunk:
                        break
                    sha256.update(chunk)
            hash_hex = sha256.hexdigest()
            progress.close()
        except Exception as e:
            progress.close()
            logger.error(f"计算哈希失败：{e}", exc_info=True)
            QMessageBox.critical(self, "错误", f"计算文件哈希失败：{e}")
            return

        # 5. 复制 ZIP 到 update 目录
        update_dir = os.path.join(get_data_path(), "update")
        os.makedirs(update_dir, exist_ok=True)
        zip_name = f"update_v{version}.zip"
        target_zip = os.path.join(update_dir, zip_name)

        # 如果文件已存在，询问覆盖
        if os.path.exists(target_zip):
            reply = QMessageBox.question(
                self,
                "文件已存在",
                f"文件 {zip_name} 已存在，是否覆盖？",
                QMessageBox.Yes | QMessageBox.No
            )
            if reply != QMessageBox.Yes:
                return

        try:
            import shutil
            # 原子复制：先写 .part，校验大小/哈希后再 replace，
            # 避免"ZIP 还没复制完，广播已经让客户端来下载"（旧版的经典半包问题）
            tmp_zip = target_zip + ".part"
            if os.path.exists(tmp_zip):
                os.remove(tmp_zip)
            shutil.copy2(zip_path, tmp_zip)
            copied_size = os.path.getsize(tmp_zip)
            if copied_size != file_size:
                os.remove(tmp_zip)
                raise IOError(f"复制后大小不一致：{copied_size} != {file_size}")
            if self._sha256_file(tmp_zip) != hash_hex:
                os.remove(tmp_zip)
                raise IOError("复制后哈希不一致（可能被安全软件改写）")
            os.replace(tmp_zip, target_zip)
            logger.info(f"已复制更新包到：{target_zip}（{copied_size} 字节，哈希校验通过）")
        except Exception as e:
            logger.error(f"复制文件失败：{e}", exc_info=True)
            QMessageBox.critical(self, "错误", f"复制文件失败：{e}")
            return

        # 6. 生成 meta.json
        meta = {
            "version": version,
            "zip_name": zip_name,
            "sha256": hash_hex,
            "size": file_size,
            "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        }
        meta_path = os.path.join(update_dir, "meta.json")
        try:
            # meta.json 最后写，且原子替换：它出现就代表"包已就绪"
            meta_tmp = meta_path + ".tmp"
            with open(meta_tmp, 'w', encoding='utf-8') as f:
                json.dump(meta, f, ensure_ascii=False, indent=2)
                f.flush()
                os.fsync(f.fileno())
            os.replace(meta_tmp, meta_path)
            logger.info(f"元数据已保存：{meta_path}")
        except Exception as e:
            logger.error(f"保存元数据失败：{e}", exc_info=True)
            QMessageBox.critical(self, "错误", f"保存元数据失败：{e}")
            return

        # 7. 启动文件服务器并**自检**：不自检就广播，等于把客户端引到一个打不开的地址
        if not self.network_mgr.ensure_file_server():
            QMessageBox.warning(
                self, "文件服务未就绪",
                "更新包已保存，但文件服务（12347 端口）未能正常提供下载。\n\n"
                "请检查：端口是否被占用、Windows 防火墙是否拦截。\n"
                "修好后可再次点击「推送更新」。"
            )
            logger.error("[上传] 文件服务自检失败，未广播更新")
            return

        # 8. 启用推送按钮
        self.btn_push_update.setEnabled(True)

        # 10. 反馈
        QMessageBox.information(
            self,
            "上传成功",
            f"新版本已上传！\n版本：{version}\n哈希：{hash_hex[:16]}...\n文件大小：{file_size/1024:.1f} KB"
        )

        # 11. 强制广播一次，让客户端立即感知（此时文件服务已自检通过）
        try:
            self._broadcast_server.send_admin_status_now("上传新版本")
            logger.info("已强制发送管理员状态广播（含更新信息）")
        except Exception as e:
            logger.warning(f"强制广播失败：{e}")

    @staticmethod
    def _sha256_file(path: str) -> str:
        sha256 = hashlib.sha256()
        with open(path, 'rb') as f:
            for chunk in iter(lambda: f.read(1024 * 1024), b''):
                sha256.update(chunk)
        return sha256.hexdigest()

    def _push_update(self):
        """推送更新通知 - 先确认服务端真的可下载，再广播"""
        meta_path = os.path.join(get_data_path(), "update", "meta.json")
        if not os.path.exists(meta_path):
            QMessageBox.warning(self, "提示", "未找到更新包，请先上传新版本")
            return

        try:
            with open(meta_path, 'r', encoding='utf-8') as f:
                meta = json.load(f)
            zip_path = os.path.join(get_data_path(), "update", meta.get("zip_name", ""))
            if not meta.get("zip_name") or not os.path.isfile(zip_path):
                QMessageBox.warning(self, "提示", "更新包文件不存在，请重新上传新版本")
                return

            if not self.network_mgr.ensure_file_server():
                QMessageBox.critical(
                    self, "推送失败",
                    "文件服务（12347 端口）不可用，客户端无法下载更新包。\n\n"
                    "请检查端口占用与防火墙后重试。"
                )
                return

            self._broadcast_server.send_admin_status_now("手动推送更新")
            QMessageBox.information(
                self, "推送成功",
                f"已广播版本 {meta.get('version')} 的更新通知。\n"
                "在线客户端会在 5 秒内开始下载，支持断点续传。"
            )
            logger.info(f"管理员手动推送更新广播：{meta.get('version')}")
        except Exception as e:
            logger.error(f"推送更新失败：{e}", exc_info=True)
            QMessageBox.critical(self, "错误", f"推送更新失败：{e}")

    # ---------- 【7.1 新增】优化的 IP 获取 ----------
    def _get_local_ip_optimized(self) -> str:
        """
        【7.1 优化】获取本机稳定的局域网 IP
        优先使用 BroadcastServer.get_local_ip()
        """
        try:
            from network.broadcast_server import BroadcastServer
            bs = BroadcastServer()
            ip = bs.get_local_ip()
            if ip and ip != "127.0.0.1":
                logger.debug(f"[IP获取] 从 BroadcastServer 获取：{ip}")
                return ip
        except Exception as e:
            logger.debug(f"[IP获取] BroadcastServer 方法失败：{e}")

        # 备用方法：主机名
        try:
            hostname = socket.gethostname()
            ip = socket.gethostbyname(hostname)
            if ip and ip != "127.0.0.1":
                logger.debug(f"[IP获取] 从主机名获取：{ip}")
                return ip
        except Exception:
            pass

        # 最终备用：连接外部地址
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
            s.close()
            if ip and ip != "127.0.0.1":
                logger.debug(f"[IP获取] 从外部连接获取：{ip}")
                return ip
        except Exception:
            pass

        return "127.0.0.1"

    # ---------- 管理员设置 ----------
    def _update_admin_ui_state(self):
        """更新管理员按钮状态"""
        manual = self.config_mgr.get_manual_admin()
        is_set = manual.get("is_set", False)

        if is_set and manual.get("admin_id") == self._my_id:
            self.btn_set_admin.setVisible(False)
            self.btn_unset_admin.setVisible(True)
            self.btn_unset_admin.setText("❌ 取消管理员（当前在职）")
        else:
            self.btn_set_admin.setVisible(True)
            self.btn_unset_admin.setVisible(False)
            if is_set and manual.get("admin_id") != self._my_id:
                self.btn_set_admin.setEnabled(False)
                self.btn_set_admin.setText(f"🔒 管理员已设在 {manual.get('admin_id')}")
            else:
                self.btn_set_admin.setEnabled(True)
                self.btn_set_admin.setText("🔑 设置本机为管理员")

    def _on_set_admin_clicked(self):
        """设置本机为管理员"""
        if not self.admin_auth.is_admin_mode:
            QMessageBox.warning(self, "提示", "请插入管理员U盘")
            return

        manual = self.config_mgr.get_manual_admin()
        if manual.get("is_set"):
            admin_id = manual.get("admin_id")
            if admin_id != self._my_id:
                QMessageBox.warning(self, "提示", f"当前管理员已设在 {admin_id}，请先到该电脑取消")
                return

        reply = QMessageBox.question(
            self,
            "确认设置",
            "⚠️ 确认将本机设为唯一管理员？\n\n此操作将全网同步，确定执行吗？",
            QMessageBox.Yes | QMessageBox.No
        )
        if reply != QMessageBox.Yes:
            return

        try:
            local_ip = self._get_local_ip_optimized()
            self.config_mgr.set_manual_admin(self._my_id, local_ip)
            self.client_mgr.set_primary_admin(self._my_id, local_ip)

            confirm_content = {
                "admin_id": self._my_id,
                "admin_ip": local_ip,
                "config_version": self.config_mgr.get_config_version()
            }
            msg = Message.create(MessageType.ADMIN_SET_CONFIRM, self._my_id, self._my_name, "all", confirm_content)
            self.network_mgr.send_message(msg)

            self._update_admin_ui_state()
            self.status_bar.update_config_version(self.config_mgr.get_config_version())
            QMessageBox.information(self, "成功", "本机已设置为唯一管理员")

        except Exception as e:
            logger.error(f"设置管理员失败：{e}", exc_info=True)
            QMessageBox.critical(self, "错误", f"设置失败：{e}")

    def _on_unset_admin_clicked(self):
        """取消管理员"""
        manual = self.config_mgr.get_manual_admin()
        if not manual.get("is_set") or manual.get("admin_id") != self._my_id:
            QMessageBox.warning(self, "提示", "本机不是管理员，无需取消")
            return

        reply = QMessageBox.question(
            self,
            "确认取消",
            "⚠️ 确认取消本机管理员身份？\n\n此操作将全网同步",
            QMessageBox.Yes | QMessageBox.No
        )
        if reply != QMessageBox.Yes:
            return

        try:
            self.config_mgr.clear_manual_admin()
            self.client_mgr.clear_primary_admin()

            msg = Message.create(MessageType.ADMIN_UNSET, self._my_id, self._my_name, "all", {})
            self.network_mgr.send_message(msg)

            self._update_admin_ui_state()
            self.status_bar.update_config_version(self.config_mgr.get_config_version())
            QMessageBox.information(self, "成功", "管理员身份已取消")

        except Exception as e:
            logger.error(f"取消管理员失败：{e}", exc_info=True)
            QMessageBox.critical(self, "错误", f"取消失败：{e}")

    # ---------- 窗口生命周期 ----------
    def _on_admin_deactivated(self):
        """U盘拔出，关闭窗口"""
        logger.info("管理员U盘已拔出，关闭管理员窗口")
        self.close()

    def showEvent(self, event):
        super().showEvent(event)
        logger.info("AdminWindow showEvent 触发，窗口已显示")

    def closeEvent(self, event):
        """关闭事件：U盘未拔出时禁止关闭"""
        if self.admin_auth.is_admin_mode:
            QMessageBox.warning(
                self,
                "提示",
                "管理员U盘未拔出，无法关闭窗口\n请先拔出U盘后再试"
            )
            event.ignore()
            return

        if hasattr(self, '_refresh_timer'):
            self._refresh_timer.stop()

        try:
            app = QApplication.instance()
            if app and hasattr(app, '_admin_window'):
                app._admin_window = None
        except Exception:
            pass

        self.window_closed.emit()
        event.accept()