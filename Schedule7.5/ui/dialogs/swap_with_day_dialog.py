"""
ui/dialogs/swap_with_day_dialog.py
本周调课（两天互换）对话框

场景：今天是周二，已经知道周三数学和周五英语要调换。提前把这两节换过来，
只影响本周，下周自动恢复原课表。

7.8 重写：旧版只有目标星期/目标课程，且缺少 QFrame/QWidget import、没有接入。
现在明确选择"源：星期 + 节次"和"目标：星期 + 节次"，返回两个绝对下标，
由主窗口写入 config.json 的 weekly_course_changes（按 ISO 周作废）。
"""
from PyQt5.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QComboBox, QMessageBox, QFrame, QWidget, QGridLayout
)
from PyQt5.QtCore import Qt

from utils.logger import get_logger

logger = get_logger(__name__)

WEEKDAYS = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]


class SwapWithDayDialog(QDialog):
    """选择两节不同的课，交换它们在本周的位置。"""

    def __init__(self, current_weekday: int, class_dir: dict, class_dir_even: dict,
                 is_even_week: bool, default_index: int = -1, parent=None):
        super().__init__(parent)
        self.class_dir = class_dir
        self.class_dir_even = class_dir_even
        self.is_even_week = is_even_week
        self.current_weekday = current_weekday

        self.result = None  # (src_wd, src_pos, src_name, dst_wd, dst_pos, dst_name)

        self.setWindowTitle("🔁 本周调课（两天互换）")
        self.setModal(True)
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Dialog)
        self.setFixedSize(620, 470)
        self.setStyleSheet("""
            QDialog { background-color: #f5f7fa; border-radius: 12px; }
            QLabel { font-size: 14px; color: #2c3e50; }
            QLabel#title_label { color: white; font-size: 18px; font-weight: bold; }
            QLabel#hint { color: #e67e22; font-size: 12px; }
            QComboBox {
                font-size: 14px; padding: 8px 10px; border-radius: 6px;
                border: 1px solid #bcc3cd; min-height: 34px; background: white;
            }
            QPushButton {
                background-color: #e67e22; color: white; border: none; border-radius: 6px;
                padding: 10px 24px; font-size: 14px; font-weight: bold;
            }
            QPushButton:hover { background-color: #d35400; }
            QPushButton#cancel { background-color: #95a5a6; }
            QPushButton#cancel:hover { background-color: #7f8c8d; }
            QFrame#title_frame { background-color: #e67e22; border-radius: 12px 12px 0 0; }
            QFrame#panel {
                background: white; border: 1px solid #e3e9ef; border-radius: 10px;
            }
        """)

        title_frame = QFrame()
        title_frame.setObjectName("title_frame")
        title_layout = QHBoxLayout(title_frame)
        title_layout.setContentsMargins(20, 10, 20, 10)
        title_label = QLabel("🔁 本周调课（两天互换）")
        title_label.setObjectName("title_label")
        title_layout.addWidget(title_label)
        title_layout.addStretch()

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(title_frame)

        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(24, 18, 24, 18)
        layout.setSpacing(14)

        hint = QLabel("⚠️ 只交换本周这两节课，下周自动恢复；课表文件本身不会被改写。")
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        panels = QHBoxLayout()
        panels.setSpacing(14)

        # 源
        src_panel = QFrame()
        src_panel.setObjectName("panel")
        src_layout = QVBoxLayout(src_panel)
        src_layout.setContentsMargins(14, 12, 14, 12)
        src_layout.setSpacing(8)
        src_title = QLabel("① 源课程")
        src_title.setStyleSheet("font-size: 16px; font-weight: bold;")
        src_layout.addWidget(src_title)
        self.src_weekday = QComboBox()
        self.src_weekday.addItems(WEEKDAYS)
        self.src_weekday.setCurrentIndex(max(0, min(6, current_weekday - 1)))
        src_layout.addWidget(self.src_weekday)
        self.src_course = QComboBox()
        src_layout.addWidget(self.src_course)
        panels.addWidget(src_panel, stretch=1)

        arrow = QLabel("⇄")
        arrow.setStyleSheet("font-size: 28px; color: #e67e22; font-weight: bold;")
        arrow.setAlignment(Qt.AlignCenter)
        panels.addWidget(arrow)

        # 目标
        dst_panel = QFrame()
        dst_panel.setObjectName("panel")
        dst_layout = QVBoxLayout(dst_panel)
        dst_layout.setContentsMargins(14, 12, 14, 12)
        dst_layout.setSpacing(8)
        dst_title = QLabel("② 目标课程")
        dst_title.setStyleSheet("font-size: 16px; font-weight: bold;")
        dst_layout.addWidget(dst_title)
        self.dst_weekday = QComboBox()
        self.dst_weekday.addItems(WEEKDAYS)
        self.dst_weekday.setCurrentIndex(min(4, max(0, current_weekday)))  # 默认下一天/周五
        dst_layout.addWidget(self.dst_weekday)
        self.dst_course = QComboBox()
        dst_layout.addWidget(self.dst_course)
        panels.addWidget(dst_panel, stretch=1)

        layout.addLayout(panels)

        self.preview = QLabel("")
        self.preview.setStyleSheet(
            "font-size: 15px; color: #2c3e50; background: #FEF5E7; "
            "border-radius: 8px; padding: 10px;"
        )
        self.preview.setWordWrap(True)
        layout.addWidget(self.preview)

        btns = QHBoxLayout()
        btns.addStretch()
        cancel = QPushButton("取消")
        cancel.setObjectName("cancel")
        cancel.clicked.connect(self.reject)
        ok = QPushButton("✅ 确认本周调换")
        ok.clicked.connect(self._on_ok)
        btns.addWidget(cancel)
        btns.addWidget(ok)
        layout.addLayout(btns)

        root.addWidget(content, stretch=1)

        self.src_weekday.currentIndexChanged.connect(self._refresh_src)
        self.dst_weekday.currentIndexChanged.connect(self._refresh_dst)
        self.src_course.currentIndexChanged.connect(self._update_preview)
        self.dst_course.currentIndexChanged.connect(self._update_preview)

        self._refresh_src()
        self._refresh_dst()
        if default_index is not None and default_index >= 0:
            idx = self.src_course.findData(default_index)
            if idx >= 0:
                self.src_course.setCurrentIndex(idx)
        self._update_preview()

    # ---------- 数据 ----------
    def _list_for_weekday(self, weekday: int):
        active = self.class_dir_even if self.is_even_week else self.class_dir
        return active.get(weekday, []) or self.class_dir.get(weekday, [])

    def _periods(self, weekday: int):
        class_list = self._list_for_weekday(weekday)
        result = []
        course_no = 0
        for pos, course in enumerate(class_list):
            if course in ("上午", "下午", ""):
                continue
            if pos == 0:
                label = f"早读 · {course}"
            else:
                course_no += 1
                label = f"第{course_no}节 · {course}"
            result.append((pos, course, label))
        return result

    def _fill_combo(self, combo, weekday):
        combo.blockSignals(True)
        combo.clear()
        periods = self._periods(weekday)
        if not periods:
            combo.addItem("(无课程)", -1)
        else:
            for pos, course, label in periods:
                combo.addItem(label, pos)
        combo.blockSignals(False)

    def _refresh_src(self):
        self._fill_combo(self.src_course, self.src_weekday.currentIndex() + 1)
        self._update_preview()

    def _refresh_dst(self):
        self._fill_combo(self.dst_course, self.dst_weekday.currentIndex() + 1)
        self._update_preview()

    def _picked(self, combo, weekday):
        pos = combo.currentData()
        class_list = self._list_for_weekday(weekday)
        if pos is None or pos < 0 or pos >= len(class_list):
            return None, ""
        return pos, class_list[pos]

    def _update_preview(self):
        swd = self.src_weekday.currentIndex() + 1
        dwd = self.dst_weekday.currentIndex() + 1
        _, sc = self._picked(self.src_course, swd)
        _, dc = self._picked(self.dst_course, dwd)
        if not sc or not dc:
            self.preview.setText("请选择两节有课程的节次。")
            return
        self.preview.setText(
            f"预览：{WEEKDAYS[swd - 1]}「{sc}」 ⇄ {WEEKDAYS[dwd - 1]}「{dc}」"
            f"（本周有效）"
        )

    # ---------- 确认 ----------
    def _on_ok(self):
        swd = self.src_weekday.currentIndex() + 1
        dwd = self.dst_weekday.currentIndex() + 1
        spos, sc = self._picked(self.src_course, swd)
        dpos, dc = self._picked(self.dst_course, dwd)
        if spos is None or dpos is None:
            QMessageBox.warning(self, "提示", "请选择两节有课程的节次。")
            return
        if swd == dwd and spos == dpos:
            QMessageBox.warning(self, "提示", "源课程和目标课程不能是同一节。")
            return
        if sc == dc:
            QMessageBox.warning(self, "提示", "两节课程名相同，交换后没有变化。")
            return
        self.result = (swd, spos, sc, dwd, dpos, dc)
        logger.info(f"本周调课：{WEEKDAYS[swd - 1]} {sc} <-> {WEEKDAYS[dwd - 1]} {dc}")
        self.accept()

    def get_result(self):
        return self.result
