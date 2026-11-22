"""
ui/dialogs/tomorrow_schedule_dialog.py
明日课表对话框 - 显示明日课程 + 10秒倒计时自动返回
增加日志记录
"""
from datetime import datetime
from PyQt5.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton
)
from PyQt5.QtCore import Qt, QTimer

from utils.logger import get_logger

logger = get_logger(__name__)


class TomorrowScheduleDialog(QDialog):
    """明日课表对话框：显示明日课程 + 10秒倒计时"""

    def __init__(self, current_weekday: int, class_dir: dict, class_dir_even: dict,
                 is_even_week: bool, parent=None):
        super().__init__(parent)
        self.logger = logger
        self.current_weekday = current_weekday
        self.class_dir = class_dir
        self.class_dir_even = class_dir_even
        self.is_even_week = is_even_week

        self.tomorrow_weekday = current_weekday + 1
        if self.tomorrow_weekday > 7:
            self.tomorrow_weekday = 1

        self.remaining = 10
        self.timer = None

        self.setWindowTitle("📅 明日课表")
        self.setModal(True)
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Dialog)
        self.setFixedSize(400, 480)
        self.setStyleSheet("""
            QDialog {
                background-color: #f5f7fa;
                border-radius: 10px;
            }
            QLabel {
                font-size: 14px;
                color: #2c3e50;
            }
            QPushButton {
                background-color: #4a90d9;
                color: white;
                border: none;
                border-radius: 4px;
                padding: 8px 20px;
                font-size: 14px;
            }
            QPushButton:hover {
                background-color: #357abd;
            }
        """)

        self._init_ui()
        self._start_countdown()
        logger.info(f"明日课表对话框已打开，明日星期：{self.tomorrow_weekday}")

    def _init_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(25, 25, 25, 25)
        layout.setSpacing(15)

        weekdays = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]
        title = QLabel(f"📅 {weekdays[self.tomorrow_weekday - 1]} 的课程")
        title.setStyleSheet("font-size: 20px; font-weight: bold; color: #2c3e50;")
        layout.addWidget(title)

        active_dir = self.class_dir_even if self.is_even_week else self.class_dir
        class_list = active_dir.get(self.tomorrow_weekday, [])
        if not class_list and self.is_even_week:
            class_list = self.class_dir.get(self.tomorrow_weekday, [])
        courses = [c for c in class_list if c not in ["上午", "下午", ""]]

        if courses:
            course_text = "\n".join([f"  • {c}" for c in courses])
            course_label = QLabel(course_text)
            course_label.setStyleSheet(
                "font-size: 16px; padding: 15px; background: white; border-radius: 6px;"
            )
            course_label.setAlignment(Qt.AlignCenter)
            layout.addWidget(course_label)
        else:
            empty_label = QLabel("明天没有课程 🎉")
            empty_label.setStyleSheet("font-size: 18px; color: #888; padding: 20px;")
            empty_label.setAlignment(Qt.AlignCenter)
            layout.addWidget(empty_label)

        self.countdown_label = QLabel("⏱ 10 秒后自动返回今日课表")
        self.countdown_label.setStyleSheet("font-size: 14px; color: #e67e22;")
        self.countdown_label.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.countdown_label)

        btn_layout = QHBoxLayout()
        btn_back = QPushButton("立即返回")
        btn_back.clicked.connect(self._on_back)
        btn_layout.addStretch()
        btn_layout.addWidget(btn_back)
        layout.addLayout(btn_layout)

    def _start_countdown(self):
        self.remaining = 10
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._update_countdown)
        self.timer.start(1000)

    def _update_countdown(self):
        self.remaining -= 1
        if self.remaining <= 0:
            self.timer.stop()
            self.countdown_label.setText("⏱ 时间到，返回今日课表")
            self.accept()
        else:
            self.countdown_label.setText(f"⏱ {self.remaining} 秒后自动返回今日课表")

    def _on_back(self):
        if self.timer:
            self.timer.stop()
        self.accept()

    def closeEvent(self, event):
        if self.timer:
            self.timer.stop()
        event.accept()