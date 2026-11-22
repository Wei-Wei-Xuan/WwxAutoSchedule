"""
ui/dialogs/switch_weekday_dialog.py
切换星期对话框 - 选择周几，仅切换显示不修改数据
增加日志记录
"""
from PyQt5.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QComboBox, QMessageBox
)
from PyQt5.QtCore import Qt

from utils.logger import get_logger

logger = get_logger(__name__)


class SwitchWeekdayDialog(QDialog):
    """切换星期对话框：选择周几，仅切换显示，不修改数据"""

    def __init__(self, current_weekday: int, parent=None):
        super().__init__(parent)
        self.logger = logger
        self.selected_weekday = current_weekday

        self.setWindowTitle("切换课表")
        self.setModal(True)
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Dialog)
        self.setFixedSize(380, 200)
        self.setStyleSheet("""
            QDialog {
                background-color: #f5f7fa;
                border-radius: 10px;
            }
            QLabel {
                font-size: 14px;
                color: #2c3e50;
            }
            QComboBox {
                font-size: 14px;
                padding: 6px;
                border-radius: 4px;
                border: 1px solid #bcc3cd;
                min-height: 30px;
            }
            QPushButton {
                background-color: #4a90d9;
                color: white;
                border: none;
                border-radius: 4px;
                padding: 8px 20px;
                font-size: 14px;
                min-width: 60px;
            }
            QPushButton:hover {
                background-color: #357abd;
            }
            QPushButton:last-child {
                background-color: #95a5a6;
            }
            QPushButton:last-child:hover {
                background-color: #7f8c8d;
            }
        """)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(25, 25, 25, 25)
        layout.setSpacing(15)

        title = QLabel("📅 切换课表")
        title.setStyleSheet("font-size: 18px; font-weight: bold; color: #2c3e50;")
        layout.addWidget(title)

        hint = QLabel("选择要查看的星期，课表将切换显示（不修改数据）")
        hint.setStyleSheet("color: #666; font-size: 12px;")
        layout.addWidget(hint)

        row = QHBoxLayout()
        row.addWidget(QLabel("选择星期："))
        self.weekday_combo = QComboBox()
        weekdays = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]
        self.weekday_combo.addItems(weekdays)
        self.weekday_combo.setCurrentIndex(current_weekday - 1)
        row.addWidget(self.weekday_combo)
        row.addStretch()
        layout.addLayout(row)

        btn_layout = QHBoxLayout()
        btn_ok = QPushButton("确认切换")
        btn_cancel = QPushButton("取消")
        btn_layout.addStretch()
        btn_layout.addWidget(btn_ok)
        btn_layout.addWidget(btn_cancel)
        layout.addLayout(btn_layout)

        btn_ok.clicked.connect(self._on_ok)
        btn_cancel.clicked.connect(self.reject)

    def _on_ok(self):
        self.selected_weekday = self.weekday_combo.currentIndex() + 1
        logger.info(f"切换星期对话框选择：{self.selected_weekday}")
        self.accept()

    def get_selected_weekday(self) -> int:
        return self.selected_weekday