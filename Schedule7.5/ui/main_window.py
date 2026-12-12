"""
ui/main_window.py - 主课表显示窗口（竖版）
基于备份文件，保留原始窗口位置逻辑，合并新功能：
- 壁纸引擎集成
- 移除放学屏保（Screensaver）
- 换课下拉框
- 壁纸文字前缀优化
- 移除课前倒计时壁纸触发
增加日志记录
"""
import sys
import os
import json
from datetime import datetime

from PyQt5.QtWidgets import (
    QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QGridLayout,
    QLabel, QPushButton, QInputDialog, QMessageBox, QApplication, QDesktopWidget,
    QDialog, QMenu, QAction, QSystemTrayIcon
)
from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtGui import QFont, QIcon

from ui.base_window import BaseWindow
from ui.theme_manager import ThemeManager
from ui.dialogs import (
    SwitchWeekdayDialog, SwapCourseDialog, SwapWithDayDialog, TomorrowScheduleDialog,
)
from ui.tray_utils import hide_from_taskbar
from core.schedule_manager import ScheduleManager
from core.config_manager import ConfigManager
from core.wallpaper_engine import WallpaperEngine
from config import DEFAULT_COURSE_NAMES, DEFAULT_SCREENSAVER_CONFIG, CourseTimeConfig, COURSE_TIME_CONFIGS

from core.power_scheduler import PowerScheduler
from ui.shutdown_dialog import ShutdownDialog
from ui.idle_autoclose import IdleAutoClose
from utils.logger import get_logger

logger = get_logger(__name__)


