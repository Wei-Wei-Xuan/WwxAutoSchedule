"""
ui/dialogs/swap_course_dialog.py
替换课程对话框 - 选择星期几、要替换的课程、选择新课程名（下拉框）
增加日志记录
"""
from PyQt5.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QComboBox, QMessageBox
)
from PyQt5.QtCore import Qt
from PyQt5.QtGui import QFont

from utils.logger import get_logger

logger = get_logger(__name__)


class SwapCourseDialog(QDialog):
    """替换课程对话框：选择星期几 → 选择课程 → 选择新名称（下拉框）"""

    def __init__(self, current_weekday: int, class_dir: dict, class_dir_even: dict,
                 is_even_week: bool, all_course_names: list, parent=None):
        super().__init__(parent)
        self.logger = logger
        self.current_weekday = current_weekday
        self.class_dir = class_dir
        self.class_dir_even = class_dir_even
        self.is_even_week = is_even_week
        self.all_course_names = all_course_names

        self.result_weekday = current_weekday
        self.result_old_course = ""
        self.result_new_course = ""

        self.setWindowTitle("🔄 替换课程")
        self.setModal(True)
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Dialog)
        self.setFixedSize(480, 320)
        self.setStyleSheet("""
            QDialog {
                background-color: #f5f7fa;
                border-radius: 12px;
            }
            QLabel {
                font-size: 14px;
                color: #2c3e50;
                font-weight: bold;
            }
            QComboBox, QLineEdit {
                font-size: 14px;
                padding: 8px 12px;
                border-radius: 6px;
                border: 1px solid #bcc3cd;
                min-height: 32px;
                background-color: white;
            }
            QComboBox:focus, QLineEdit:focus {
                border-color: #4a90d9;
            }
            QPushButton {
                background-color: #4a90d9;
                color: white;
                border: none;
                border-radius: 6px;
                padding: 10px 25px;
                font-size: 14px;
                font-weight: bold;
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
            QPushButton:first-child {
                background-color: #27ae60;
            }
            QPushButton:first-child:hover {
                background-color: #1e8449;
            }
            QFrame#title_frame {
                background-color: #4a90d9;
                border-radius: 12px 12px 0 0;
                padding: 10px 20px;
            }
            QLabel#title_label {
                color: white;
                font-size: 18px;
                font-weight: bold;
            }
        """)

        # 标题区域
        title_frame = QFrame()
        title_frame.setObjectName("title_frame")
        title_layout = QHBoxLayout(title_frame)
        title_layout.setContentsMargins(20, 10, 20, 10)
        title_label = QLabel("🔄 替换课程")
        title_label.setObjectName("title_label")
        title_layout.addWidget(title_label)
        title_layout.addStretch()

        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)
        main_layout.addWidget(title_frame)

        content_widget = QWidget()
        content_layout = QVBoxLayout(content_widget)
        content_layout.setContentsMargins(25, 25, 25, 25)
        content_layout.setSpacing(18)

        # 星期几选择
        row1 = QHBoxLayout()
        row1.addWidget(QLabel("📅 选择星期："))
        self.weekday_combo = QComboBox()
        weekdays = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]
        self.weekday_combo.addItems(weekdays)
        self.weekday_combo.setCurrentIndex(current_weekday - 1)
        row1.addWidget(self.weekday_combo)
        row1.addStretch()
        content_layout.addLayout(row1)

        # 课程选择
        row2 = QHBoxLayout()
        row2.addWidget(QLabel("📖 要替换的课程："))
        self.course_combo = QComboBox()
        self._update_course_list(current_weekday)
        row2.addWidget(self.course_combo)
        row2.addStretch()
        content_layout.addLayout(row2)

        # 新课程名选择（下拉框）
        row3 = QHBoxLayout()
        row3.addWidget(QLabel("🔄 替换为："))
        self.new_course_combo = QComboBox()
        filtered_courses = [c for c in all_course_names if c and c.strip()]
        self.new_course_combo.addItems(filtered_courses)
        if filtered_courses:
            self.new_course_combo.setCurrentIndex(0)
        row3.addWidget(self.new_course_combo)
        row3.addStretch()
        content_layout.addLayout(row3)

        # 提示
        hint = QLabel("💡 选择新课程后，点击「确认替换」生效。")
        hint.setStyleSheet("color: #7f8c8d; font-size: 12px; font-weight: normal;")
        content_layout.addWidget(hint)

        # 按钮
        btn_layout = QHBoxLayout()
        btn_ok = QPushButton("✅ 确认替换")
        btn_cancel = QPushButton("取消")
        btn_layout.addStretch()
        btn_layout.addWidget(btn_ok)
        btn_layout.addWidget(btn_cancel)
        content_layout.addLayout(btn_layout)

        main_layout.addWidget(content_widget)

        # 信号连接
        self.weekday_combo.currentIndexChanged.connect(self._on_weekday_changed)
        btn_ok.clicked.connect(self._on_ok)
        btn_cancel.clicked.connect(self.reject)

    def _get_class_list(self, weekday: int) -> list:
        active_dir = self.class_dir_even if self.is_even_week else self.class_dir
        class_list = active_dir.get(weekday, [])
        if not class_list and self.is_even_week:
            class_list = self.class_dir.get(weekday, [])
        return class_list

    def _get_courses(self, weekday: int) -> list:
        class_list = self._get_class_list(weekday)
        return [c for c in class_list if c not in ["上午", "下午", ""]]

    def _update_course_list(self, weekday: int):
        self.course_combo.clear()
        courses = self._get_courses(weekday)
        if not courses:
            courses = ["(无课程)"]
        self.course_combo.addItems(courses)

    def _on_weekday_changed(self, index: int):
        weekday = index + 1
        self._update_course_list(weekday)

    def _on_ok(self):
        weekday = self.weekday_combo.currentIndex() + 1
        old_course = self.course_combo.currentText()
        new_course = self.new_course_combo.currentText()

        if old_course == "(无课程)":
            QMessageBox.warning(self, "提示", "该天没有课程可替换")
            return
        if old_course == new_course:
            QMessageBox.warning(self, "提示", "新旧课程名相同，无需替换")
            return

        self.result_weekday = weekday
        self.result_old_course = old_course
        self.result_new_course = new_course
        logger.info(f"替换课程：星期{weekday}，{old_course} -> {new_course}")
        self.accept()

    def get_result(self) -> tuple:
        return self.result_weekday, self.result_old_course, self.result_new_course