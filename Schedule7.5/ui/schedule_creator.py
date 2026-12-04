"""
ui/schedule_creator.py
全新设计的课表录入窗口 - 一体化滚动布局，美观易用。
支持两种单双周判定方式：开学日期法、当前周数法
新增：导入现有课表（微调）和导入新课表（完全替换）功能
增加日志记录
"""
import os
import sys
import json
import re
from datetime import datetime, timedelta
from PyQt5.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QLineEdit, QComboBox, QCheckBox, QDateEdit, QTimeEdit,
    QWidget, QMessageBox, QApplication, QDesktopWidget,
    QScrollArea, QGridLayout, QTableWidget, QTableWidgetItem,
    QHeaderView, QFrame, QTabWidget, QSpacerItem, QSizePolicy,
    QButtonGroup, QRadioButton, QSpinBox, QFileDialog, QScroller
)
from PyQt5.QtCore import Qt, QDate, QTime
from PyQt5.QtGui import QFont, QIcon, QIntValidator

from ui.base_window import BaseWindow
from ui.theme_manager import ThemeManager
from core.schedule_manager import ScheduleManager
from config import DEFAULT_COURSE_NAMES, DEFAULT_SCREENSAVER_CONFIG, DEFAULT_LUNCH_START, DEFAULT_LUNCH_END, DEFAULT_SCHOOL_OVER
from hardware.system_utils import get_default_exam_dates
from utils.logger import get_logger

logger = get_logger(__name__)