class MainWindow(QMainWindow, BaseWindow):
    """主课表窗口 - 竖版，支持动态自适应"""

    def __init__(self, schedule_data=None, parent=None):
        super().__init__(parent)
        self.logger = logger  # 便于子方法使用

        # ========== 数据解析 ==========
        self.schedule_data = schedule_data or {}
        self.class_name = self.schedule_data.get('class_name', '未知班级')
        self.all_class_name_list = self.schedule_data.get('all_class_name_list', list(DEFAULT_COURSE_NAMES))
        # 基线：课表文件里的原始数据。只有"更换所有周"才会修改它并落盘。
        self._base_class_dir = {int(k): list(v) for k, v in self.schedule_data.get('class_dir', {}).items()}
        self._base_class_dir_even = {int(k): list(v) for k, v in self.schedule_data.get('class_dir_even', {}).items()}
        # 视图：基线 + 今天的临时覆盖。界面显示与"当前课程"判定都用它。
        self.class_dir = {k: list(v) for k, v in self._base_class_dir.items()}
        self.class_dir_even = {k: list(v) for k, v in self._base_class_dir_even.items()}
        self.semester_start_monday = self.schedule_data.get('semester_start_monday', None)
        self.course_time_configs = self.schedule_data.get('course_time_configs', [])

        # ========== 读取课程数量 ==========
        class_timeTable = self.schedule_data.get('class_timeTable', {})
        self.am_count = len(class_timeTable.get('上午', []))
        self.pm_count = len(class_timeTable.get('下午', []))
        self.total_courses = 1 + self.am_count + self.pm_count

        # ========== 从 ConfigManager 读取屏保配置（保留配置，但屏保功能已移除） ==========
        config_manager = ConfigManager()
        config = config_manager.get_config()
        self.screensaver_config = config.get('screensaver_config')
        if not self.screensaver_config:
            self.screensaver_config = self.schedule_data.get('screensaver_config', DEFAULT_SCREENSAVER_CONFIG)

        # ========== 构建课程时间配置对象列表 ==========
        self._course_time_configs_objs = []
        if self.course_time_configs:
            for cfg in self.course_time_configs:
                obj = CourseTimeConfig(
                    course_name=cfg.get("course_name", ""),
                    button_attr=cfg.get("button_attr", ""),
                    flash_time=cfg.get("hide_time", ""),
                    start_time=cfg.get("start_time", ""),
                    end_time=cfg.get("end_time", "")
                )
                obj.recover_time = cfg.get("show_time", None)
                self._course_time_configs_objs.append(obj)
        else:
            self._course_time_configs_objs = list(COURSE_TIME_CONFIGS)

        # ========== 状态变量 ==========
        config_mgr = ConfigManager()
        override, is_valid = config_mgr.get_display_week_override()
        if is_valid and override > 0 and override <= 7:
            self.week = override
            self._is_custom_week = True
            self._custom_week = override
            logger.info(f"竖版窗口使用手动覆盖星期：{override}（今日有效）")
        else:
            self.week = datetime.now().isocalendar()[2]
            self._is_custom_week = False
            self._custom_week = self.week

        self.is_even_week = ScheduleManager.calc_is_even_week(self.schedule_data)
        self._actual_week = datetime.now().isocalendar()[2]

        # ========== 叠加"仅当天"的换课覆盖（当天内重启仍然有效） ==========
        self._apply_daily_changes()
        self.schedule_data["class_dir"] = {str(k): v for k, v in self.class_dir.items()}
        if self.class_dir_even:
            self.schedule_data["class_dir_even"] = {str(k): v for k, v in self.class_dir_even.items()}

        # ========== 跨天检测：过了 0 点自动作废昨日覆盖 ==========
        self._today_marker = datetime.now().date()
        self._day_rollover_timer = QTimer(self)
        self._day_rollover_timer.timeout.connect(self._check_day_rollover)
        self._day_rollover_timer.start(30000)

        self.is_maximized = False
        self._is_flashing = False
        self.current_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self.current_time_ = self.current_time.split(" ")[1]

        # ========== 自适应参数 ==========
        self.word_size = 45
        self.button_width = 180
        self.button_height = 90
        self.time_label_font_size = 20
        self.time_label_width = 180
        self.time_label_height = 60

        # ========== 壁纸引擎 ==========
        self.wallpaper_engine = WallpaperEngine()
        self.last_set_course = None

        # ========== UI初始化 ==========
        self._init_module()

        # ========== 加载当前日期的课表 ==========
        self._reload_current_day_schedule()

        # ========== 定时器 ==========
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.update_time)
        self.timer.start(1000)

        # ========== 窗口缩放事件 ==========
        self.resizeEvent = self.on_window_resize

        # ========== 电源调度器初始化 ==========
        self.power_scheduler = PowerScheduler()
        self.postpone_timer = QTimer(self)
        self.power_scheduler.set_delay_timer(self.postpone_timer)
        self.power_scheduler.request_shutdown.connect(self._on_shutdown_requested)
        self.power_scheduler.start()
        self._shutdown_dialog = None

        self.last_wallpaper_text = None

        # 设置按钮星号刷新定时器
        self._setup_star_timer()

        # 8.0：主窗口只留托盘图标，不留任务栏按钮
        self._taskbar_hidden = False
        self._setup_tray_icon()

        # 8.0：到点检查是否进入晚自习，自动换成横版主窗口
        self._evening_timer = QTimer(self)
        self._evening_timer.timeout.connect(self._check_evening_enter)
        self._evening_timer.start(5000)

        # 【修复】收到消息时立即更新设置按钮星号
        try:
            from network.network_manager import NetworkManager
            network_mgr = NetworkManager()
            network_mgr.message_received.connect(self._update_setting_button_star)
            logger.debug("[主窗口] 已连接网络消息信号，用于实时更新星号")
        except Exception as e:
            logger.warning(f"[主窗口] 连接网络消息信号失败：{e}")

        logger.info(f"竖版主窗口初始化完成，班级：{self.class_name}，当前星期：{self.week}")

    # ----------------- UI初始化 -----------------
    def _init_module(self):
        self.setWindowTitle('Wwx 自动课表8.0')
        self.setWindowIcon(QIcon(self._get_resource_path('icon.ico')))
        self.setStyleSheet(self.theme_manager.get_background_style())
        self.setWindowOpacity(1.0)

        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)

        # 自定义标题栏
        self.title_bar = QWidget()
        self.title_bar.setFixedHeight(30)
        self.title_bar.setStyleSheet(self.theme_manager.get_title_bar_style())

        self.title_layout = QHBoxLayout(self.title_bar)
        self.title_layout.setContentsMargins(5, 0, 5, 0)
        self.title_layout.setSpacing(5)

        self.title_label = QLabel("Wwx 自动课表8.0")
        self.title_label.setStyleSheet(self.theme_manager.get_title_label_style())
        self.title_layout.addWidget(self.title_label)

        self.title_layout.addStretch()

        self.min_btn = QPushButton("—")
        self.min_btn.setFixedSize(25, 25)
        self.min_btn.setStyleSheet(self.theme_manager.get_normal_btn_style())
        self.min_btn.setToolTip("隐藏到托盘（托盘图标可恢复）")
        self.min_btn.clicked.connect(self._hide_to_tray)
        self.title_layout.addWidget(self.min_btn)

        self.close_btn = QPushButton("×")
        self.close_btn.setFixedSize(25, 25)
        self.close_btn.setStyleSheet(self.theme_manager.get_normal_btn_style())
        self.close_btn.setToolTip("隐藏到托盘（托盘菜单可退出程序）")
        self.close_btn.clicked.connect(self.close)
        self.title_layout.addWidget(self.close_btn)

        # 主布局
        self.central_widget = QWidget()
        self.setCentralWidget(self.central_widget)
        self.main_vlayout = QVBoxLayout(self.central_widget)
        self.main_vlayout.setContentsMargins(0, 0, 0, 0)
        self.main_vlayout.setSpacing(0)

        self.main_vlayout.addWidget(self.title_bar)

        self.grid_layout = QGridLayout()
        self.grid_layout.setSpacing(1)
        self.main_vlayout.addLayout(self.grid_layout)

        # 窗口拖动
        self.drag_pos = None
        self.title_bar.mousePressEvent = self._on_title_bar_press
        self.title_bar.mouseMoveEvent = self._on_title_bar_move

        # 计算自适应参数和窗口尺寸
        self._calculate_total_rows()
        self.calc_adaptive_params()
        self._adjust_window_size()

        # 时间标签 - 使用瘦金体
        self.time_label = QLabel("")
        self.time_label.setAlignment(Qt.AlignCenter)
        self.time_label.setFont(self.theme_manager.get_font(self.time_label_font_size))
        self.time_label.setFixedSize(self.time_label_width, self.time_label_height)
        self.grid_layout.addWidget(self.time_label, 0, 0)

        # 创建按钮（后续在 _reload_current_day_schedule 中重新创建）
        self._make_button()
        self._make_shouzuoye()

    def _calculate_total_rows(self):
        self.total_rows = 4 + self.am_count + self.pm_count

    def _adjust_window_size(self):
        """完全自动计算窗口尺寸，不依赖任何保存的配置"""
        screen_rect = QDesktopWidget().availableGeometry()

        window_height = screen_rect.height()

        total_rows_including_set = self.total_rows + 1
        available_for_buttons = window_height - 30 - 10
        self.button_height = max(40, int(available_for_buttons / total_rows_including_set * 0.95))

        button_width = int(self.button_height * 2.1)

        MARGIN_RATIO = 0.01
        margin = int(screen_rect.width() * MARGIN_RATIO)
        margin = max(8, min(60, margin))

        window_width = button_width + margin * 2

        x = screen_rect.width() - window_width
        y = 0
        self.setGeometry(x, y, window_width, window_height)

        logger.info(f"自动适配：屏幕{screen_rect.width()}×{screen_rect.height()}，"
                    f"内边距{margin}px，窗口{window_width}×{window_height}")

        self.calc_adaptive_params()

        config_manager = ConfigManager()
        config_manager.set_window_geometry(
            self.width(), self.height(), self.x(), self.y(), self.word_size
        )

    def calc_adaptive_params(self):
        """根据当前窗口尺寸计算按钮大小"""
        try:
            available_height = self.height() - 30
            total_rows_including_set = self.total_rows + 1
            self.button_height = max(40, int(available_height / total_rows_including_set * 1.05))

            screen_rect = QDesktopWidget().availableGeometry()
            MARGIN_RATIO = 0.01
            margin = max(8, min(60, int(screen_rect.width() * MARGIN_RATIO)))
            available_width = self.width() - margin * 2

            self.button_width = min(int(self.button_height * 2.1), available_width)

            self.time_label_font_size = max(20, int(self.button_height * 0.35))
            self.time_label_width = int(self.button_width * 0.9)
            self.time_label_height = int(self.button_height * 0.7)
            self.word_size = max(12, int(self.button_height * 0.5))
        except Exception as e:
            logger.error(f"计算自适应参数失败: {e}", exc_info=True)

    def on_window_resize(self, event):
        try:
            self.calc_adaptive_params()

            if hasattr(self, 'time_label') and self.time_label:
                self.time_label.setFont(self.theme_manager.get_font(self.time_label_font_size))
                self.time_label.setFixedSize(self.time_label_width, self.time_label_height)

            for btn_attr in self._get_all_course_button_attrs():
                btn = getattr(self, btn_attr, None)
                if btn:
                    btn.setFixedSize(self.button_width, self.button_height)
                    btn.setFont(self.theme_manager.get_font(self.word_size))

            am_pm_btn_height = int(self.button_height * 0.5)
            am_pm_btn_width = self.button_width
            am_pm_font_size = max(12, int(self.word_size * 0.6))
            if hasattr(self, 'button_am') and self.button_am:
                self.button_am.setFixedSize(am_pm_btn_width, am_pm_btn_height)
                self.button_am.setFont(self.theme_manager.get_font(am_pm_font_size))
            if hasattr(self, 'button_pm') and self.button_pm:
                self.button_pm.setFixedSize(am_pm_btn_width, am_pm_btn_height)
                self.button_pm.setFont(self.theme_manager.get_font(am_pm_font_size))

            set_btn_height = int(self.button_height * 0.6)
            set_btn_width = self.button_width
            set_btn_font_size = max(14, int(self.word_size * 0.5))
            if hasattr(self, 'button_set') and self.button_set:
                self.button_set.setFixedSize(set_btn_width, set_btn_height)
                self.button_set.setFont(self.theme_manager.get_font(set_btn_font_size))

            super().resizeEvent(event)
        except Exception as e:
            logger.error(f"窗口缩放处理失败: {e}", exc_info=True)

    def _get_all_course_button_attrs(self):
        attrs = ['button_zaodu']
        for i in range(1, self.am_count + self.pm_count + 1):
            attrs.append(f'button_{i}')
        return attrs

    # ----------------- 标题栏拖动 -----------------
    def _on_title_bar_press(self, event):
        if event.button() == Qt.LeftButton:
            self.drag_pos = event.globalPos() - self.frameGeometry().topLeft()
            event.accept()

    def _on_title_bar_move(self, event):
        if event.buttons() == Qt.LeftButton and self.drag_pos is not None:
            self.move(event.globalPos() - self.drag_pos)
            event.accept()

    # ----------------- 按钮创建 -----------------
    def _make_button(self):
        """创建课程按钮（显示完整课程名称）"""
        try:
            if self.week > 5:
                self._create_empty_buttons()
                return

            active_dir = self.class_dir_even if self.is_even_week else self.class_dir
            class_list = active_dir.get(self.week, [])
            if not class_list and self.is_even_week:
                class_list = self.class_dir.get(self.week, [])
            list_len = len(class_list)

            am_sep = "上午"
            pm_sep = "下午"
            am_idx = class_list.index(am_sep) if (list_len > 1 and am_sep in class_list) else 1
            pm_idx = class_list.index(pm_sep) if (list_len > am_idx + 1 and pm_sep in class_list) else (am_idx + 6)

            zaodu = class_list[0] if list_len > 0 else ""
            am_courses = class_list[am_idx + 1: pm_idx] if pm_idx > am_idx + 1 else []
            pm_courses = class_list[pm_idx + 1:] if pm_idx < list_len - 1 else []

            am_courses_fixed = (am_courses + [""] * self.am_count)[:self.am_count]
            pm_courses_fixed = (pm_courses + [""] * self.pm_count)[:self.pm_count]

            normal_btn_font = self.theme_manager.get_font(self.word_size)
            am_pm_btn_font = self.theme_manager.get_font(18)

            def get_direction(row):
                return (0, 0, 1, 1) if row % 2 == 0 else (1, 0, 0, 1)

            def create_course_btn(text, style, font, click_func, direction, variant,
                                  period_idx=None, class_pos=None):
                btn = QPushButton(text if text else " ")
                btn.setStyleSheet(style)
                btn.setFont(font)
                btn.setFixedSize(self.button_width, self.button_height)
                btn.clicked.connect(lambda: click_func(btn))
                btn.direction = direction
                btn.active_variant = variant
                btn.full_text = text
                # 7.8：把"这是第几节 / 对应班级列表第几个位置"钉在按钮上，
                # 改课时按位置改，不再按课程名找第一个。
                btn.period_idx = period_idx
                btn.class_list_pos = class_pos
                btn.weekday = self.week
                btn.period_cfg = (
                    self._course_time_configs_objs[period_idx]
                    if period_idx is not None and 0 <= period_idx < len(self._course_time_configs_objs)
                    else None
                )
                return btn

            row = 1

            # 早读
            dir_ = get_direction(row)
            self.button_zaodu = create_course_btn(
                zaodu,
                self.theme_manager.get_normal_btn_style(dir_),
                normal_btn_font,
                self._change_but_name,
                dir_,
                1,
                period_idx=0,
                class_pos=0,
            )
            self.grid_layout.addWidget(self.button_zaodu, row, 0)
            row += 1

            # 上午分隔
            self.button_am = QPushButton("上午")
            self.button_am.setStyleSheet(self.theme_manager.get_am_pm_btn_style())
            self.button_am.setFont(am_pm_btn_font)
            am_pm_height = int(self.button_height * 0.5)
            self.button_am.setFixedSize(self.button_width, am_pm_height)
            self.button_am.clicked.connect(self.for_am)
            self.grid_layout.addWidget(self.button_am, row, 0)
            row += 1

            # 上午课程
            for i in range(self.am_count):
                dir_ = get_direction(row)
                btn = create_course_btn(
                    am_courses_fixed[i],
                    self.theme_manager.get_normal_btn_style(dir_),
                    normal_btn_font,
                    self._change_but_name,
                    dir_,
                    1,
                    period_idx=i + 1,
                    class_pos=am_idx + i + 1,
                )
                setattr(self, f"button_{i + 1}", btn)
                self.grid_layout.addWidget(btn, row, 0)
                row += 1

            # 下午分隔
            self.button_pm = QPushButton("下午")
            self.button_pm.setStyleSheet(self.theme_manager.get_am_pm_btn_style())
            self.button_pm.setFont(am_pm_btn_font)
            self.button_pm.setFixedSize(self.button_width, am_pm_height)
            self.button_pm.clicked.connect(self.for_pm)
            self.grid_layout.addWidget(self.button_pm, row, 0)
            row += 1

            # 下午课程
            for i in range(self.pm_count):
                dir_ = get_direction(row)
                btn = create_course_btn(
                    pm_courses_fixed[i],
                    self.theme_manager.get_normal_btn_style(dir_),
                    normal_btn_font,
                    self._change_but_name,
                    dir_,
                    1,
                    period_idx=self.am_count + i + 1,
                    class_pos=pm_idx + i + 1,
                )
                setattr(self, f"button_{self.am_count + i + 1}", btn)
                self.grid_layout.addWidget(btn, row, 0)
                row += 1

            self._last_row = row

            self.time_label.setText(datetime.now().strftime("%H:%M:%S"))
            self.time_label.setFont(self.theme_manager.get_font(self.time_label_font_size))
        except Exception as e:
            logger.error(f"创建课程按钮失败: {e}", exc_info=True)

    def _create_empty_buttons(self):
        """周末创建空按钮"""
        try:
            normal_btn_font = self.theme_manager.get_font(self.word_size)
            am_pm_btn_font = self.theme_manager.get_font(18)

            def get_direction(row):
                return (0, 0, 1, 1) if row % 2 == 0 else (1, 0, 0, 1)

            row = 1

            dir_ = get_direction(row)
            self.button_zaodu = QPushButton(" ")
            self.button_zaodu.setStyleSheet(self.theme_manager.get_normal_btn_style(dir_))
            self.button_zaodu.setFont(normal_btn_font)
            self.button_zaodu.setFixedSize(self.button_width, self.button_height)
            self.button_zaodu.setEnabled(False)
            self.grid_layout.addWidget(self.button_zaodu, row, 0)
            row += 1

            self.button_am = QPushButton("上午")
            self.button_am.setStyleSheet(self.theme_manager.get_am_pm_btn_style())
            self.button_am.setFont(am_pm_btn_font)
            am_pm_height = int(self.button_height * 0.5)
            self.button_am.setFixedSize(self.button_width, am_pm_height)
            self.button_am.clicked.connect(self.for_am)
            self.grid_layout.addWidget(self.button_am, row, 0)
            row += 1

            for i in range(self.am_count):
                dir_ = get_direction(row)
                btn = QPushButton(" ")
                btn.setStyleSheet(self.theme_manager.get_normal_btn_style(dir_))
                btn.setFont(normal_btn_font)
                btn.setFixedSize(self.button_width, self.button_height)
                btn.setEnabled(False)
                setattr(self, f"button_{i + 1}", btn)
                self.grid_layout.addWidget(btn, row, 0)
                row += 1

            self.button_pm = QPushButton("下午")
            self.button_pm.setStyleSheet(self.theme_manager.get_am_pm_btn_style())
            self.button_pm.setFont(am_pm_btn_font)
            self.button_pm.setFixedSize(self.button_width, am_pm_height)
            self.button_pm.clicked.connect(self.for_pm)
            self.grid_layout.addWidget(self.button_pm, row, 0)
            row += 1

            for i in range(self.pm_count):
                dir_ = get_direction(row)
                btn = QPushButton(" ")
                btn.setStyleSheet(self.theme_manager.get_normal_btn_style(dir_))
                btn.setFont(normal_btn_font)
                btn.setFixedSize(self.button_width, self.button_height)
                btn.setEnabled(False)
                setattr(self, f"button_{self.am_count + i + 1}", btn)
                self.grid_layout.addWidget(btn, row, 0)
                row += 1

            self._last_row = row

            self.time_label.setText("🎉 周末愉快 🎉")
            self.time_label.setFont(self.theme_manager.get_font(self.time_label_font_size))
        except Exception as e:
            logger.error(f"创建周末空按钮失败: {e}", exc_info=True)

    def _make_shouzuoye(self):
        try:
            self.button_set = QPushButton("设置")
            self.button_set.setStyleSheet(self.theme_manager.get_am_pm_btn_style())
            set_btn_height = int(self.button_height * 0.6)
            set_btn_width = self.button_width
            set_btn_font_size = max(14, int(self.word_size * 0.5))
            self.button_set.setFont(self.theme_manager.get_font(set_btn_font_size))
            self.button_set.setFixedSize(set_btn_width, set_btn_height)
            self.button_set.clicked.connect(self._set)
            self.grid_layout.addWidget(self.button_set, self._last_row, 0)
        except Exception as e:
            logger.error(f"创建设置按钮失败: {e}", exc_info=True)

    # ----------------- 上午按钮：弹出菜单 -----------------
    def for_am(self):
        """点击上午按钮弹出菜单"""
        try:
            menu = QMenu(self)
            menu.setStyleSheet("""
                QMenu {
                    background-color: #f5f7fa;
                    border: 1px solid #dce1e8;
                    border-radius: 6px;
                    padding: 4px;
                }
                QMenu::item {
                    padding: 8px 25px;
                    border-radius: 4px;
                    font-size: 14px;
                }
                QMenu::item:selected {
                    background-color: #4a90d9;
                    color: white;
                }
            """)

            action_switch = QAction("📅 切换课表日期（立即生效）", self)
            action_switch.triggered.connect(self._switch_weekday)
            menu.addAction(action_switch)

            action_swap = QAction("🔁 本周调课（两天互换，仅本周）", self)
            action_swap.triggered.connect(self._replace_course)
            menu.addAction(action_swap)

            action_homework = QAction("📝 查看今日作业 / 次日课程", self)
            action_homework.triggered.connect(self._open_homework)
            menu.addAction(action_homework)

            menu.exec_(self.button_am.mapToGlobal(self.button_am.rect().bottomLeft()))
        except Exception as e:
            logger.error(f"上午菜单弹出失败: {e}", exc_info=True)

    def _switch_weekday(self):
        try:
            dialog = SwitchWeekdayDialog(self.week, self)
            if dialog.exec_() == QDialog.Accepted:
                new_weekday = dialog.get_selected_weekday()
                if new_weekday != self.week:
                    ConfigManager().set_display_week_override(new_weekday)
                    self.week = new_weekday
                    self._is_custom_week = True
                    self._custom_week = new_weekday
                    self._reload_current_day_schedule()
                    self.refresh_wallpaper_now(force=True)
                    logger.info(f"切换课表日期至：{new_weekday}")
        except Exception as e:
            logger.error(f"切换星期失败: {e}", exc_info=True)

    def _replace_course(self):
        """上午菜单：本周调课（两天互换），只改本周视图，不写课表文件。"""
        try:
            dialog = SwapWithDayDialog(
                self.week,
                self.class_dir,
                self.class_dir_even,
                self.is_even_week,
                parent=self,
            )
            if dialog.exec_() == QDialog.Accepted:
                result = dialog.get_result()
                if result:
                    self._apply_weekly_swap(*result)
        except Exception as e:
            logger.error(f"本周调课失败: {e}", exc_info=True)

    def _apply_weekly_swap(self, src_wd, src_pos, src_course, dst_wd, dst_pos, dst_course):
        try:
            # 视图先换，再写本周覆盖（重启后也能恢复）
            target = self.class_dir_even if self.is_even_week else self.class_dir
            src_list = target.get(src_wd) or []
            dst_list = target.get(dst_wd) or []
            if src_pos < len(src_list):
                src_list[src_pos] = dst_course
            if dst_pos < len(dst_list):
                dst_list[dst_pos] = src_course

            mgr = ConfigManager()
            mgr.add_weekly_change(src_wd, src_course, dst_course,
                                  self.is_even_week, index=src_pos)
            mgr.add_weekly_change(dst_wd, dst_course, src_course,
                                  self.is_even_week, index=dst_pos)

            self.schedule_data["class_dir"] = {str(k): v for k, v in self.class_dir.items()}
            if self.class_dir_even:
                self.schedule_data["class_dir_even"] = {str(k): v for k, v in self.class_dir_even.items()}

            self._reload_current_day_schedule()
            self.refresh_wallpaper_now(force=True)
            QMessageBox.information(
                self, "本周调课成功",
                f"已把 {self.week_name_of(src_wd)} 的「{src_course}」和 "
                f"{self.week_name_of(dst_wd)} 的「{dst_course}」互换。\n"
                "只持续本周，下周自动恢复。"
            )
        except Exception as e:
            logger.error(f"本周调课应用失败: {e}", exc_info=True)
            QMessageBox.warning(self, "调课失败", f"调课没有保存成功：{e}")

    @staticmethod
    def week_name_of(weekday):
        names = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]
        return names[weekday - 1] if 1 <= weekday <= 7 else f"星期{weekday}"

    def _swap_course(self, weekday_idx, old_course, new_course, index=None):
        try:
            if weekday_idx in self.class_dir:
                self._replace_at(self.class_dir[weekday_idx], old_course, new_course, index)

            if weekday_idx in self.class_dir_even:
                self._replace_at(self.class_dir_even[weekday_idx], old_course, new_course, index)

            # 该路径属于"永久修改"，基线同步更新，否则随后保存时会被基线覆盖丢失
            for base in (self._base_class_dir, self._base_class_dir_even):
                if weekday_idx in base:
                    self._replace_at(base[weekday_idx], old_course, new_course, index)

            self._save_current_schedule()

            self.schedule_data["class_dir"] = {str(k): v for k, v in self.class_dir.items()}
            if self.class_dir_even:
                self.schedule_data["class_dir_even"] = {str(k): v for k, v in self.class_dir_even.items()}

            self.refresh_wallpaper_now(force=True)

            weekdays = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]
            logger.info(f"已成功将{weekdays[weekday_idx - 1]}的「{old_course}」替换为「{new_course}」")
            QMessageBox.information(
                self,
                "成功",
                f"已成功将{weekdays[weekday_idx - 1]}的「{old_course}」替换为「{new_course}」"
            )
        except Exception as e:
            logger.error(f"交换课程失败: {e}", exc_info=True)

    def _open_homework(self):
        try:
            from ui.homework_window import open_homework_window
            open_homework_window(self, owner=self)
        except Exception as e:
            logger.error(f"打开作业窗口失败: {e}", exc_info=True)
            QMessageBox.warning(self, "打开失败", f"无法打开作业窗口：{e}")

    def _open_homework_for_subject(self, subject):
        try:
            from ui.homework_window import open_homework_window
            open_homework_window(self, focus_subject=subject, owner=self)
        except Exception as e:
            logger.error(f"打开 {subject} 作业失败: {e}", exc_info=True)
            QMessageBox.warning(self, "打开失败", f"无法打开作业窗口：{e}")

    # ----------------- 下午按钮：随机换色 -----------------
    def for_pm(self):
        try:
            self.theme_manager.randomize_theme()
            self.refresh_all_styles()
            logger.info("已更换主题配色")
            QMessageBox.information(self, "🎨 色彩已更新", "已更换主题配色！", QMessageBox.Ok)
        except Exception as e:
            logger.error(f"随机换色失败: {e}", exc_info=True)

    def refresh_all_styles(self):
        try:
            self.setStyleSheet(self.theme_manager.get_background_style())

            self.title_bar.setStyleSheet(self.theme_manager.get_title_bar_style())
            self.title_label.setStyleSheet(self.theme_manager.get_title_label_style())
            self.min_btn.setStyleSheet(self.theme_manager.get_normal_btn_style())
            self.close_btn.setStyleSheet(self.theme_manager.get_normal_btn_style())

            for btn_attr in self._get_all_course_button_attrs():
                btn = getattr(self, btn_attr, None)
                if btn:
                    direction = getattr(btn, 'direction', (0, 0, 1, 1))
                    variant = getattr(btn, 'active_variant', 1)
                    started = getattr(btn, "is_past", False)
                    cfg = getattr(btn, "period_cfg", None)
                    if not started and cfg is not None:
                        try:
                            now = datetime.now()
                            h, m = map(int, cfg.start_time.split(":")[:2])
                            started = now.hour * 60 + now.minute >= h * 60 + m
                        except Exception:
                            started = False
                    if started:
                        btn.setStyleSheet(self.theme_manager.get_active_btn_style(direction, variant))
                    else:
                        btn.setStyleSheet(self.theme_manager.get_normal_btn_style(direction))

            if hasattr(self, 'button_am') and self.button_am:
                self.button_am.setStyleSheet(self.theme_manager.get_am_pm_btn_style())
            if hasattr(self, 'button_pm') and self.button_pm:
                self.button_pm.setStyleSheet(self.theme_manager.get_am_pm_btn_style())
            if hasattr(self, 'button_set') and self.button_set:
                self.button_set.setStyleSheet(self.theme_manager.get_am_pm_btn_style())
            self.repaint()
        except Exception as e:
            logger.error(f"刷新样式失败: {e}", exc_info=True)

    # ----------------- 换课（点击按钮换课，下拉框选择） -----------------
    def _is_past_period(self, button) -> bool:
        """这节课是否已经结束（已过课程点击 = 配作业，而不是换课）。"""
        try:
            cfg = getattr(button, "period_cfg", None)
            if cfg is None:
                return False
            now = datetime.now()
            end_h, end_m = map(int, cfg.end_time.split(":")[:2])
            return now.hour * 60 + now.minute > end_h * 60 + end_m
        except Exception:
            return False

    def _change_but_name(self, button):
        try:
            old_text = button.full_text if hasattr(button, 'full_text') else button.text()
            if not old_text or old_text == " ":
                return

            # 已过课程：不再换课，直接打开该科的当日作业配置
            if self._is_past_period(button):
                self._open_homework_for_subject(old_text)
                return

            course_list = self.all_class_name_list[:]
            course_list = [c for c in course_list if c and c.strip()]
            course_list = list(dict.fromkeys(course_list))

            if not course_list:
                QMessageBox.warning(self, "提示", "没有可选的课程，请先在课表中添加课程。")
                return

            # 15 秒无操作自动关闭：避免误触后窗口一直挡在屏幕中央
            input_dialog = QInputDialog(self)
            input_dialog.setWindowTitle(f"修改 {self.week_name()} 第 {button.period_idx} 节")
            input_dialog.setLabelText("请选择新的课程：")
            input_dialog.setComboBoxItems(course_list)
            input_dialog.setComboBoxEditable(False)
            input_dialog.setOkButtonText("确定")
            input_dialog.setCancelButtonText("取消")
            IdleAutoClose(input_dialog, 15)
            if input_dialog.exec_() != QDialog.Accepted:
                return
            change_name = input_dialog.textValue()

            if not change_name or change_name == old_text:
                return

            weekday = self.week
            class_pos = getattr(button, "class_list_pos", None)
            msg_box = QMessageBox(self)
            msg_box.setWindowTitle("换课范围")
            msg_box.setText("请选择换课范围：")
            btn_today = msg_box.addButton("仅更换当天", QMessageBox.YesRole)
            btn_all = msg_box.addButton("更换所有周的同一天", QMessageBox.NoRole)
            msg_box.addButton("取消", QMessageBox.RejectRole)
            IdleAutoClose(msg_box, 15)
            msg_box.exec_()

            clicked = msg_box.clickedButton()
            if clicked == btn_today:
                self._replace_course_scope(
                    weekday, old_text, change_name, scope="today_only", index=class_pos
                )
            elif clicked == btn_all:
                self._replace_course_scope(
                    weekday, old_text, change_name, scope="all_weeks", index=class_pos
                )
            else:
                return

            button.setText(change_name)
            button.full_text = change_name
            self.refresh_wallpaper_now(force=True)
        except Exception as e:
            logger.error(f"修改课程名失败: {e}", exc_info=True)

    def week_name(self):
        names = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]
        return names[self.week - 1] if 1 <= self.week <= 7 else f"星期{self.week}"

    def _replace_at(self, day_list, old_name, new_name, index=None):
        """按位置替换；没有位置信息时才退回"第一个同名课"（兼容旧覆盖记录）。"""
        if not isinstance(day_list, list):
            return False
        if index is not None and 0 <= index < len(day_list):
            if day_list[index] == old_name or day_list[index] not in ("上午", "下午"):
                day_list[index] = new_name
                return True
            return False
        for i, value in enumerate(day_list):
            if value == old_name:
                day_list[i] = new_name
                return True
        return False

    def _replace_course_scope(self, weekday, old_name, new_name,
                              scope="today_only", index=None):
        try:
            if scope == "today_only":
                # 只改"视图"（今天看到的画面），并把改动记进 config.json 的当日覆盖。
                # 绝不写课表文件 —— 这就是"下周自动恢复原课程"的关键。
                target = self.class_dir_even if self.is_even_week else self.class_dir
                if weekday in target:
                    self._replace_at(target[weekday], old_name, new_name, index)
                elif weekday in self.class_dir:
                    self._replace_at(self.class_dir[weekday], old_name, new_name, index)
                ConfigManager().add_daily_change(
                    weekday, old_name, new_name, self.is_even_week, index=index
                )
            elif scope == "all_weeks":
                # 基线 + 视图一起改，然后落盘（永久生效）
                for day_map in (self.class_dir, self.class_dir_even,
                                self._base_class_dir, self._base_class_dir_even):
                    if weekday in day_map:
                        self._replace_at(day_map[weekday], old_name, new_name, index)
                self._save_current_schedule()

            self.schedule_data["class_dir"] = {str(k): v for k, v in self.class_dir.items()}
            if self.class_dir_even:
                self.schedule_data["class_dir_even"] = {str(k): v for k, v in self.class_dir_even.items()}

            self.refresh_wallpaper_now(force=True)
            logger.info(f"替换课程范围：{scope}，{old_name} -> {new_name}（index={index}）")
        except Exception as e:
            logger.error(f"替换课程范围失败: {e}", exc_info=True)

    def _apply_daily_changes(self):
        """把 config.json 里"今天"的换课覆盖叠加到视图上（不动基线）。"""
        try:
            mgr = ConfigManager()
            changes = mgr.get_daily_changes() + mgr.get_weekly_changes()
            for ch in changes:
                try:
                    wd = int(ch.get("weekday", 0))
                    old_name = ch.get("old", "")
                    new_name = ch.get("new", "")
                    if not wd or not old_name or not new_name:
                        continue
                    index = ch.get("index")
                    index = int(index) if index is not None else None
                    target = self.class_dir_even if ch.get("even") else self.class_dir
                    if wd in target:
                        self._replace_at(target[wd], old_name, new_name, index)
                    elif wd in self.class_dir:
                        self._replace_at(self.class_dir[wd], old_name, new_name, index)
                except Exception as item_err:
                    logger.warning(f"应用换课覆盖条目失败: {ch}, {item_err}")
            if changes:
                logger.info(f"已应用当日/本周换课覆盖 {len(changes)} 条")
        except Exception as e:
            logger.error(f"应用换课覆盖失败: {e}", exc_info=True)

    def _check_day_rollover(self):
        """日期/单双周定时校准：跨天、校时改正日期、周数变化都会重算。"""
        try:
            now = datetime.now()
            today = now.date()
            old_date = getattr(self, "_today_marker", None)
            date_changed = old_date is not None and today != old_date
            week = now.isocalendar()[2]
            week_changed = week != getattr(self, "_actual_week", week)
            self._actual_week = week
            new_even = ScheduleManager.calc_is_even_week(self.schedule_data, today)
            even_changed = new_even != getattr(self, "is_even_week", new_even)

            if not (date_changed or week_changed or even_changed):
                return

            self._today_marker = today
            mgr = ConfigManager()
            if date_changed:
                # 新的一天：昨天"仅当天"的覆盖作废；本周覆盖保留到跨周
                mgr.clear_daily_changes()
                mgr.clear_weekly_changes_if_needed()
                # 手动切换的"今天看哪天"只对当天有效，跨天自动回真实日期
                mgr.clear_display_week_override()
                self._is_custom_week = False
                self.week = week
                self._custom_week = week
                logger.info(f"检测到日期变化：{old_date} → {today}，已重算星期/单双周")
            elif week_changed and not getattr(self, "_is_custom_week", False):
                self.week = week

            self.is_even_week = new_even
            self.class_dir = {k: list(v) for k, v in self._base_class_dir.items()}
            self.class_dir_even = {k: list(v) for k, v in self._base_class_dir_even.items()}
            self._apply_daily_changes()
            self.schedule_data["class_dir"] = {str(k): v for k, v in self.class_dir.items()}
            if self.class_dir_even:
                self.schedule_data["class_dir_even"] = {str(k): v for k, v in self.class_dir_even.items()}
            self._reload_current_day_schedule()
            self.refresh_wallpaper_now(force=True)
        except Exception as e:
            logger.error(f"日期校准失败: {e}", exc_info=True)

    def _replace_in_list(self, day_list, old_name, new_name):
        """兼容旧代码；新代码请用 _replace_at(..., index)。"""
        return self._replace_at(day_list, old_name, new_name, None)

    def _save_current_schedule(self):
        try:
            data_dir_path = self._get_data_path()
            last_schedule_config = os.path.join(data_dir_path, "last_schedule_path.json")
            if not os.path.exists(last_schedule_config):
                return
            with open(last_schedule_config, 'r', encoding='utf-8') as f:
                config_data = json.load(f)
            schedule_path = config_data.get("last_schedule_path")
            if not schedule_path or not os.path.exists(schedule_path):
                return
            with open(schedule_path, 'r', encoding='utf-8') as f:
                data = json.load(f)
            data["class_dir"] = {str(k): v for k, v in self._base_class_dir.items()}
            if self._base_class_dir_even:
                data["class_dir_even"] = {str(k): v for k, v in self._base_class_dir_even.items()}
            with open(schedule_path, 'w', encoding='utf-8') as f:
                json.dump(data, f, ensure_ascii=False, indent=4)
        except Exception as e:
            logger.error(f"保存课表失败: {e}", exc_info=True)

    # ----------------- 刷新课表 -----------------
    def _reload_current_day_schedule(self):
        try:
            for attr in self._get_all_course_button_attrs():
                btn = getattr(self, attr, None)
                if btn:
                    btn.deleteLater()
                    setattr(self, attr, None)

            if hasattr(self, 'button_am') and self.button_am:
                self.button_am.deleteLater()
                self.button_am = None
            if hasattr(self, 'button_pm') and self.button_pm:
                self.button_pm.deleteLater()
                self.button_pm = None
            if hasattr(self, 'button_set') and self.button_set:
                self.button_set.deleteLater()
                self.button_set = None

            self._make_button()
            self._make_shouzuoye()
            self.refresh_all_styles()
            logger.debug(f"重新加载课表完成，星期：{self.week}")
        except Exception as e:
            logger.error(f"重新加载课表失败: {e}", exc_info=True)

    # ----------------- 设置窗口 -----------------
    def _set(self):
        try:
            from ui.settings import open_settings_window
            open_settings_window(self)
        except Exception as e:
            logger.error(f"打开设置窗口失败: {e}", exc_info=True)

    def _close_app(self):
        QApplication.quit()

    def _setup_star_timer(self):
        """启动设置按钮星号刷新定时器"""
        self._star_timer = QTimer(self)
        self._star_timer.timeout.connect(self._update_setting_button_star)
        self._star_timer.start(15000)  # 每15秒刷新一次

    def _update_setting_button_star(self):
        """更新设置按钮的星号指示"""
        try:
            if not hasattr(self, 'button_set') or not self.button_set:
                return

            from admin.message_store import MessageStore
            from network.client_manager import ClientManager

            store = MessageStore()
            client_mgr = ClientManager()
            my_id = client_mgr.get_my_id()
            unread = store.get_unread_count(my_id)

            if unread > 0:
                self.button_set.setText("设置 *")
            else:
                self.button_set.setText("设置")
        except Exception as e:
            # 网络模块未就绪时静默失败
            pass

    # ----------------- 托盘 / 任务栏（8.0 新增） -----------------
    def _setup_tray_icon(self):
        """主窗口收进托盘：任务栏不留图标，托盘菜单负责显隐/设置/作业。"""
        try:
            icon_path = self._get_resource_path("icon.ico")
            icon = QIcon(icon_path) if os.path.exists(icon_path) else self.windowIcon()
            self.tray_icon = QSystemTrayIcon(icon, self)
            self.tray_icon.setToolTip("Wwx 自动课表 8.0（双击显示主窗口）")
            menu = QMenu()
            toggle_action = menu.addAction("显示 / 隐藏主窗口")
            toggle_action.triggered.connect(self._toggle_tray_visibility)
            menu.addSeparator()
            homework_action = menu.addAction("📝 配置今日作业")
            homework_action.triggered.connect(self._open_homework)
            settings_action = menu.addAction("⚙ 打开设置")
            settings_action.triggered.connect(self._set)
            menu.addSeparator()
            exit_action = menu.addAction("退出课表")
            exit_action.triggered.connect(self._close_app)
            self.tray_menu = menu
            self.tray_icon.setContextMenu(menu)
            self.tray_icon.activated.connect(self._on_tray_activated)
            self.tray_icon.show()
            logger.info("竖版主窗口托盘图标已创建")
        except Exception as e:
            logger.warning(f"创建主窗口托盘图标失败：{e}")

    def _toggle_tray_visibility(self):
        try:
            if self.isVisible() and not self.isMinimized():
                self.hide()
            else:
                self.showNormal()
                self.show()
                self.raise_()
                self.activateWindow()
        except Exception as e:
            logger.debug(f"托盘显隐失败：{e}")

    def _on_tray_activated(self, reason):
        if reason == QSystemTrayIcon.DoubleClick:
            self._toggle_tray_visibility()

    def _hide_to_tray(self):
        self.hide()
        if getattr(self, "_tray_hinted", False):
            return
        self._tray_hinted = True
        try:
            self.tray_icon.showMessage(
                "Wwx 自动课表", "已最小化到托盘，双击托盘图标可恢复。",
                QSystemTrayIcon.Information, 2000
            )
        except Exception:
            pass

    def showEvent(self, event):
        super().showEvent(event)
        # 8.0：任务栏里不再留图标，只保留托盘
        if not getattr(self, "_taskbar_hidden", False):
            self._taskbar_hidden = hide_from_taskbar(self)

    # ----------------- 晚自习自动切横版（8.0 新增） -----------------
    def _check_evening_enter(self):
        try:
            from ui.evening_switch import should_show_evening_bar, switch_to_evening_bar
            if not should_show_evening_bar(self.schedule_data):
                return
            logger.info("检测到晚自习时段，准备切换为横版主窗口")
            new_window = switch_to_evening_bar(self)
            if new_window is not None:
                self._evening_timer.stop()
        except Exception as e:
            logger.error(f"晚自习自动切换失败：{e}", exc_info=True)

    # ----------------- 壁纸文字生成（核心逻辑） -----------------
    def _get_wallpaper_text(self) -> str:
        try:
            now = datetime.now()
            current_minutes = now.hour * 60 + now.minute

            if self.week > 5:
                return "周末愉快 🎉"

            status = ScheduleManager.get_current_course_status(
                self.schedule_data, self.week, now=now
            )
            current_course = status.get("current_course")
            next_course = status.get("next_course")
            period_type = status.get("period_type")

            if current_course:
                # 晚自习不按"第几节"判断下课倒计时，统一显示"晚自习ing"
                if period_type == "evening":
                    return f"{current_course}ing"
                # 用状态算法返回的节次下标取结束时间，不再按课程名匹配
                # （同名课程一天多节时，旧逻辑会错拿第一节的结束时间）
                period_idx = status.get("current_period_idx")
                if period_idx is not None and 0 <= period_idx < len(self._course_time_configs_objs):
                    cfg = self._course_time_configs_objs[period_idx]
                    try:
                        h, m, _ = map(int, cfg.end_time.split(":"))
                        mins_to_end = h * 60 + m - current_minutes
                        if 0 <= mins_to_end <= 15:
                            return f"下节 {next_course}" if next_course else f"{current_course}ing"
                    except Exception:
                        pass
                return f"{current_course}ing"

            if next_course:
                return f"下节 {next_course}"

            return self.class_name
        except Exception as e:
            logger.error(f"生成壁纸文字失败: {e}", exc_info=True)
            return self.class_name

    def refresh_wallpaper_now(self, force=False):
        """课程/日期/星期变化后立刻按最新状态重算壁纸，不等下一秒定时器。"""
        try:
            text = self._get_wallpaper_text()
            if force or text != self.last_wallpaper_text:
                self.last_wallpaper_text = text
                self.wallpaper_engine.get_next_wallpaper(text)
                logger.debug(f"壁纸已刷新：{text}")
        except Exception as e:
            logger.error(f"刷新壁纸失败: {e}", exc_info=True)

    # ----------------- 时间调度 -----------------
    def update_time(self):
        try:
            now = datetime.now()
            self.current_time = now.strftime("%Y-%m-%d %H:%M:%S")
            self.current_time_ = self.current_time.split(" ")[1]

            # 每秒顺手检查日期：系统校时把日期改对后，1 秒内就会重算星期/单双周
            if now.date() != getattr(self, "_today_marker", None):
                self._check_day_rollover()

            if self.week <= 5:
                self.time_label.setText(self.current_time_)

            self.refresh_wallpaper_now()

            if self.week <= 5:
                self._check_time()
        except Exception as e:
            logger.error(f"时间更新失败: {e}", exc_info=True)

    def _get_current_course_name(self):
        try:
            status = ScheduleManager.get_current_course_status(self.schedule_data, self.week)
            return status.get("current_course") or status.get("next_course") or self.class_name
        except Exception as e:
            logger.error(f"获取当前课程名失败: {e}", exc_info=True)
            return self.class_name

    def time_to_seconds(self, time_str):
        if not time_str:
            return -1
        try:
            h, m, s = map(int, str(time_str).split(":"))
            return h * 3600 + m * 60 + s
        except (ValueError, TypeError):
            return -1

    def compare_time(self, current_str, compare_str):
        return self.time_to_seconds(current_str) > self.time_to_seconds(compare_str)

    def compare_dagai_time(self, current, compare):
        if not current or not compare:
            return False
        try:
            return int(current.replace(":", "")[:-2]) == int(compare.replace(":", "")[:-2])
        except (ValueError, TypeError):
            return False

    def _check_time(self):
        try:
            for config in self._course_time_configs_objs:
                btn = getattr(self, config.button_attr, None)
                if not btn:
                    continue

                direction = getattr(btn, 'direction', (0, 0, 1, 1))
                variant = getattr(btn, 'active_variant', 1)

                if self.compare_dagai_time(self.current_time_, config.flash_time):
                    self._flash_then_minimize()

                if self.compare_dagai_time(self.current_time_, config.recover_time):
                    if not self.is_maximized:
                        self.is_maximized = True
                        self.showNormal()
                        QTimer.singleShot(60 * 1000, self.wait_for_next_maximize)

                if self.compare_time(self.current_time_, config.start_time):
                    # 7.8：已开始/已过的课程保持高亮，但不再禁用 ——
                    # 点击它进入"配当日作业"，不再是换课。
                    btn.setStyleSheet(self.theme_manager.get_active_btn_style(direction, variant))
                    btn.setFont(self.theme_manager.get_font(self.word_size))
                    btn.setEnabled(True)
                    btn.is_past = getattr(btn, "is_past", False) or self._is_past_period(btn)
                else:
                    btn.setStyleSheet(self.theme_manager.get_normal_btn_style(direction))
                    btn.setFont(self.theme_manager.get_font(self.word_size))
                    btn.setEnabled(True)
                    btn.is_past = False
        except Exception as e:
            logger.error(f"课程时间检查失败: {e}", exc_info=True)

    def _flash_then_minimize(self):
        if hasattr(self, '_is_flashing') and self._is_flashing:
            return
        self._is_flashing = True

        current_alpha = self.windowOpacity()
        step = 0.1
        flash_count = 0

        def flash():
            nonlocal current_alpha, step, flash_count
            try:
                self.setWindowOpacity(current_alpha)

                if current_alpha <= 0.3:
                    step = 0.1
                elif current_alpha >= 1.0:
                    step = -0.1
                    flash_count += 1

                if flash_count > 2:
                    self.showMinimized()
                    QTimer.singleShot(60 * 1000, lambda: setattr(self, '_is_flashing', False))
                    return

                current_alpha += step
                QTimer.singleShot(150, flash)
            except Exception as e:
                logger.error(f"闪烁最小化失败: {e}", exc_info=True)
                self._is_flashing = False

        flash()

    def wait_for_next_maximize(self):
        self.is_maximized = False

    # ----------------- 电源调度 -----------------
    def _on_shutdown_requested(self, current_minutes: int):
        try:
            if self._shutdown_dialog and self._shutdown_dialog.isVisible():
                return

            self._shutdown_dialog = ShutdownDialog(current_minutes, self)
            result = self._shutdown_dialog.exec_()

            if result == QDialog.Accepted:
                choice = self._shutdown_dialog.get_choice()
                if choice == 'immediate':
                    self.power_scheduler.execute_shutdown()
                elif choice == 'cancel':
                    self.power_scheduler.cancel_today()
                elif choice == 'postpone':
                    minutes = self._shutdown_dialog.get_postpone_minutes()
                    self.power_scheduler.postpone(minutes)
            else:
                self.power_scheduler.cancel_today()

            self._shutdown_dialog = None
        except Exception as e:
            logger.error(f"关机请求处理失败: {e}", exc_info=True)

    # ----------------- 关闭事件 -----------------
    def closeEvent(self, event):
        # 8.0：任务栏图标已去掉，× 与 — 都收进托盘，托盘菜单里才能真正退出
        event.ignore()
        self._hide_to_tray()
        if self._shutdown_dialog:
            self._shutdown_dialog.reject()
            self._shutdown_dialog = None
        logger.info("竖版主窗口已隐藏到托盘")