"""
ui/dialogs/swap_with_day_dialog.py
跨天交换课程对话框 - 选择要交换的目标星期和课程
"""
from PyQt5.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QComboBox, QMessageBox
)
from PyQt5.QtCore import Qt
from PyQt5.QtGui import QFont


class SwapWithDayDialog(QDialog):
    """跨天交换课程对话框：选择目标星期 → 选择该天的课程 → 确认交换"""

    def __init__(self, current_weekday: int, class_dir: dict, class_dir_even: dict,
                 is_even_week: bool, parent=None):
        super().__init__(parent)
        self.current_weekday = current_weekday
        self.class_dir = class_dir
        self.class_dir_even = class_dir_even
        self.is_even_week = is_even_week

        self.result_target_weekday = current_weekday
        self.result_target_course = ""
        self.result_source_course = ""  # 由调用者传入

        self.setWindowTitle("🔄 与本周其他日子交换课程")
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
            QComboBox {
                font-size: 14px;
                padding: 8px 12px;
                border-radius: 6px;
                border: 1px solid #bcc3cd;
                min-height: 32px;
                background-color: white;
            }
            QComboBox:focus {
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
                background-color: #e67e22;
            }
            QPushButton:first-child:hover {
                background-color: #d35400;
            }
            QFrame#title_frame {
                background-color: #e67e22;
                border-radius: 12px 12px 0 0;
                padding: 10px 20px;
            }
            QLabel#title_label {
                color: white;
                font-size: 18px;
                font-weight: bold;
            }
        """)

        # 标题
        title_frame = QFrame()
        title_frame.setObjectName("title_frame")
        title_layout = QHBoxLayout(title_frame)
        title_layout.setContentsMargins(20, 10, 20, 10)
        title_label = QLabel("🔄 与本周其他日子交换课程")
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

        # 提示：只更换本周
        hint = QLabel("⚠️ 此操作仅更换本周的课程数据，不影响其他周。")
        hint.setStyleSheet("color: #e67e22; font-weight: normal; font-size: 13px;")
        content_layout.addWidget(hint)

        # 选择目标星期
        row1 = QHBoxLayout()
        row1.addWidget(QLabel("📅 目标星期："))
        self.target_weekday_combo = QComboBox()
        weekdays = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]
        # 排除当前星期
        available = [i for i in range(len(weekdays)) if i+1 != current_weekday]
        for i in available:
            self.target_weekday_combo.addItem(weekdays[i], i+1)
        row1.addWidget(self.target_weekday_combo)
        row1.addStretch()
        content_layout.addLayout(row1)

        # 选择该天的课程
        row2 = QHBoxLayout()
        row2.addWidget(QLabel("📖 目标课程："))
        self.target_course_combo = QComboBox()
        self._update_target_course_list(self.target_weekday_combo.currentData())
        row2.addWidget(self.target_course_combo)
        row2.addStretch()
        content_layout.addLayout(row2)

        # 说明
        info = QLabel("💡 将当前所选课程与目标星期的目标课程交换。")
        info.setStyleSheet("color: #7f8c8d; font-size: 12px; font-weight: normal;")
        content_layout.addWidget(info)

        # 按钮
        btn_layout = QHBoxLayout()
        btn_ok = QPushButton("✅ 确认交换")
        btn_cancel = QPushButton("取消")
        btn_layout.addStretch()
        btn_layout.addWidget(btn_ok)
        btn_layout.addWidget(btn_cancel)
        content_layout.addLayout(btn_layout)

        main_layout.addWidget(content_widget)

        self.target_weekday_combo.currentIndexChanged.connect(self._on_target_weekday_changed)
        btn_ok.clicked.connect(self._on_ok)
        btn_cancel.clicked.connect(self.reject)

    def _update_target_course_list(self, weekday: int):
        """更新目标星期的课程下拉框"""
        self.target_course_combo.clear()
        active_dir = self.class_dir_even if self.is_even_week else self.class_dir
        class_list = active_dir.get(weekday, [])
        if not class_list and self.is_even_week:
            class_list = self.class_dir.get(weekday, [])
        courses = [c for c in class_list if c not in ["上午", "下午", ""]]
        if not courses:
            courses = ["(无课程)"]
        self.target_course_combo.addItems(courses)

    def _on_target_weekday_changed(self, index):
        weekday = self.target_weekday_combo.currentData()
        self._update_target_course_list(weekday)

    def _on_ok(self):
        target_weekday = self.target_weekday_combo.currentData()
        target_course = self.target_course_combo.currentText()
        if target_course == "(无课程)":
            QMessageBox.warning(self, "提示", "目标星期没有课程可交换")
            return
        self.result_target_weekday = target_weekday
        self.result_target_course = target_course
        self.accept()

    def get_result(self) -> tuple:
        return self.result_target_weekday, self.result_target_course