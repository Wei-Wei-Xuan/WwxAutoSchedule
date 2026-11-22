"""
ui/shutdown_dialog.py
自动关机倒计时确认对话框
增加日志记录
"""
import sys
from PyQt5.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QComboBox, QMessageBox, QApplication
)
from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtGui import QFont

from utils.logger import get_logger

logger = get_logger(__name__)


class ShutdownDialog(QDialog):
    """关机倒计时确认对话框 - 30秒倒计时，用户可选择操作"""

    def __init__(self, current_time_minutes: int, parent=None):
        super().__init__(parent)
        self.logger = logger
        self.current_time_minutes = current_time_minutes
        self.countdown = 30
        self.user_choice = None
        self.postpone_minutes = 10
        self._choice_made = False

        self.setWindowTitle("自动关机提醒")
        self.setModal(True)
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Dialog | Qt.WindowStaysOnTopHint)
        self.setMinimumSize(450, 250)

        self._init_ui()
        self._start_countdown()
        logger.info(f"关机对话框已打开，当前时间：{current_time_minutes//60:02d}:{current_time_minutes%60:02d}")

    def _init_ui(self):
        layout = QVBoxLayout(self)
        layout.setSpacing(15)
        layout.setContentsMargins(30, 30, 30, 30)

        title = QLabel("⚠️ 自动关机提醒")
        title.setAlignment(Qt.AlignCenter)
        title.setStyleSheet("font-size: 22px; font-weight: bold; color: #E74C3C;")
        layout.addWidget(title)

        time_str = f"{self.current_time_minutes // 60:02d}:{self.current_time_minutes % 60:02d}"
        info_label = QLabel(f"当前时间 {time_str} 已进入关机时段")
        info_label.setAlignment(Qt.AlignCenter)
        info_label.setStyleSheet("font-size: 14px; color: #555;")
        layout.addWidget(info_label)

        self.countdown_label = QLabel(f"系统将在 {self.countdown} 秒后自动关机")
        self.countdown_label.setAlignment(Qt.AlignCenter)
        self.countdown_label.setStyleSheet("font-size: 20px; font-weight: bold; color: #2C3E50; padding: 10px;")
        layout.addWidget(self.countdown_label)

        btn_layout = QHBoxLayout()
        btn_layout.setSpacing(10)

        self.btn_immediate = QPushButton("立即关机")
        self.btn_immediate.setStyleSheet("""
            QPushButton {
                background-color: #E74C3C;
                color: white;
                border: none;
                border-radius: 6px;
                padding: 10px 20px;
                font-size: 14px;
                font-weight: bold;
            }
            QPushButton:hover { background-color: #C0392B; }
        """)
        self.btn_immediate.clicked.connect(lambda: self._make_choice('immediate'))
        btn_layout.addWidget(self.btn_immediate)

        postpone_layout = QHBoxLayout()
        postpone_layout.setSpacing(5)

        self.btn_postpone = QPushButton("推迟")
        self.btn_postpone.setStyleSheet("""
            QPushButton {
                background-color: #F39C12;
                color: white;
                border: none;
                border-radius: 6px;
                padding: 10px 15px;
                font-size: 14px;
                font-weight: bold;
            }
            QPushButton:hover { background-color: #E67E22; }
        """)
        self.btn_postpone.clicked.connect(self._on_postpone_clicked)
        postpone_layout.addWidget(self.btn_postpone)

        self.postpone_combo = QComboBox()
        self.postpone_combo.addItems(["10 分钟", "15 分钟"])
        self.postpone_combo.setFixedWidth(90)
        self.postpone_combo.setStyleSheet("""
            QComboBox {
                border: 1px solid #BDC3C7;
                border-radius: 4px;
                padding: 8px;
                font-size: 13px;
                background-color: white;
            }
        """)
        postpone_layout.addWidget(self.postpone_combo)

        btn_layout.addLayout(postpone_layout)

        self.btn_cancel = QPushButton("取消本次关机")
        self.btn_cancel.setStyleSheet("""
            QPushButton {
                background-color: #95A5A6;
                color: white;
                border: none;
                border-radius: 6px;
                padding: 10px 15px;
                font-size: 14px;
                font-weight: bold;
            }
            QPushButton:hover { background-color: #7F8C8D; }
        """)
        self.btn_cancel.clicked.connect(self._on_cancel_clicked)
        btn_layout.addWidget(self.btn_cancel)

        layout.addLayout(btn_layout)

        hint = QLabel("倒计时结束后未操作将自动关机")
        hint.setAlignment(Qt.AlignCenter)
        hint.setStyleSheet("color: #888; font-size: 11px;")
        layout.addWidget(hint)

    def _start_countdown(self):
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._on_countdown_tick)
        self.timer.start(1000)

    def _on_countdown_tick(self):
        self.countdown -= 1
        self.countdown_label.setText(f"系统将在 {self.countdown} 秒后自动关机")

        if self.countdown <= 0:
            self.timer.stop()
            if not self._choice_made:
                self._make_choice('immediate')

    def _make_choice(self, choice: str):
        if self._choice_made:
            return
        self._choice_made = True
        self.user_choice = choice

        if choice == 'postpone':
            idx = self.postpone_combo.currentIndex()
            self.postpone_minutes = 10 if idx == 0 else 15
            logger.info(f"用户选择推迟关机 {self.postpone_minutes} 分钟")

        self.timer.stop()
        self.accept()

    def _on_postpone_clicked(self):
        self._make_choice('postpone')

    def _on_cancel_clicked(self):
        reply = QMessageBox.question(
            self,
            "确认取消",
            "确定要取消本次自动关机吗？\n今天将不再提醒。",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No
        )
        if reply == QMessageBox.Yes:
            logger.info("用户取消本次关机")
            self._make_choice('cancel')

    def get_choice(self):
        return self.user_choice

    def get_postpone_minutes(self):
        return self.postpone_minutes

    def closeEvent(self, event):
        if not self._choice_made:
            logger.info("用户关闭对话框，视为取消关机")
            self._make_choice('cancel')
        event.accept()