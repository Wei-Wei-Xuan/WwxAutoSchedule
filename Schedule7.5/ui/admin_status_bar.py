"""
ui/admin_status_bar.py - 管理员窗口顶部状态栏

职责：
- 显示广播确认进度
- 显示在线客户端统计
- 显示配置版本号
"""

from PyQt5.QtWidgets import QWidget, QHBoxLayout, QLabel
from PyQt5.QtCore import Qt


class AdminStatusBar(QWidget):
    """管理员窗口顶部状态栏"""

    def __init__(self, parent=None):
        super().__init__(parent)

        self._layout = QHBoxLayout(self)
        self._layout.setContentsMargins(10, 5, 10, 5)

        self.broadcast_status_label = QLabel()
        self.broadcast_status_label.setStyleSheet("color: #333; font-size: 12px;")
        self.broadcast_status_label.setWordWrap(True)

        self.client_count_label = QLabel()
        self.client_count_label.setStyleSheet("color: #666; font-size: 12px;")
        self.client_count_label.setAlignment(Qt.AlignRight)

        self.version_label = QLabel()
        self.version_label.setStyleSheet("color: #999; font-size: 11px;")
        self.version_label.setAlignment(Qt.AlignRight)

        self._layout.addWidget(self.broadcast_status_label)
        self._layout.addStretch()
        self._layout.addWidget(self.client_count_label)
        self._layout.addWidget(self.version_label)

        self.setStyleSheet("background-color: #f0f4f8; border-bottom: 1px solid #dce1e8;")
        self.clear_broadcast_status()

    def update_broadcast_status(self, status: dict):
        """更新广播确认状态"""
        if not status:
            self.clear_broadcast_status()
            return

        total = status.get("total", 0)
        received = status.get("received", 0)
        pending = status.get("pending", [])
        content = status.get("content", "")
        broadcast_id = status.get("broadcast_id", "")

        if total == 0:
            self.broadcast_status_label.setText("📢 无待确认广播")
            return

        if received == total:
            self.broadcast_status_label.setText(f"📢 广播 #{broadcast_id} 已全部确认 ✅")
        else:
            pending_text = ", ".join(pending) if pending else "无"
            self.broadcast_status_label.setText(
                f"📢 广播 #{broadcast_id} | 已收到: {received}/{total} | 等待: {pending_text}"
            )

    def update_client_count(self, total: int, online: int):
        """更新在线客户端统计"""
        self.client_count_label.setText(f"在线: {online}/{total} 班级")

    def update_config_version(self, version: int):
        """更新配置版本号"""
        self.version_label.setText(f"配置版本: v{version}")

    def clear_broadcast_status(self):
        """清空广播状态显示"""
        self.broadcast_status_label.setText("📢 暂无广播")