class ScheduleCreatorWindow(QDialog, BaseWindow):
    """一体化课表录入窗口（带导入功能）"""

    def __init__(self, is_used=True, parent=None, modal=False,
                 existing_schedule_path=None, evening_only=False):
        super().__init__(parent)
        self.logger = logger
        self.is_used = is_used
        self.existing_schedule_path = existing_schedule_path or ""
        self.evening_only = bool(evening_only)
        self._evening_saved = False
        self.setWindowFlags(Qt.Window | Qt.FramelessWindowHint if parent is None else Qt.FramelessWindowHint | Qt.Dialog)
        self.setModal(modal)

        self._theme_manager = ThemeManager.get_instance()
        self.schedule_manager = ScheduleManager()

        # 数据模型
        self.dataset_name = ""
        self.week_mode = "start_date"
        self.semester_start_monday = ""
        self.current_week_number = 1

        # 时间配置（秒数存储，转换时除以60得分钟）
        self.zaodu_start = QTime(7, 30)
        self.zaodu_end = QTime(7, 50)
        self.am_course_times = []
        self.pm_course_times = []
        self.hide_seconds = 60   # 默认60秒
        self.show_seconds = 60

        # 晚自习（7.8 新增）：默认 3 节，可在界面增删改
        self.evening_times = [
            (QTime(18, 50), QTime(19, 50)),
            (QTime(20, 0), QTime(21, 0)),
            (QTime(21, 0), QTime(21, 50)),
        ]

        # 放学时间配置（分钟数）
        self.lunch_break_start = DEFAULT_LUNCH_START
        self.lunch_break_end = DEFAULT_LUNCH_END
        self.school_over_time = DEFAULT_SCHOOL_OVER

        # 课程表数据
        self.schedule_single = {i: [] for i in range(2, 7)}
        self.schedule_double = {i: [] for i in range(2, 7)}
        self.all_course_names = list(DEFAULT_COURSE_NAMES)

        self._initializing = True
        self._init_ui()
        self._load_stylesheet()
        self._connect_signals()
        self._setup_default_times()
        self._refresh_schedule_grid()
        self._initializing = False

        if self.existing_schedule_path:
            self._load_existing_schedule(self.existing_schedule_path)
        if self.evening_only:
            self._enter_evening_only_mode()
        logger.info("课表编辑器初始化完成")

    # ---------- UI 构建 ----------
    def _init_ui(self):
        self.setWindowTitle("创建/编辑课表")
        self.setMinimumSize(1000, 800)
        self.resize(1200, 900)

        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        self.title_bar = self.setup_custom_title_bar("📚 创建新课表", show_minimize=False)
        main_layout.addWidget(self.title_bar)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.scroll.setFrameShape(QScrollArea.NoFrame)
        self.scroll.setStyleSheet("""
            QScrollArea { border: none; background: transparent; }
            QScrollBar:vertical {
                width: 12px;
                background: #e0e4e8;
                border-radius: 6px;
            }
            QScrollBar::handle:vertical {
                background: #4a90d9;
                border-radius: 6px;
                min-height: 30px;
            }
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
                height: 0;
            }
        """)

        self.content_widget = QWidget()
        self.content_widget.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.content_layout = QVBoxLayout(self.content_widget)
        self.content_layout.setContentsMargins(20, 20, 20, 20)
        self.content_layout.setSpacing(20)
        self.content_layout.setSizeConstraint(QVBoxLayout.SetMinimumSize)

        self._build_basic_info_card()
        self._build_week_mode_card()
        self._build_time_config_card()
        self._build_school_over_card()
        self._build_schedule_card()
        self._build_bottom_buttons()

        self.scroll.setWidget(self.content_widget)

        # 7.8 触屏适配：手指拖动滚动 + 右侧大号翻页按钮
        try:
            QScroller.grabGesture(self.scroll.viewport(), QScroller.LeftMouseButtonGesture)
            QScroller.grabGesture(self.scroll.viewport(), QScroller.TouchGesture)
        except Exception as e:
            logger.debug(f"启用触摸滚动失败：{e}")

        scroll_row = QHBoxLayout()
        scroll_row.setContentsMargins(0, 0, 0, 0)
        scroll_row.setSpacing(4)
        scroll_row.addWidget(self.scroll, stretch=1)

        touch_col = QVBoxLayout()
        touch_col.setContentsMargins(0, 8, 4, 8)
        touch_col.setSpacing(6)
        for text, tip in (
            ("⤒", "回到顶部"),
            ("▲", "上翻一页"),
            ("▼", "下翻一页"),
            ("⤓", "回到底部"),
        ):
            btn = QPushButton(text)
            btn.setFixedSize(52, 64)
            btn.setToolTip(tip)
            btn.setStyleSheet(
                "QPushButton{background:#E8EDF2;color:#2C3E50;border:none;"
                "border-radius:8px;font-size:20px;font-weight:bold;}"
                "QPushButton:hover{background:#D5DDE5;}"
            )
            if text == "⤒":
                btn.clicked.connect(lambda: self.scroll.verticalScrollBar().setValue(0))
            elif text == "⤓":
                btn.clicked.connect(
                    lambda: self.scroll.verticalScrollBar().setValue(
                        self.scroll.verticalScrollBar().maximum()
                    )
                )
            elif text == "▲":
                btn.clicked.connect(lambda: self._scroll_by(-0.8))
            else:
                btn.clicked.connect(lambda: self._scroll_by(0.8))
            touch_col.addWidget(btn)
        touch_col.addStretch()
        scroll_row.addLayout(touch_col)
        main_layout.addLayout(scroll_row, stretch=1)

        self.title_bar.setMouseTracking(True)
        self.init_window_drag(self.title_bar)

    def _scroll_by(self, ratio):
        try:
            bar = self.scroll.verticalScrollBar()
            step = int(self.scroll.viewport().height() * abs(ratio))
            bar.setValue(bar.value() + (step if ratio > 0 else -step))
        except Exception:
            pass

    def _load_stylesheet(self):
        try:
            style_path = self._get_resource_path("ui/schedule_creator_style.qss")
            if os.path.exists(style_path):
                with open(style_path, 'r', encoding='utf-8') as f:
                    self.setStyleSheet(f.read())
            else:
                self.setStyleSheet("QDialog { background-color: #f5f7fa; }")
        except Exception as e:
            logger.error(f"加载样式表失败: {e}", exc_info=True)
            self.setStyleSheet("QDialog { background-color: #f5f7fa; }")

    def _connect_signals(self):
        self.btn_add_am.clicked.connect(lambda: self._add_course_time("am"))
        self.btn_del_am.clicked.connect(lambda: self._del_course_time("am"))
        self.btn_add_pm.clicked.connect(lambda: self._add_course_time("pm"))
        self.btn_del_pm.clicked.connect(lambda: self._del_course_time("pm"))
        self.btn_add_evening.clicked.connect(lambda: self._add_course_time("evening"))
        self.btn_del_evening.clicked.connect(lambda: self._del_course_time("evening"))
        self.even_week_checkbox.toggled.connect(self._on_double_week_toggled)
        self.btn_sync_double.clicked.connect(self._sync_single_to_double)
        self.radio_start_date.toggled.connect(self._on_week_mode_changed)
        self.radio_current_week.toggled.connect(self._on_week_mode_changed)
        self.btn_generate.clicked.connect(self._generate_and_save)
        self.btn_import.clicked.connect(self._import_existing_schedule)
        self.btn_import_new.clicked.connect(self._import_new_schedule)

    def _setup_default_times(self):
        default_am = [(QTime(7, 55), QTime(8, 40)), (QTime(8, 50), QTime(9, 35)),
                      (QTime(9, 45), QTime(10, 30)), (QTime(10, 40), QTime(11, 25)),
                      (QTime(11, 30), QTime(12, 15))]
        for s, e in default_am:
            self.am_course_times.append((s, e))
        default_pm = [(QTime(14, 0), QTime(14, 45)), (QTime(14, 55), QTime(15, 40)),
                      (QTime(15, 50), QTime(16, 35))]
        for s, e in default_pm:
            self.pm_course_times.append((s, e))
        self._update_time_config_ui()

    def _load_existing_schedule(self, path: str):
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            self._apply_imported_data(data, is_micro=True)
            self.existing_schedule_path = path
            logger.info(f"晚自习补录：已载入现有课表 {path}")
        except Exception as e:
            logger.error(f"载入现有课表失败：{e}", exc_info=True)
            QMessageBox.warning(self, "载入失败", f"载入现有课表失败：{e}")

    def _enter_evening_only_mode(self):
        """只显示晚自习卡片，其它卡片隐藏；保存后不退出程序。"""
        try:
            for card in (getattr(self, "_basic_card", None),
                         getattr(self, "_week_card", None),
                         getattr(self, "_school_card", None),
                         getattr(self, "_schedule_card", None)):
                if card is not None:
                    card.hide()
            # 时间卡片里只保留晚自习部分不方便拆，整张显示但滚动到最下面
            self.setWindowTitle("补充晚自习时间")
            self.setMinimumSize(900, 620)
            self.resize(980, 700)
            self.btn_generate.setText("💾 保存晚自习时间")
            self.btn_cancel.setText("稍后再说")
            self.scroll.verticalScrollBar().setValue(
                self.scroll.verticalScrollBar().maximum()
            )
            QMessageBox.information(
                self, "补充晚自习时间",
                "检测到这份课表还没有晚自习时间。\n\n"
                "下面已导入你现有的课程与时间，只需要确认/修改晚自习时段，"
                "点「保存晚自习时间」即可。不会改动原有课程。"
            )
        except Exception as e:
            logger.error(f"进入晚自习补录模式失败：{e}", exc_info=True)

    # ---------- 基本信息卡片 ----------
    def _build_basic_info_card(self):
        card = QFrame()
        card.setObjectName("card")
        card.setStyleSheet("QFrame#card { background: white; border-radius: 10px; padding: 20px; }")
        layout = QVBoxLayout(card)

        title = QLabel("📋 基本信息")
        title.setObjectName("card-title")
        layout.addWidget(title)

        grid = QGridLayout()
        grid.setHorizontalSpacing(15)
        grid.setVerticalSpacing(10)

        grid.addWidget(QLabel("年级："), 0, 0)
        self.grade_combo = QComboBox()
        self.grade_combo.addItems(["初一", "初二", "初三", "高一", "高二", "高三"])
        self.grade_combo.setCurrentIndex(3)
        self.grade_combo.setFixedWidth(80)
        grid.addWidget(self.grade_combo, 0, 1)

        grid.addWidget(QLabel("班级："), 0, 2)
        self.class_combo = QComboBox()
        self.class_combo.addItems([f"{i}班" for i in range(1, 31)])
        self.class_combo.setCurrentIndex(2)
        self.class_combo.setFixedWidth(80)
        grid.addWidget(self.class_combo, 0, 3)

        self.even_week_checkbox = QCheckBox("录入双周课表")
        self.even_week_checkbox.setChecked(False)
        grid.addWidget(self.even_week_checkbox, 0, 4)

        grid.setColumnStretch(5, 1)
        layout.addLayout(grid)

        import_layout = QHBoxLayout()
        self.btn_import = QPushButton("📂 导入现有课表（微调）")
        self.btn_import.setProperty("role", "secondary")
        import_layout.addWidget(self.btn_import)

        self.btn_import_new = QPushButton("📂 导入新课表（已有）")
        self.btn_import_new.setProperty("role", "secondary")
        import_layout.addWidget(self.btn_import_new)

        import_layout.addStretch()
        layout.addLayout(import_layout)

        self._basic_card = card
        self.content_layout.addWidget(card)

    # ---------- 导入功能 ----------
    def _import_existing_schedule(self):
        try:
            data_dir = self.file_utils.get_data_path()
            files = []
            for f in os.listdir(data_dir):
                if f.endswith('_schedule.json'):
                    files.append(f)
            if not files:
                QMessageBox.information(self, "提示", "数据目录下没有可用的课表文件。请先创建课表。")
                return

            dialog = QDialog(self)
            dialog.setWindowTitle("选择课表")
            dialog.setModal(True)
            dialog.setWindowFlags(Qt.FramelessWindowHint | Qt.Dialog)
            dialog.setFixedSize(350, 160)
            dialog.setStyleSheet("""
                QDialog { background-color: #f5f7fa; border-radius: 10px; }
                QLabel { font-size: 14px; color: #2c3e50; }
                QComboBox { font-size: 14px; padding: 6px; border-radius: 4px; border: 1px solid #bcc3cd; min-height: 30px; }
                QPushButton { background-color: #4a90d9; color: white; border: none; border-radius: 4px; padding: 8px 20px; font-size: 14px; min-width: 60px; }
                QPushButton:hover { background-color: #357abd; }
                QPushButton:last-child { background-color: #95a5a6; }
                QPushButton:last-child:hover { background-color: #7f8c8d; }
            """)

            layout = QVBoxLayout(dialog)
            layout.setContentsMargins(20, 20, 20, 20)
            layout.setSpacing(15)

            layout.addWidget(QLabel("请选择要微调的课表："))

            combo = QComboBox()
            combo.addItems(files)
            combo.setCurrentIndex(0)
            layout.addWidget(combo)

            btn_layout = QHBoxLayout()
            btn_ok = QPushButton("确认")
            btn_cancel = QPushButton("取消")
            btn_ok.clicked.connect(dialog.accept)
            btn_cancel.clicked.connect(dialog.reject)
            btn_layout.addWidget(btn_ok)
            btn_layout.addWidget(btn_cancel)
            layout.addLayout(btn_layout)

            if dialog.exec_() != QDialog.Accepted:
                return

            selected = combo.currentText()
            file_path = os.path.join(data_dir, selected)

            with open(file_path, 'r', encoding='utf-8') as f:
                data = json.load(f)
            self._apply_imported_data(data, is_micro=True)
            logger.info(f"导入课表成功（微调）：{selected}")
            QMessageBox.information(self, "导入成功", f"已导入课表：{selected}")
        except Exception as e:
            logger.error(f"导入课表失败: {e}", exc_info=True)
            QMessageBox.critical(self, "导入失败", f"读取文件失败：{e}")

    def _import_new_schedule(self):
        try:
            desktop = os.path.expanduser("~/Desktop")
            file_path, _ = QFileDialog.getOpenFileName(
                self,
                "选择课表文件",
                desktop,
                "JSON Files (*.json);;All Files (*)"
            )
            if not file_path:
                return

            reply = QMessageBox.question(
                self,
                "确认导入",
                "此操作将完全替换当前所有课表数据，确定继续吗？",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No
            )
            if reply != QMessageBox.Yes:
                return

            with open(file_path, 'r', encoding='utf-8') as f:
                data = json.load(f)
            self._apply_imported_data(data, is_micro=False)
            logger.info(f"导入新课表成功：{file_path}")
            QMessageBox.information(self, "成功", "课表已成功导入！")
        except json.JSONDecodeError as e:
            logger.error(f"JSON格式错误: {e}", exc_info=True)
            QMessageBox.critical(self, "错误", f"JSON 格式错误：{e}")
        except Exception as e:
            logger.error(f"导入新课表失败: {e}", exc_info=True)
            QMessageBox.critical(self, "错误", f"导入失败：{e}")

    def _apply_imported_data(self, data: dict, is_micro: bool = True):
        try:
            class_name = data.get('class_name', '')
            match = re.match(r'(初一|初二|初三|高一|高二|高三)(\d+)班', class_name)
            if match:
                grade, cls_num = match.groups()
                if not is_micro:
                    self.grade_combo.setCurrentText(grade)
                    self.class_combo.setCurrentText(f"{cls_num}班")

            week_mode = data.get('week_mode', 'start_date')
            if week_mode == 'start_date':
                self.radio_start_date.setChecked(True)
                start_date = data.get('semester_start_monday', '')
                if start_date:
                    self.start_date_edit.setDate(QDate.fromString(start_date, "yyyy-MM-dd"))
            elif week_mode == 'current_week':
                self.radio_current_week.setChecked(True)
                week_num = data.get('current_week_number', 1)
                self.week_number_spin.setValue(week_num)
            else:
                self.radio_start_date.setChecked(True)

            course_configs = data.get('course_time_configs', [])
            self.am_course_times.clear()
            self.pm_course_times.clear()
            for cfg in course_configs:
                if cfg.get('button_attr') == 'button_zaodu':
                    start = QTime.fromString(cfg.get('start_time', '07:30:00'), "HH:mm:ss")
                    end = QTime.fromString(cfg.get('end_time', '07:50:00'), "HH:mm:ss")
                    self.zaodu_start = start
                    self.zaodu_end = end
                    self.zaodu_start_edit.setTime(start)
                    self.zaodu_end_edit.setTime(end)
                elif cfg.get('button_attr').startswith('button_'):
                    idx = int(cfg.get('button_attr').split('_')[1])
                    start = QTime.fromString(cfg.get('start_time', '08:00:00'), "HH:mm:ss")
                    end = QTime.fromString(cfg.get('end_time', '08:45:00'), "HH:mm:ss")
                    if idx <= 5:
                        self.am_course_times.append((start, end))
                    else:
                        self.pm_course_times.append((start, end))
            self.am_course_times.sort(key=lambda x: x[0].hour()*60 + x[0].minute())
            self.pm_course_times.sort(key=lambda x: x[0].hour()*60 + x[0].minute())
            self._update_time_config_ui()

            hide_min = data.get('global_time_config', {}).get('hide_minute', 1)
            show_min = data.get('global_time_config', {}).get('show_minute', 1)
            self.hide_seconds = int(hide_min * 60)
            self.show_seconds = int(show_min * 60)
            self.hide_minute_edit.setText(str(self.hide_seconds))
            self.show_minute_edit.setText(str(self.show_seconds))

            self.lunch_break_start = data.get('lunch_break_start', DEFAULT_LUNCH_START)
            self.lunch_break_end = data.get('lunch_break_end', DEFAULT_LUNCH_END)
            self.school_over_time = data.get('school_over_time', DEFAULT_SCHOOL_OVER)
            self._update_school_over_ui()

            # 晚自习：有就导入；没有就保留默认 3 节，等用户确认
            evening = data.get('evening_study_configs') or []
            if evening:
                loaded = []
                for cfg in evening:
                    start = QTime.fromString(cfg.get('start_time', '18:50:00'), "HH:mm:ss")
                    end = QTime.fromString(cfg.get('end_time', '19:50:00'), "HH:mm:ss")
                    if start.isValid() and end.isValid():
                        loaded.append((start, end))
                if loaded:
                    self.evening_times = loaded
            self._update_time_config_ui()

            class_dir = data.get('class_dir', {})
            for day_str, courses in class_dir.items():
                day = int(day_str) + 1
                self.schedule_single[day] = self._parse_course_list(courses)

            class_dir_even = data.get('class_dir_even', {})
            if class_dir_even:
                self.has_even_week = True
                self.even_week_checkbox.setChecked(True)
                for day_str, courses in class_dir_even.items():
                    day = int(day_str) + 1
                    self.schedule_double[day] = self._parse_course_list(courses)
            else:
                self.has_even_week = False
                self.even_week_checkbox.setChecked(False)

            all_courses = data.get('all_class_name_list', list(DEFAULT_COURSE_NAMES))
            self.all_course_names = all_courses

            self._refresh_schedule_grid()
            logger.info("导入数据应用成功")
        except Exception as e:
            logger.error(f"应用导入数据失败: {e}", exc_info=True)

    def _parse_course_list(self, raw_list):
        result = []
        if not raw_list:
            return result
        result.append(raw_list[0])
        try:
            am_idx = raw_list.index("上午")
            pm_idx = raw_list.index("下午")
        except ValueError:
            return result
        result.extend(raw_list[am_idx+1:pm_idx])
        result.extend(raw_list[pm_idx+1:])
        return result

    # ---------- 单双周判定卡片 ----------
    def _build_week_mode_card(self):
        card = QFrame()
        card.setObjectName("card")
        card.setStyleSheet("QFrame#card { background: white; border-radius: 10px; padding: 20px; }")
        layout = QVBoxLayout(card)

        title = QLabel("📌 单双周判定方式")
        title.setObjectName("card-title")
        layout.addWidget(title)

        hint = QLabel("请选择一种方式确定当前是单周还是双周，程序将据此显示对应的课表")
        hint.setStyleSheet("color: #666; font-size: 12px; margin-bottom: 8px;")
        layout.addWidget(hint)

        mode_layout = QHBoxLayout()
        mode_layout.setSpacing(30)
        self.radio_start_date = QRadioButton("📅 开学日期")
        self.radio_start_date.setChecked(True)
        mode_layout.addWidget(self.radio_start_date)
        self.radio_current_week = QRadioButton("🔢 当前周数")
        mode_layout.addWidget(self.radio_current_week)
        mode_layout.addStretch()
        layout.addLayout(mode_layout)

        self.input_container = QWidget()
        self.input_layout = QHBoxLayout(self.input_container)
        self.input_layout.setContentsMargins(15, 10, 0, 10)
        self.input_layout.setSpacing(10)

        self.start_date_edit = QDateEdit()
        self.start_date_edit.setCalendarPopup(True)
        self.start_date_edit.setDate(QDate.currentDate())
        self.start_date_edit.setDisplayFormat("yyyy-MM-dd")
        self.start_date_edit.setFixedWidth(150)
        self.input_layout.addWidget(QLabel("学期起始周一："))
        self.input_layout.addWidget(self.start_date_edit)

        self.week_number_spin = QSpinBox()
        self.week_number_spin.setRange(1, 52)
        self.week_number_spin.setValue(1)
        self.week_number_spin.setFixedWidth(80)
        self.input_layout.addWidget(QLabel("当前是第几周："))
        self.input_layout.addWidget(self.week_number_spin)
        self.input_layout.addWidget(QLabel("周"))

        self.input_layout.addStretch()
        layout.addWidget(self.input_container)
        self._update_week_mode_ui()
        self._week_card = card
        self.content_layout.addWidget(card)

    def _update_week_mode_ui(self):
        controls = []
        for i in range(self.input_layout.count()):
            item = self.input_layout.itemAt(i)
            if item and item.widget():
                controls.append(item.widget())
            else:
                controls.append(None)

        for w in controls:
            if w:
                w.hide()

        if self.radio_start_date.isChecked():
            for i in range(2):
                if i < len(controls) and controls[i]:
                    controls[i].show()
            self.week_mode = "start_date"
        elif self.radio_current_week.isChecked():
            for i in range(2, 5):
                if i < len(controls) and controls[i]:
                    controls[i].show()
            self.week_mode = "current_week"

    def _on_week_mode_changed(self):
        self._update_week_mode_ui()

    # ---------- 时间配置卡片（秒） ----------
    def _build_time_config_card(self):
        card = QFrame()
        card.setObjectName("card")
        layout = QVBoxLayout(card)

        title = QLabel("⏰ 课程时间配置")
        title.setObjectName("card-title")
        layout.addWidget(title)

        zaodu_layout = QHBoxLayout()
        zaodu_layout.addWidget(QLabel("早读时间："))
        self.zaodu_start_edit = QTimeEdit()
        self.zaodu_start_edit.setDisplayFormat("HH:mm")
        self.zaodu_start_edit.setTime(self.zaodu_start)
        self.zaodu_start_edit.setFixedWidth(100)
        zaodu_layout.addWidget(self.zaodu_start_edit)
        zaodu_layout.addWidget(QLabel(" 至 "))
        self.zaodu_end_edit = QTimeEdit()
        self.zaodu_end_edit.setDisplayFormat("HH:mm")
        self.zaodu_end_edit.setTime(self.zaodu_end)
        self.zaodu_end_edit.setFixedWidth(100)
        zaodu_layout.addWidget(self.zaodu_end_edit)
        zaodu_layout.addStretch()
        layout.addLayout(zaodu_layout)

        global_layout = QHBoxLayout()
        global_layout.addWidget(QLabel("课前最小化(秒)："))
        self.hide_minute_edit = QLineEdit(str(self.hide_seconds))
        self.hide_minute_edit.setFixedWidth(60)
        self.hide_minute_edit.setValidator(QIntValidator(0, 120))
        global_layout.addWidget(self.hide_minute_edit)
        global_layout.addWidget(QLabel("  课后恢复(秒)："))
        self.show_minute_edit = QLineEdit(str(self.show_seconds))
        self.show_minute_edit.setFixedWidth(60)
        self.show_minute_edit.setValidator(QIntValidator(0, 120))
        global_layout.addWidget(self.show_minute_edit)

        note = QLabel("※ 仅竖版模式有效，横版无需此功能。范围0~120秒。")
        note.setStyleSheet("color: #888; font-size: 12px; padding-left: 10px;")
        global_layout.addWidget(note)
        global_layout.addStretch()
        layout.addLayout(global_layout)

        layout.addWidget(QLabel("上午课程时间："))
        self.am_time_container = QWidget()
        self.am_time_layout = QVBoxLayout(self.am_time_container)
        self.am_time_layout.setContentsMargins(0, 0, 0, 0)
        self.am_time_layout.setSpacing(6)
        layout.addWidget(self.am_time_container)

        btn_am_layout = QHBoxLayout()
        self.btn_add_am = QPushButton("+ 添加上午课程")
        self.btn_add_am.setProperty("role", "secondary")
        self.btn_del_am = QPushButton("- 删除最后一节")
        self.btn_del_am.setProperty("role", "danger")
        btn_am_layout.addWidget(self.btn_add_am)
        btn_am_layout.addWidget(self.btn_del_am)
        btn_am_layout.addStretch()
        layout.addLayout(btn_am_layout)

        layout.addWidget(QLabel("下午课程时间："))
        self.pm_time_container = QWidget()
        self.pm_time_layout = QVBoxLayout(self.pm_time_container)
        self.pm_time_layout.setContentsMargins(0, 0, 0, 0)
        self.pm_time_layout.setSpacing(6)
        layout.addWidget(self.pm_time_container)

        btn_pm_layout = QHBoxLayout()
        self.btn_add_pm = QPushButton("+ 添加下午课程")
        self.btn_add_pm.setProperty("role", "secondary")
        self.btn_del_pm = QPushButton("- 删除最后一节")
        self.btn_del_pm.setProperty("role", "danger")
        btn_pm_layout.addWidget(self.btn_add_pm)
        btn_pm_layout.addWidget(self.btn_del_pm)
        btn_pm_layout.addStretch()
        layout.addLayout(btn_pm_layout)

        # ---- 晚自习时间（7.8 新增） ----
        layout.addWidget(QLabel("晚自习时间（默认 3 节，可自行增删）："))
        self.evening_time_container = QWidget()
        self.evening_time_layout = QVBoxLayout(self.evening_time_container)
        self.evening_time_layout.setContentsMargins(0, 0, 0, 0)
        self.evening_time_layout.setSpacing(6)
        layout.addWidget(self.evening_time_container)

        btn_evening_layout = QHBoxLayout()
        self.btn_add_evening = QPushButton("+ 添加晚自习")
        self.btn_add_evening.setProperty("role", "secondary")
        self.btn_del_evening = QPushButton("- 删除最后一节")
        self.btn_del_evening.setProperty("role", "danger")
        btn_evening_layout.addWidget(self.btn_add_evening)
        btn_evening_layout.addWidget(self.btn_del_evening)
        btn_evening_layout.addStretch()
        layout.addLayout(btn_evening_layout)

        hint = QLabel("💡 增删课程后，下方「课程录入」区域将自动同步更新")
        hint.setStyleSheet("color: #888; font-size: 12px; padding-top: 8px;")
        layout.addWidget(hint, alignment=Qt.AlignCenter)

        self._time_card = card
        self.content_layout.addWidget(card)

    def _update_time_config_ui(self):
        self._clear_layout(self.am_time_layout)
        self._clear_layout(self.pm_time_layout)
        if hasattr(self, "evening_time_layout"):
            self._clear_layout(self.evening_time_layout)

        for idx, (start, end) in enumerate(self.am_course_times, 1):
            row = self._create_time_row(idx, start, end, "am")
            self.am_time_layout.addWidget(row)

        for idx, (start, end) in enumerate(self.pm_course_times, 1):
            row = self._create_time_row(idx, start, end, "pm")
            self.pm_time_layout.addWidget(row)

        if hasattr(self, "evening_time_layout"):
            for idx, (start, end) in enumerate(self.evening_times, 1):
                row = self._create_time_row(idx, start, end, "evening")
                self.evening_time_layout.addWidget(row)

        self._update_buttons_state()
        self._refresh_schedule_grid()

    def _create_time_row(self, idx, start, end, area):
        widget = QWidget()
        layout = QHBoxLayout(widget)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        if area == "evening":
            label = QLabel(f"晚自习{idx}：")
        else:
            label = QLabel(f"第{idx}节：")
        label.setFixedWidth(80)
        layout.addWidget(label)

        start_edit = QTimeEdit()
        start_edit.setDisplayFormat("HH:mm")
        start_edit.setTime(start)
        start_edit.setFixedWidth(100)
        start_edit.setMinimumHeight(36)
        layout.addWidget(start_edit)

        layout.addWidget(QLabel(" 至 "))

        end_edit = QTimeEdit()
        end_edit.setDisplayFormat("HH:mm")
        end_edit.setTime(end)
        end_edit.setFixedWidth(100)
        end_edit.setMinimumHeight(36)
        layout.addWidget(end_edit)

        widget.start_edit = start_edit
        widget.end_edit = end_edit
        widget.area = area
        widget.idx = idx

        layout.addStretch()
        return widget

    def _update_buttons_state(self):
        self.btn_add_am.setEnabled(len(self.am_course_times) < 5)
        self.btn_del_am.setEnabled(len(self.am_course_times) > 1)
        self.btn_add_pm.setEnabled(len(self.pm_course_times) < 5)
        self.btn_del_pm.setEnabled(len(self.pm_course_times) > 1)
        if hasattr(self, "btn_add_evening"):
            self.btn_add_evening.setEnabled(len(self.evening_times) < 5)
            self.btn_del_evening.setEnabled(len(self.evening_times) > 1)

    def _add_course_time(self, area):
        try:
            if area == "evening":
                if len(self.evening_times) >= 5:
                    QMessageBox.warning(self, "提示", "晚自习最多5节")
                    return
                if self.evening_times:
                    last_end = self.evening_times[-1][1]
                    new_start = last_end.addSecs(10 * 60)
                    new_end = new_start.addSecs(50 * 60)
                else:
                    new_start = QTime(18, 50)
                    new_end = QTime(19, 50)
                self.evening_times.append((new_start, new_end))
                self._update_time_config_ui()
                return

            if area == "am":
                if len(self.am_course_times) >= 5:
                    QMessageBox.warning(self, "提示", "上午课程最多5节")
                    return
                if self.am_course_times:
                    last_end = self.am_course_times[-1][1]
                    new_start = last_end.addSecs(5 * 60)
                    new_end = new_start.addSecs(45 * 60)
                else:
                    new_start = QTime(8, 0)
                    new_end = QTime(8, 45)
                self.am_course_times.append((new_start, new_end))
            else:
                if len(self.pm_course_times) >= 5:
                    QMessageBox.warning(self, "提示", "下午课程最多5节")
                    return
                if self.pm_course_times:
                    last_end = self.pm_course_times[-1][1]
                    new_start = last_end.addSecs(5 * 60)
                    new_end = new_start.addSecs(45 * 60)
                else:
                    new_start = QTime(14, 0)
                    new_end = QTime(14, 45)
                self.pm_course_times.append((new_start, new_end))
            self._update_time_config_ui()
        except Exception as e:
            logger.error(f"添加课程时间失败: {e}", exc_info=True)

    def _del_course_time(self, area):
        try:
            if area == "evening":
                if len(self.evening_times) <= 1:
                    QMessageBox.warning(self, "提示", "至少保留1节晚自习")
                    return
                self.evening_times.pop()
                self._update_time_config_ui()
                return

            if area == "am":
                if len(self.am_course_times) <= 1:
                    QMessageBox.warning(self, "提示", "至少保留1节上午课程")
                    return
                self.am_course_times.pop()
            else:
                if len(self.pm_course_times) <= 1:
                    QMessageBox.warning(self, "提示", "至少保留1节下午课程")
                    return
                self.pm_course_times.pop()
            self._update_time_config_ui()
        except Exception as e:
            logger.error(f"删除课程时间失败: {e}", exc_info=True)

    def _clear_layout(self, layout):
        while layout.count():
            item = layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

    # ===== 放学时间配置卡片 =====
    def _build_school_over_card(self):
        card = QFrame()
        card.setObjectName("card")
        card.setStyleSheet("QFrame#card { background: white; border-radius: 10px; padding: 20px; }")
        layout = QVBoxLayout(card)

        title = QLabel("🏫 放学/午休时间配置")
        title.setObjectName("card-title")
        layout.addWidget(title)

        hint = QLabel("设置午休时段和放学时间，程序将在这些时间段自动进入屏保模式（已改为壁纸显示）")
        hint.setStyleSheet("color: #666; font-size: 12px; margin-bottom: 8px;")
        layout.addWidget(hint)

        grid = QGridLayout()
        grid.setHorizontalSpacing(15)
        grid.setVerticalSpacing(10)

        grid.addWidget(QLabel("午休开始："), 0, 0)
        self.lunch_start_edit = QTimeEdit()
        self.lunch_start_edit.setDisplayFormat("HH:mm")
        self.lunch_start_edit.setTime(QTime(self.lunch_break_start // 60, self.lunch_break_start % 60))
        self.lunch_start_edit.setFixedWidth(100)
        grid.addWidget(self.lunch_start_edit, 0, 1)

        grid.addWidget(QLabel("午休结束："), 0, 2)
        self.lunch_end_edit = QTimeEdit()
        self.lunch_end_edit.setDisplayFormat("HH:mm")
        self.lunch_end_edit.setTime(QTime(self.lunch_break_end // 60, self.lunch_break_end % 60))
        self.lunch_end_edit.setFixedWidth(100)
        grid.addWidget(self.lunch_end_edit, 0, 3)

        grid.addWidget(QLabel("放学时间："), 0, 4)
        self.school_over_edit = QTimeEdit()
        self.school_over_edit.setDisplayFormat("HH:mm")
        self.school_over_edit.setTime(QTime(self.school_over_time // 60, self.school_over_time % 60))
        self.school_over_edit.setFixedWidth(100)
        grid.addWidget(self.school_over_edit, 0, 5)

        grid.setColumnStretch(6, 1)
        layout.addLayout(grid)

        preset_layout = QHBoxLayout()
        preset_layout.addWidget(QLabel("快速预设："))
        preset_btn = QPushButton("使用默认值 (12:50 午休 / 13:40 结束 / 17:30 放学)")
        preset_btn.clicked.connect(self._set_default_school_over)
        preset_layout.addWidget(preset_btn)
        preset_layout.addStretch()
        layout.addLayout(preset_layout)

        self._school_card = card
        self.content_layout.addWidget(card)

    def _set_default_school_over(self):
        try:
            self.lunch_start_edit.setTime(QTime(DEFAULT_LUNCH_START // 60, DEFAULT_LUNCH_START % 60))
            self.lunch_end_edit.setTime(QTime(DEFAULT_LUNCH_END // 60, DEFAULT_LUNCH_END % 60))
            self.school_over_edit.setTime(QTime(DEFAULT_SCHOOL_OVER // 60, DEFAULT_SCHOOL_OVER % 60))
            QMessageBox.information(self, "提示", "已恢复默认放学时间配置")
        except Exception as e:
            logger.error(f"设置默认放学时间失败: {e}", exc_info=True)

    def _update_school_over_ui(self):
        self.lunch_start_edit.setTime(QTime(self.lunch_break_start // 60, self.lunch_break_start % 60))
        self.lunch_end_edit.setTime(QTime(self.lunch_break_end // 60, self.lunch_break_end % 60))
        self.school_over_edit.setTime(QTime(self.school_over_time // 60, self.school_over_time % 60))

    def _sync_time_from_ui(self):
        try:
            self.zaodu_start = self.zaodu_start_edit.time()
            self.zaodu_end = self.zaodu_end_edit.time()

            try:
                self.hide_seconds = int(self.hide_minute_edit.text())
                self.show_seconds = int(self.show_minute_edit.text())
            except ValueError:
                self.hide_seconds = 60
                self.show_seconds = 60

            new_am = []
            for i in range(self.am_time_layout.count()):
                row = self.am_time_layout.itemAt(i).widget()
                if row and hasattr(row, 'start_edit'):
                    new_am.append((row.start_edit.time(), row.end_edit.time()))
            self.am_course_times = new_am

            new_pm = []
            for i in range(self.pm_time_layout.count()):
                row = self.pm_time_layout.itemAt(i).widget()
                if row and hasattr(row, 'start_edit'):
                    new_pm.append((row.start_edit.time(), row.end_edit.time()))
            self.pm_course_times = new_pm

            if hasattr(self, "evening_time_layout"):
                new_evening = []
                for i in range(self.evening_time_layout.count()):
                    row = self.evening_time_layout.itemAt(i).widget()
                    if row and hasattr(row, 'start_edit'):
                        new_evening.append((row.start_edit.time(), row.end_edit.time()))
                if new_evening:
                    self.evening_times = new_evening

            self.lunch_break_start = self.lunch_start_edit.time().hour() * 60 + self.lunch_start_edit.time().minute()
            self.lunch_break_end = self.lunch_end_edit.time().hour() * 60 + self.lunch_end_edit.time().minute()
            self.school_over_time = self.school_over_edit.time().hour() * 60 + self.school_over_edit.time().minute()

            self.dataset_name = f"{self.grade_combo.currentText()}{self.class_combo.currentText()}"
            self.has_even_week = self.even_week_checkbox.isChecked()

            if self.radio_start_date.isChecked():
                self.week_mode = "start_date"
                self.semester_start_monday = self.start_date_edit.date().toString("yyyy-MM-dd")
            elif self.radio_current_week.isChecked():
                self.week_mode = "current_week"
                self.current_week_number = self.week_number_spin.value()
        except Exception as e:
            logger.error(f"同步时间配置失败: {e}", exc_info=True)

    # ---------- 课表网格 ----------
    def _build_schedule_card(self):
        card = QFrame()
        card.setObjectName("card")
        layout = QVBoxLayout(card)

        title = QLabel("📅 课程录入")
        title.setObjectName("card-title")
        layout.addWidget(title)

        sync_layout = QHBoxLayout()
        self.btn_sync_double = QPushButton("📋 统一单双周（将双周复制为当前单周）")
        self.btn_sync_double.setProperty("role", "secondary")
        self.btn_sync_double.setEnabled(False)
        sync_layout.addWidget(self.btn_sync_double)
        sync_layout.addStretch()
        layout.addLayout(sync_layout)

        self.tab_weeks = QTabWidget()
        self.tab_weeks.setStyleSheet("QTabWidget::pane { border: 1px solid #dce1e8; border-radius: 6px; }")

        self.tab_single = QWidget()
        self.single_layout = QVBoxLayout(self.tab_single)
        self.single_table = QTableWidget()
        self.single_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.single_layout.addWidget(self.single_table)
        self.tab_weeks.addTab(self.tab_single, "单周")

        self.tab_double = QWidget()
        self.double_layout = QVBoxLayout(self.tab_double)
        self.double_table = QTableWidget()
        self.double_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.double_layout.addWidget(self.double_table)
        self.tab_weeks.addTab(self.tab_double, "双周")
        self.tab_weeks.setTabEnabled(1, False)

        layout.addWidget(self.tab_weeks)
        self._schedule_card = card
        self.content_layout.addWidget(card)

    def _refresh_schedule_grid(self):
        try:
            self._sync_time_from_ui()
            self._build_table(self.single_table, self.schedule_single, "单周")
            if self.has_even_week:
                self._build_table(self.double_table, self.schedule_double, "双周")
        except Exception as e:
            logger.error(f"刷新课表网格失败: {e}", exc_info=True)

    def _build_table(self, table, data_dict, week_label):
        try:
            am_count = len(self.am_course_times)
            pm_count = len(self.pm_course_times)
            col_count = 1 + am_count + pm_count

            row_count = 5
            table.setRowCount(row_count)
            table.setColumnCount(col_count)

            headers = ["早读"] + [f"第{i}节" for i in range(1, am_count+1)] + [f"第{i}节" for i in range(am_count+1, am_count+pm_count+1)]
            table.setHorizontalHeaderLabels(headers)

            weekdays = ["周一", "周二", "周三", "周四", "周五"]
            table.setVerticalHeaderLabels(weekdays)

            for r in range(row_count):
                weekday = r + 2
                for c in range(col_count):
                    combo = QComboBox()
                    combo.addItems(self.all_course_names)
                    if data_dict.get(weekday) and c < len(data_dict[weekday]):
                        course = data_dict[weekday][c]
                        if course in self.all_course_names:
                            combo.setCurrentText(course)
                        else:
                            combo.addItem(course)
                            combo.setCurrentText(course)
                    table.setCellWidget(r, c, combo)

            table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
            table.verticalHeader().setSectionResizeMode(QHeaderView.Stretch)
            table.setMinimumHeight(300)
        except Exception as e:
            logger.error(f"构建课表表格失败: {e}", exc_info=True)

    def _collect_current_table_data(self):
        try:
            for r in range(self.single_table.rowCount()):
                weekday = r + 2
                row_data = []
                for c in range(self.single_table.columnCount()):
                    combo = self.single_table.cellWidget(r, c)
                    if combo:
                        row_data.append(combo.currentText())
                    else:
                        row_data.append("")
                self.schedule_single[weekday] = row_data
        except Exception as e:
            logger.error(f"收集课表数据失败: {e}", exc_info=True)

    def _on_double_week_toggled(self, checked):
        self.has_even_week = checked
        self.tab_weeks.setTabEnabled(1, checked)
        self.btn_sync_double.setEnabled(checked)
        if not checked:
            self.tab_weeks.setCurrentIndex(0)

    def _sync_single_to_double(self):
        try:
            self._collect_current_table_data()
            for weekday in range(2, 7):
                self.schedule_double[weekday] = self.schedule_single.get(weekday, [])[:]
            self._build_table(self.double_table, self.schedule_double, "双周")
            self.tab_weeks.setCurrentIndex(1)
            logger.info("已同步单周课表到双周")
            QMessageBox.information(self, "提示", "已成功将单周课表复制到双周！")
        except Exception as e:
            logger.error(f"同步单双周失败: {e}", exc_info=True)

    # ---------- 同步数据 ----------
    def _collect_schedule_data(self):
        try:
            self._collect_current_table_data()
            single_data = self.schedule_single.copy()
            double_data = self.schedule_double.copy()

            if self.has_even_week:
                for r in range(self.double_table.rowCount()):
                    weekday = r + 2
                    row_data = []
                    for c in range(self.double_table.columnCount()):
                        combo = self.double_table.cellWidget(r, c)
                        if combo:
                            row_data.append(combo.currentText())
                        else:
                            row_data.append("")
                    double_data[weekday] = row_data

            return single_data, double_data
        except Exception as e:
            logger.error(f"收集课表数据失败: {e}", exc_info=True)
            return self.schedule_single, self.schedule_double

    # ---------- 生成 JSON ----------
    def _generate_and_save(self):
        try:
            self._sync_time_from_ui()
            single_data, double_data = self._collect_schedule_data()

            def time_to_str(t):
                return t.toString("HH:mm") + ":00"

            hide_min = self.hide_seconds / 60.0
            show_min = self.show_seconds / 60.0

            course_time_configs = []
            course_time_configs.append({
                "course_name": "早读",
                "button_attr": "button_zaodu",
                "start_time": time_to_str(self.zaodu_start),
                "end_time": time_to_str(self.zaodu_end),
                "hide_time": self._calc_time(self.zaodu_start, -hide_min),
                "show_time": self._calc_time(self.zaodu_end, show_min)
            })
            for idx, (s, e) in enumerate(self.am_course_times, 1):
                course_time_configs.append({
                    "course_name": f"第{idx}节课",
                    "button_attr": f"button_{idx}",
                    "start_time": time_to_str(s),
                    "end_time": time_to_str(e),
                    "hide_time": self._calc_time(s, -hide_min),
                    "show_time": self._calc_time(e, show_min)
                })
            pm_start = len(self.am_course_times) + 1
            for idx, (s, e) in enumerate(self.pm_course_times, pm_start):
                course_time_configs.append({
                    "course_name": f"第{idx}节课",
                    "button_attr": f"button_{idx}",
                    "start_time": time_to_str(s),
                    "end_time": time_to_str(e),
                    "hide_time": self._calc_time(s, -hide_min),
                    "show_time": self._calc_time(e, show_min)
                })

            evening_configs = []
            for idx, (s, e) in enumerate(self.evening_times, 1):
                evening_configs.append({
                    "course_name": f"晚自习{idx}",
                    "button_attr": f"button_evening_{idx}",
                    "start_time": time_to_str(s),
                    "end_time": time_to_str(e),
                    "hide_time": self._calc_time(s, -hide_min),
                    "show_time": self._calc_time(e, show_min),
                })

            def build_day_list(courses):
                am_count = len(self.am_course_times)
                pm_count = len(self.pm_course_times)
                if len(courses) < 1 + am_count + pm_count:
                    courses = courses + [""] * (1 + am_count + pm_count - len(courses))
                result = []
                result.append(courses[0])
                result.append("上午")
                result.extend(courses[1:1+am_count])
                result.append("下午")
                result.extend(courses[1+am_count:1+am_count+pm_count])
                return result

            class_dir = {}
            for w in range(2, 7):
                if w in single_data and single_data[w]:
                    class_dir[str(w-1)] = build_day_list(single_data[w])
                else:
                    class_dir[str(w-1)] = ["", "上午"] + [""]*len(self.am_course_times) + ["下午"] + [""]*len(self.pm_course_times)

            class_dir_even = {}
            if self.has_even_week:
                for w in range(2, 7):
                    if w in double_data and double_data[w]:
                        class_dir_even[str(w-1)] = build_day_list(double_data[w])
                    else:
                        class_dir_even[str(w-1)] = ["", "上午"] + [""]*len(self.am_course_times) + ["下午"] + [""]*len(self.pm_course_times)

            all_courses = set()
            for day in class_dir.values():
                all_courses.update(day)
            for day in class_dir_even.values():
                all_courses.update(day)
            all_courses.discard("上午")
            all_courses.discard("下午")
            all_courses.discard("")
            all_courses_list = sorted(list(all_courses))

            grade = self.grade_combo.currentText()
            exam_dates = get_default_exam_dates(grade)
            screensaver_config = {
                "enabled": True,
                "idle_timeout_seconds": 300,
                "display_mode": "fullscreen",
                "show_gaokao_zhongkao": True,
                "show_custom_countdowns": True,
                "gaokao_date": exam_dates["gaokao_date"],
                "zhongkao_date": exam_dates["zhongkao_date"]
            }

            final_data = {
                "class_name": self.dataset_name,
                "semester_start_monday": self.semester_start_monday if self.week_mode == "start_date" else "",
                "week_mode": self.week_mode,
                "current_week_number": self.current_week_number if self.week_mode == "current_week" else 1,
                "all_class_name_list": all_courses_list if all_courses_list else self.all_course_names,
                "class_dir": class_dir,
                "class_dir_even": class_dir_even if self.has_even_week else {},
                "class_timeTable": {
                    "早读": [time_to_str(self.zaodu_start), time_to_str(self.zaodu_end)],
                    "上午": [time_to_str(s) for s, e in self.am_course_times],
                    "下午": [time_to_str(s) for s, e in self.pm_course_times]
                },
                "global_time_config": {
                    "hide_minute": hide_min,
                    "show_minute": show_min
                },
                "course_time_configs": course_time_configs,
                "evening_study_configs": evening_configs,
                "evening_study_enabled": bool(evening_configs),
                "screensaver_config": screensaver_config,
                "lunch_break_start": self.lunch_break_start,
                "lunch_break_end": self.lunch_break_end,
                "school_over_time": self.school_over_time
            }

            data_dir = self.file_utils.get_data_path()
            if self.evening_only and self.existing_schedule_path:
                # 补录晚自习：写回原课表，不能另存成新文件
                filename = self.existing_schedule_path
            else:
                filename = os.path.join(data_dir, f"{self.dataset_name}_schedule.json")
            last_schedule_path = os.path.join(data_dir, "last_schedule_path.json")
            self.file_utils.save_json(filename, final_data)
            self.file_utils.save_json(last_schedule_path, {"last_schedule_path": filename})

            logger.info(f"课表JSON文件已生成：{filename}")
            if self.evening_only:
                self._evening_saved = True
                QMessageBox.information(
                    self, "保存成功",
                    "晚自习时间已保存，原有课程和时间未改动。"
                )
                self.accept()
                return
            QMessageBox.information(self, "成功", f"JSON 文件已生成：\n{filename}\n程序将自动重启。")
            if self.is_used:
                QApplication.quit()
            else:
                from hardware.system_utils import check_and_set_startup
                check_and_set_startup()
                QApplication.quit()
        except Exception as e:
            logger.error(f"生成JSON失败: {e}", exc_info=True)
            QMessageBox.critical(self, "错误", f"生成 JSON 失败：\n{str(e)}")

    def _calc_time(self, base_time, delta_minutes):
        dt = datetime(2000, 1, 1, base_time.hour(), base_time.minute(), 0)
        dt += timedelta(minutes=delta_minutes)
        return dt.strftime("%H:%M:%S")

    # ---------- 底部按钮 ----------
    def _build_bottom_buttons(self):
        bottom_bar = QFrame()
        bottom_bar.setObjectName("bottom-bar")
        layout = QHBoxLayout(bottom_bar)
        layout.setContentsMargins(0, 0, 0, 0)

        self.btn_cancel = QPushButton("取消")
        self.btn_cancel.setProperty("role", "secondary")
        self.btn_cancel.clicked.connect(self.reject)

        self.btn_generate = QPushButton("✅ 生成 JSON 文件")
        self.btn_generate.setProperty("role", "success")
        self.btn_generate.setMinimumHeight(40)

        layout.addStretch()
        layout.addWidget(self.btn_cancel)
        layout.addWidget(self.btn_generate)

        self.content_layout.addWidget(bottom_bar)

    def closeEvent(self, event):
        if self.evening_only:
            event.accept()
            return
        if not self.is_used and not self.btn_generate.isEnabled():
            QApplication.quit()
        event.accept()


if __name__ == "__main__":
    import sys
    from PyQt5.QtWidgets import QApplication
    app = QApplication(sys.argv)
    win = ScheduleCreatorWindow(is_used=False, parent=None, modal=False)
    win.setWindowFlags(Qt.Window | Qt.FramelessWindowHint)
    win.show()
    sys.exit(app.exec_())