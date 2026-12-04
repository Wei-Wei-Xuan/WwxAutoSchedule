"""
ui/dialogs/swap_course_dialog.py
替换课程对话框 - 选择星期几、具体节次、新课程名（下拉框）

7.8 修复：
  * 补上 QFrame / QWidget 的 import（旧版点"替换课程"会 NameError 静默失败）；
  * "要替换的课程"改成"第 N 节 · 课程名"，返回节次在班级列表里的绝对下标，
    不再按课程名找第一个，避免一天两节语文时只改第一节。
"""
from PyQt5.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QComboBox, QMessageBox, QFrame, QWidget
)
from PyQt5.QtCore import Qt

from utils.logger import get_logger

logger = get_logger(__name__)


class SwapCourseDialog(QDialog):
    """替换课程对话框：选择星期几 → 选择具体节次 → 选择新名称"""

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
        self.result_index = -1
        self.result_old_course = ""
        self.result_new_course = ""

        self.setWindowTitle("🔄 替换课程")
        self.setModal(True)
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Dialog)
        self.setFixedSize(520, 350)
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
                min-height: 34px;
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
            QPushButton#cancel {
                background-color: #95a5a6;
            }
            QPushButton#cancel:hover {
                background-color: #7f8c8d;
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
        content_layout.setContentsMargins(25, 22, 25, 22)
        content_layout.setSpacing(16)

        row1 = QHBoxLayout()
        row1.addWidget(QLabel("📅 星期："))
        self.weekday_combo = QComboBox()
        weekdays = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]
        self.weekday_combo.addItems(weekdays)
        self.weekday_combo.setCurrentIndex(max(0, min(6, current_weekday - 1)))
        row1.addWidget(self.weekday_combo)
        row1.addStretch()
        content_layout.addLayout(row1)

        row2 = QHBoxLayout()
        row2.addWidget(QLabel("📖 要替换的节次："))
        self.course_combo = QComboBox()
        self._update_course_list(current_weekday)
        row2.addWidget(self.course_combo)
        row2.addStretch()
        content_layout.addLayout(row2)

        row3 = QHBoxLayout()
        row3.addWidget(QLabel("🔄 替换为："))
        self.new_course_combo = QComboBox()
        filtered_courses = [c for c in all_course_names if c and c.strip()]
        self.new_course_combo.addItems(filtered_courses)
        row3.addWidget(self.new_course_combo)
        row3.addStretch()
        content_layout.addLayout(row3)

        hint = QLabel("💡 按你选中的具体节次替换，同名课程不会被误改；只改课表数据。")
        hint.setStyleSheet("color: #7f8c8d; font-size: 12px; font-weight: normal;")
        hint.setWordWrap(True)
        content_layout.addWidget(hint)

        btn_layout = QHBoxLayout()
        btn_ok = QPushButton("✅ 确认替换")
        btn_cancel = QPushButton("取消")
        btn_cancel.setObjectName("cancel")
        btn_layout.addStretch()
        btn_layout.addWidget(btn_ok)
        btn_layout.addWidget(btn_cancel)
        content_layout.addLayout(btn_layout)

        main_layout.addWidget(content_widget)

        self.weekday_combo.currentIndexChanged.connect(self._on_weekday_changed)
        btn_ok.clicked.connect(self._on_ok)
        btn_cancel.clicked.connect(self.reject)

    def _get_class_list(self, weekday: int) -> list:
        active_dir = self.class_dir_even if self.is_even_week else self.class_dir
        class_list = active_dir.get(weekday, [])
        if not class_list and self.is_even_week:
            class_list = self.class_dir.get(weekday, [])
        return class_list

    def _get_periods(self, weekday: int) -> list:
        """返回 [(绝对下标, '第N节 · 课程名'), ...]，只列真实课程。"""
        class_list = self._get_class_list(weekday)
        periods = []
        course_no = 0
        for pos, course in enumerate(class_list):
            if course in ("上午", "下午", ""):
                continue
            if pos == 0:
                label = f"早读 · {course}"
            else:
                course_no += 1
                label = f"第{course_no}节 · {course}"
            periods.append((pos, label))
        return periods

    def _update_course_list(self, weekday: int):
        self.course_combo.clear()
        periods = self._get_periods(weekday)
        if not periods:
            self.course_combo.addItem("(无课程)", -1)
            return
        for pos, label in periods:
            self.course_combo.addItem(label, pos)
        self.course_combo.setCurrentIndex(0)

    def _on_weekday_changed(self, index: int):
        self._update_course_list(index + 1)

    def _on_ok(self):
        weekday = self.weekday_combo.currentIndex() + 1
        pos = self.course_combo.currentData()
        new_course = self.new_course_combo.currentText()

        if pos is None or pos < 0:
            QMessageBox.warning(self, "提示", "该天没有课程可替换")
            return
        class_list = self._get_class_list(weekday)
        if pos >= len(class_list):
            QMessageBox.warning(self, "提示", "节次数据异常，请重新打开窗口")
            return
        old_course = class_list[pos]
        if old_course == new_course:
            QMessageBox.warning(self, "提示", "新旧课程名相同，无需替换")
            return

        self.result_weekday = weekday
        self.result_index = pos
        self.result_old_course = old_course
        self.result_new_course = new_course
        logger.info(f"替换课程：星期{weekday} 下标{pos}，{old_course} -> {new_course}")
        self.accept()

    def get_result(self) -> tuple:
        return (self.result_weekday, self.result_index,
                self.result_old_course, self.result_new_course)
