"""
ui/countdown.py - 倒计时工具窗口
支持日历选择日期，美化界面
增加日志记录
"""
import os
import json
from datetime import datetime, timedelta

from PyQt5.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QScrollArea, QWidget, QInputDialog, QMessageBox, QDesktopWidget,
    QLineEdit, QCalendarWidget, QFrame
)
from PyQt5.QtCore import Qt, QDate
from PyQt5.QtGui import QFont, QIcon

from ui.base_window import BaseWindow
from utils.file_utils import get_data_path, safe_read_json, safe_write_json
from utils.logger import get_logger

logger = get_logger(__name__)


class CountdownWindow(QDialog, BaseWindow):
    """倒计时工具窗口"""

    DATA_FILE = "countdown_data.json"

    def __init__(self, parent=None):
        super().__init__(parent)
        self.logger = logger
        self.countdowns = self._load_data()
        self._init_ui()
        self._refresh_list()
        logger.info("倒计时工具窗口已打开")

    def _load_data(self):
        path = get_data_path(self.DATA_FILE)
        return safe_read_json(path, default=[])

    def _save_data(self):
        path = get_data_path(self.DATA_FILE)
        safe_write_json(path, self.countdowns)

    def _init_ui(self):
        self.setWindowTitle('⏰ 倒计时工具')
        self.setWindowIcon(QIcon(self._get_resource_path('icon.ico')))
        self.setModal(True)
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Dialog | Qt.WindowMinMaxButtonsHint)

        screen_rect = QDesktopWidget().availableGeometry()
        self.resize(int(screen_rect.width() * 0.4), int(screen_rect.height() * 0.55))

        self.setStyleSheet("""
            QDialog {
                background-color: #f5f7fa;
                border-radius: 12px;
            }
            QLabel {
                color: #2c3e50;
            }
            QPushButton {
                background-color: #4a90d9;
                color: white;
                border: none;
                border-radius: 6px;
                padding: 8px 16px;
                font-size: 14px;
                font-weight: bold;
            }
            QPushButton:hover {
                background-color: #357abd;
            }
            QPushButton#add_btn {
                background-color: #27ae60;
            }
            QPushButton#add_btn:hover {
                background-color: #1e8449;
            }
            QPushButton#close_btn {
                background-color: #95a5a6;
            }
            QPushButton#close_btn:hover {
                background-color: #7f8c8d;
            }
            QFrame#card {
                background-color: white;
                border-radius: 8px;
                border: 1px solid #dce1e8;
            }
            QScrollArea {
                border: none;
                background: transparent;
            }
            QScrollBar:vertical {
                width: 10px;
                background: #e0e4e8;
                border-radius: 5px;
            }
            QScrollBar::handle:vertical {
                background: #4a90d9;
                border-radius: 5px;
                min-height: 30px;
            }
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
                height: 0;
            }
        """)

        # 标题栏
        self.title_bar = QWidget()
        self.title_bar.setFixedHeight(40)
        self.title_bar.setStyleSheet("background: #4a90d9; border-radius: 12px 12px 0 0;")
        self.title_layout = QHBoxLayout(self.title_bar)
        self.title_layout.setContentsMargins(15, 0, 15, 0)

        self.title_label = QLabel("⏰ 倒计时工具")
        self.title_label.setFont(QFont("Microsoft YaHei", 14, QFont.Bold))
        self.title_label.setStyleSheet("color: white;")
        self.title_layout.addWidget(self.title_label)
        self.title_layout.addStretch()

        self.close_title_btn = QPushButton("✕")
        self.close_title_btn.setFixedSize(30, 30)
        self.close_title_btn.setStyleSheet("""
            QPushButton {
                background-color: rgba(255,255,255,0.2);
                color: white;
                border: none;
                border-radius: 4px;
                font-size: 16px;
            }
            QPushButton:hover {
                background-color: rgba(255,255,255,0.4);
            }
        """)
        self.close_title_btn.clicked.connect(self.reject)
        self.title_layout.addWidget(self.close_title_btn)

        # 主布局
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(0, 0, 0, 10)
        main_layout.setSpacing(10)
        main_layout.addWidget(self.title_bar)

        # 滚动区域
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QScrollArea.NoFrame)

        self.scroll_content = QWidget()
        self.scroll_layout = QVBoxLayout(self.scroll_content)
        self.scroll_layout.setContentsMargins(10, 10, 10, 10)
        self.scroll_layout.setSpacing(10)
        self.scroll_layout.addStretch()

        self.scroll.setWidget(self.scroll_content)
        main_layout.addWidget(self.scroll, stretch=1)

        # 底部按钮
        bottom_layout = QHBoxLayout()
        self.add_btn = QPushButton("➕ 添加倒计时")
        self.add_btn.setObjectName("add_btn")
        self.add_btn.clicked.connect(self._add_countdown)
        bottom_layout.addWidget(self.add_btn)

        self.close_btn = QPushButton("关闭")
        self.close_btn.setObjectName("close_btn")
        self.close_btn.clicked.connect(self.reject)
        bottom_layout.addWidget(self.close_btn)

        main_layout.addLayout(bottom_layout)

        # 拖动
        self.drag_pos = None
        self.title_bar.mousePressEvent = self._on_title_bar_press
        self.title_bar.mouseMoveEvent = self._on_title_bar_move

    def _on_title_bar_press(self, event):
        if event.button() == Qt.LeftButton:
            self.drag_pos = event.globalPos() - self.frameGeometry().topLeft()
            event.accept()

    def _on_title_bar_move(self, event):
        if event.buttons() == Qt.LeftButton and self.drag_pos is not None:
            self.move(event.globalPos() - self.drag_pos)
            event.accept()

    def _refresh_list(self):
        try:
            while self.scroll_layout.count() > 1:
                item = self.scroll_layout.takeAt(0)
                if item.widget():
                    item.widget().deleteLater()

            if not self.countdowns:
                empty_label = QLabel("还没有倒计时目标，点击下方按钮添加一个！")
                empty_label.setAlignment(Qt.AlignCenter)
                empty_label.setFont(QFont("Microsoft YaHei", 14))
                empty_label.setStyleSheet("color: #999; padding: 30px 0;")
                self.scroll_layout.insertWidget(0, empty_label)
                return

            for i, item in enumerate(self.countdowns):
                self.scroll_layout.insertWidget(i, self._create_card(item, i))
        except Exception as e:
            logger.error(f"刷新倒计时列表失败: {e}", exc_info=True)

    def _create_card(self, item, index):
        try:
            name = item.get("name", "未命名")
            date_str = item.get("date", "")
            try:
                target_date = datetime.strptime(date_str, "%Y-%m-%d").date()
                today = datetime.now().date()
                delta = (target_date - today).days
            except Exception:
                delta = None

            if delta is None:
                days_text = "日期格式错误"
                color = "#e74c3c"
            elif delta < 0:
                days_text = f"已过 {-delta} 天"
                color = "#95a5a6"
            elif delta == 0:
                days_text = "就是今天！🎉"
                color = "#e67e22"
            elif delta == 1:
                days_text = "还剩 1 天"
                color = "#27ae60"
            else:
                days_text = f"还剩 {delta} 天"
                color = "#27ae60"

            card = QFrame()
            card.setObjectName("card")
            card_layout = QHBoxLayout(card)
            card_layout.setContentsMargins(15, 12, 15, 12)
            card_layout.setSpacing(10)

            info_layout = QVBoxLayout()
            info_layout.setSpacing(4)

            name_label = QLabel(name)
            name_label.setFont(QFont("Microsoft YaHei", 16, QFont.Bold))
            name_label.setStyleSheet("color: #2c3e50;")
            info_layout.addWidget(name_label)

            date_label = QLabel(f"目标日期：{date_str}")
            date_label.setFont(QFont("Microsoft YaHei", 11))
            date_label.setStyleSheet("color: #7f8c8d;")
            info_layout.addWidget(date_label)

            days_label = QLabel(days_text)
            days_label.setFont(QFont("Microsoft YaHei", 14, QFont.Bold))
            days_label.setStyleSheet(f"color: {color};")
            info_layout.addWidget(days_label)

            card_layout.addLayout(info_layout, stretch=1)

            del_btn = QPushButton("✕")
            del_btn.setFixedSize(30, 30)
            del_btn.setStyleSheet("""
                QPushButton {
                    background-color: #e74c3c;
                    color: white;
                    border: none;
                    border-radius: 15px;
                    font-size: 14px;
                    font-weight: bold;
                }
                QPushButton:hover {
                    background-color: #c0392b;
                }
            """)
            del_btn.clicked.connect(lambda checked, idx=index: self._delete_countdown(idx))
            card_layout.addWidget(del_btn, alignment=Qt.AlignVCenter)

            return card
        except Exception as e:
            logger.error(f"创建倒计时卡片失败: {e}", exc_info=True)
            return QLabel("创建卡片失败")

    def _add_countdown(self):
        try:
            name, ok_name = QInputDialog.getText(
                self, "添加倒计时", "倒计时名称：", QLineEdit.Normal, "高考"
            )
            if not ok_name or not name.strip():
                return

            from PyQt5.QtWidgets import QDialog, QVBoxLayout, QHBoxLayout, QPushButton, QCalendarWidget
            dialog = QDialog(self)
            dialog.setWindowTitle("选择目标日期")
            dialog.setModal(True)
            dialog.setWindowFlags(Qt.FramelessWindowHint | Qt.Dialog)
            dialog.setFixedSize(350, 300)
            dialog.setStyleSheet("""
                QDialog { background-color: #f5f7fa; border-radius: 10px; }
                QCalendarWidget { background-color: white; }
                QPushButton { background-color: #4a90d9; color: white; border: none; border-radius: 4px; padding: 8px 20px; }
                QPushButton:hover { background-color: #357abd; }
                QPushButton:last-child { background-color: #95a5a6; }
                QPushButton:last-child:hover { background-color: #7f8c8d; }
            """)

            layout = QVBoxLayout(dialog)
            layout.setContentsMargins(20, 20, 20, 20)
            calendar = QCalendarWidget()
            calendar.setGridVisible(True)
            layout.addWidget(calendar)

            btn_layout = QHBoxLayout()
            btn_ok = QPushButton("确认")
            btn_cancel = QPushButton("取消")
            btn_layout.addStretch()
            btn_layout.addWidget(btn_ok)
            btn_layout.addWidget(btn_cancel)
            layout.addLayout(btn_layout)

            def on_ok():
                dialog.accept()
            btn_ok.clicked.connect(on_ok)
            btn_cancel.clicked.connect(dialog.reject)

            if dialog.exec_() != QDialog.Accepted:
                return

            selected_date = calendar.selectedDate()
            date_str = selected_date.toString("yyyy-MM-dd")
            self.countdowns.append({"name": name.strip(), "date": date_str})
            self._save_data()
            self._refresh_list()
            logger.info(f"添加倒计时：{name.strip()} - {date_str}")
        except Exception as e:
            logger.error(f"添加倒计时失败: {e}", exc_info=True)

    def _delete_countdown(self, index):
        try:
            item = self.countdowns[index]
            reply = QMessageBox.question(
                self,
                "确认删除",
                f"确定要删除倒计时「{item['name']}」吗？",
                QMessageBox.Yes | QMessageBox.No
            )
            if reply == QMessageBox.Yes:
                self.countdowns.pop(index)
                self._save_data()
                self._refresh_list()
                logger.info(f"删除倒计时：{item['name']}")
        except Exception as e:
            logger.error(f"删除倒计时失败: {e}", exc_info=True)