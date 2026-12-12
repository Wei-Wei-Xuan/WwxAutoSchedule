"""
ui/topbar/topbar_window.py
屏幕顶部横条窗口（最终版）
- 半透明、圆角、固定顶部、禁止拖拽
- 宽度自适应，居中显示
- 课程按钮只显示第一个汉字，点击下拉换课
- 时间放在最前面，字体加大
- 移除最小化和关闭按钮，只保留设置和切换
- 移除了课前隐藏逻辑（横版不遮挡屏幕）
- 预留滚动横幅区域（后期扩展）
- 只显示实际课程，不补空
- 周末显示"周末愉快"
- "上"/"下"标签改为可点击按钮，支持切换星期和查看明日课表
- 新增：壁纸引擎集成（每节课切换壁纸）
- 移除放学屏保，改为壁纸显示状态
增加日志记录
"""
import os
import sys
from datetime import datetime

from PyQt5.QtWidgets import (
    QMainWindow, QWidget, QHBoxLayout, QVBoxLayout, QLabel, QPushButton,
    QApplication, QDesktopWidget, QDialog, QComboBox, QDialogButtonBox,
    QMessageBox, QMenu, QAction, QSystemTrayIcon
)
from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtGui import QFont, QIcon

from ui.base_window import BaseWindow
from ui.theme_manager import ThemeManager
from ui.dialogs import SwitchWeekdayDialog
from ui.marquee import MarqueeLabel
from ui.progress_line import ProgressLine
from ui.tray_utils import hide_from_taskbar
from core.schedule_manager import ScheduleManager
from core.config_manager import ConfigManager
from core.homework_store import HomeworkStore
from core.wallpaper_engine import WallpaperEngine
from hardware.system_utils import set_wallpaper, restart_application
from config import DEFAULT_SCREENSAVER_CONFIG, DEFAULT_COURSE_NAMES, DEFAULT_TOPBAR_CONFIG

from core.power_scheduler import PowerScheduler
from ui.shutdown_dialog import ShutdownDialog
from ui.idle_autoclose import IdleAutoClose
from utils.logger import get_logger

logger = get_logger(__name__)


class CourseSelectDialog(QDialog):
    """换课选择对话框（下拉选择）"""
    def __init__(self, current_course, course_list, parent=None):
        super().__init__(parent)
        self.setWindowTitle("选择课程")
        self.setModal(True)
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Dialog)
        self.setFixedSize(300, 150)
        self.setStyleSheet("""
            QDialog { background-color: #f5f7fa; border-radius: 10px; }
            QLabel { font-size: 14px; color: #2c3e50; }
            QComboBox { font-size: 14px; padding: 6px; border-radius: 4px; border: 1px solid #bcc3cd; }
            QPushButton { background-color: #4a90d9; color: white; border: none; border-radius: 4px; padding: 8px 20px; font-size: 14px; }
            QPushButton:hover { background-color: #357abd; }
        """)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(15)

        label = QLabel(f"当前课程：{current_course}")
        label.setAlignment(Qt.AlignCenter)
        layout.addWidget(label)

        self.combo = QComboBox()
        filtered_list = [c for c in course_list if c != current_course]
        self.combo.addItems(filtered_list)
        if self.combo.count() > 0:
            self.combo.setCurrentIndex(0)
        layout.addWidget(self.combo)

        btn_box = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btn_box.accepted.connect(self.accept)
        btn_box.rejected.connect(self.reject)
        layout.addWidget(btn_box)

    def get_selected_course(self):
        return self.combo.currentText()


class TopBarWindow(QMainWindow, BaseWindow):
    """屏幕顶部横条主窗口（最终版）"""

    def __init__(self, schedule_data=None, parent=None, evening_mode: bool = False):
        super().__init__(parent)
        self.logger = logger
        # 8.0：晚自习模式 —— 横条只显示「时间 / 滚动作业 / 设置」，
        # 到了晚自习结束时间会自动换回竖版主窗口。
        self.evening_mode = bool(evening_mode)
        self._taskbar_hidden = False
        self._homework_store = HomeworkStore()
        self._marquee_tick = 0

        self.schedule_data = schedule_data or {}
        self.class_name = self.schedule_data.get('class_name', '未知班级')
        self.all_class_name_list = self.schedule_data.get('all_class_name_list', list(DEFAULT_COURSE_NAMES))
        # 基线：课表文件里的原始数据，只有"更换所有周"才会改它并落盘
        self._base_class_dir = {int(k): list(v) for k, v in self.schedule_data.get('class_dir', {}).items()}
        self._base_class_dir_even = {int(k): list(v) for k, v in self.schedule_data.get('class_dir_even', {}).items()}
        # 视图：基线 + 今天的临时覆盖，界面与状态判定都用它
        self.class_dir = {k: list(v) for k, v in self._base_class_dir.items()}
        self.class_dir_even = {k: list(v) for k, v in self._base_class_dir_even.items()}

        actual_week = datetime.now().isocalendar()[2]
        config_mgr = ConfigManager()
        override, is_valid = config_mgr.get_display_week_override()
        if is_valid and override > 0 and override <= 7:
            self.week = override
            self._is_custom_week = True
            self._custom_week = override
            logger.info(f"横版窗口使用手动覆盖星期：{override}（今日有效）")
        else:
            self.week = actual_week
            self._is_custom_week = False
            self._custom_week = actual_week

        self.is_even_week = ScheduleManager.calc_is_even_week(self.schedule_data)
        self._actual_week = actual_week

        # ========== 叠加"仅当天"的换课覆盖（当天内重启仍然有效） ==========
        self._apply_daily_changes()
        self.schedule_data["class_dir"] = {str(k): v for k, v in self.class_dir.items()}
        if self.class_dir_even:
            self.schedule_data["class_dir_even"] = {str(k): v for k, v in self.class_dir_even.items()}

        # ========== 跨天检测 ==========
        self._today_marker = datetime.now().date()
        self._day_rollover_timer = QTimer(self)
        self._day_rollover_timer.timeout.connect(self._check_day_rollover)
        self._day_rollover_timer.start(30000)

        config_manager = ConfigManager()
        config = config_manager.get_config()
        self.screensaver_config = config.get('screensaver_config')
        if not self.screensaver_config:
            self.screensaver_config = self.schedule_data.get('screensaver_config', DEFAULT_SCREENSAVER_CONFIG)

        self.course_buttons = []

        self.wallpaper_engine = WallpaperEngine()
        self.last_set_course = None

        self.last_countdown_triggered = -1

        # 课程时间配置要在 _init_ui 之前准备好，否则按钮拿不到 period_cfg
        self._course_time_configs_objs = []
        course_time_configs = self.schedule_data.get('course_time_configs', [])
        if course_time_configs:
            for cfg in course_time_configs:
                from config import CourseTimeConfig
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
            from config import COURSE_TIME_CONFIGS
            self._course_time_configs_objs = list(COURSE_TIME_CONFIGS)

        self._init_ui()

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.update_time)
        self.timer.start(1000)

        self.power_scheduler = PowerScheduler()
        self.postpone_timer = QTimer(self)
        self.power_scheduler.set_delay_timer(self.postpone_timer)
        self.power_scheduler.request_shutdown.connect(self._on_shutdown_requested)
        self.power_scheduler.start()
        self._shutdown_dialog = None

        self.theme_manager.theme_changed.connect(self.refresh_theme)

        self.last_wallpaper_text = None

        # 设置按钮星号刷新定时器
        self._setup_star_timer()

        # 8.0：定时检查晚自习边界（横条 → 晚自习横条 / 晚自习横条 → 普通窗口）
        self._evening_timer = QTimer(self)
        self._evening_timer.timeout.connect(self._check_evening_transition)
        self._evening_timer.start(5000)

        # 【修复】收到消息时立即更新设置按钮星号
        try:
            from network.network_manager import NetworkManager
            network_mgr = NetworkManager()
            network_mgr.message_received.connect(self._update_setting_button_star)
            logger.debug("[横条窗口] 已连接网络消息信号，用于实时更新星号")
        except Exception as e:
            logger.warning(f"[横条窗口] 连接网络消息信号失败：{e}")

        logger.info(f"横版主窗口初始化完成，班级：{self.class_name}，当前星期：{self.week}")

    # ---------- UI 构建 ----------
    def _init_ui(self):
        self.setWindowTitle('Wwx 自动课表 (横条版) 8.0')
        self.setWindowIcon(QIcon(self._get_resource_path('icon.ico')))

        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_TranslucentBackground)

        # 7.8：横条尺寸/透明度/鼠标穿透可在设置里调
        self.topbar_cfg = ConfigManager().get_topbar_config()
        self.normal_opacity = float(self.topbar_cfg.get("opacity", 0.90))
        self.hover_opacity = float(self.topbar_cfg.get("hover_opacity", 0.72))
        self.setWindowOpacity(self.normal_opacity)

        screen = QDesktopWidget().availableGeometry()
        percent = float(self.topbar_cfg.get("height_percent", 5.5))
        self.window_height = max(36, int(screen.height() * percent / 100.0))
        self.setFixedHeight(self.window_height)

        self.btn_size = max(30, int(self.window_height * 0.7 * float(self.topbar_cfg.get("scale", 1.0))))
        self.font_size = max(13, int(self.btn_size * 0.45))

        central_widget = QWidget()
        central_widget.setObjectName("TopBarCentral")
        central_widget.setStyleSheet("""
            #TopBarCentral {
                background-color: rgba(55, 55, 80, 0.78);
                border-radius: 14px;
                border: 1px solid rgba(255,255,255,0.10);
            }
        """)
        self.setCentralWidget(central_widget)

        # 8.0：顶部 2 像素进度线（上课进度 / 课间进度），叠在横条上沿，
        # 不占布局高度 —— 教室屏幕上位置很宝贵。
        self.progress_line = ProgressLine(central_widget, 2)
        self.progress_line.setGeometry(12, 2, 1, 2)
        self.progress_line.hide()

        main_layout = QHBoxLayout(central_widget)
        main_layout.setContentsMargins(10, 4, 10, 4)
        main_layout.setSpacing(6)

        if self.evening_mode:
            self._build_evening_ui(main_layout)
        else:
            self._build_day_ui(main_layout)

        self._fix_position()

        # 穿透状态要等窗口句柄创建后再设置
        QTimer.singleShot(0, lambda: self.apply_click_through(
            bool(self.topbar_cfg.get("click_through", False)), show_hint=False
        ))
        self._setup_tray_icon()

    def _build_day_ui(self, main_layout):
        """白天的横条：时间 + 课程按钮 + 设置/切换模式。"""
        main_layout.addStretch()

        self.time_label = QLabel("00:00:00")
        self.time_label.setFont(QFont("SimSun", 18, QFont.Bold))
        self.time_label.setStyleSheet("color: #FFFFFF; background: transparent;")
        self.time_label.setMinimumWidth(110)
        self.time_label.setAlignment(Qt.AlignCenter)
        main_layout.addWidget(self.time_label)

        self._add_countdown_label(main_layout)

        main_layout.addSpacing(10)

        self.banner_widget = QWidget()
        self.banner_widget.setFixedWidth(120)
        self.banner_widget.setStyleSheet("background: rgba(255,255,255,0.08); border-radius: 6px;")
        banner_layout = QHBoxLayout(self.banner_widget)
        banner_layout.setContentsMargins(6, 2, 6, 2)
        self.banner_label = QLabel("📢 通知滚动区")
        self.banner_label.setStyleSheet("color: #CCD; font-size: 12px;")
        self.banner_label.setAlignment(Qt.AlignCenter)
        banner_layout.addWidget(self.banner_label)
        self.banner_widget.hide()

        if self.week > 5:
            self._build_weekend_ui(main_layout)
        else:
            self._build_course_buttons(main_layout)

        main_layout.addWidget(self.banner_widget)

        self.btn_setting = QPushButton("⚙")
        self.btn_setting.setFixedSize(self.btn_size, self.btn_size)
        self.btn_setting.setStyleSheet(self.theme_manager.get_am_pm_btn_style())
        self.btn_setting.clicked.connect(self._open_settings)
        main_layout.addWidget(self.btn_setting)

        self.switch_mode_btn = QPushButton("⇔")
        self.switch_mode_btn.setFixedSize(self.btn_size, self.btn_size)
        self.switch_mode_btn.setStyleSheet(self.theme_manager.get_normal_btn_style())
        self.switch_mode_btn.setToolTip("切换窗口模式（竖版/横条）")
        self.switch_mode_btn.clicked.connect(self._toggle_window_mode)
        main_layout.addWidget(self.switch_mode_btn)

        main_layout.addStretch()

    def _build_evening_ui(self, main_layout):
        """
        晚自习横条：最左时间、中间滚动当天作业、最右设置按钮。
        课程按钮在晚自习模式下不出现，配作业的入口统一放进「设置」。
        """
        font_size = max(16, int(self.window_height * 0.42))

        self.time_label = QLabel("00:00:00")
        self.time_label.setFont(QFont("SimHei", font_size, QFont.Bold))
        self.time_label.setStyleSheet("color: #FFFFFF; background: transparent;")
        self.time_label.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.time_label.setMinimumWidth(int(self.window_height * 1.9))
        main_layout.addWidget(self.time_label)

        self._add_countdown_label(main_layout)

        self.homework_marquee = MarqueeLabel(
            text="",
            font_size=int(self.topbar_cfg.get("homework_font_size", 28)),
            speed=float(self.topbar_cfg.get("homework_scroll_speed", 70)),
            color=str(self.topbar_cfg.get("homework_text_color", "#FFFFFF")),
        )
        self.homework_marquee.setToolTip("点击打开「晚自习 · 当日作业」")
        self.homework_marquee.clicked.connect(self._open_homework)
        main_layout.addWidget(self.homework_marquee, stretch=1)
        self._refresh_homework_marquee()

        self.btn_setting = QPushButton("⚙")
        self.btn_setting.setFixedSize(self.btn_size, self.btn_size)
        self.btn_setting.setStyleSheet(self.theme_manager.get_am_pm_btn_style())
        self.btn_setting.setToolTip("设置（含「配置今日作业」和作业字幕调整）")
        self.btn_setting.clicked.connect(self._open_settings)
        main_layout.addWidget(self.btn_setting)

        # 晚自习横条铺满屏幕宽度，作业才有地方滚
        screen = QDesktopWidget().availableGeometry()
        self.setFixedSize(max(420, int(screen.width() * 0.96)), self.window_height)

    # ---------- 晚自习作业字幕 ----------
    def _add_countdown_label(self, main_layout):
        """时间右边的「- 距下课 12:34」；课间显示「距上课」。"""
        self.countdown_label = QLabel("")
        self.countdown_label.setFont(
            QFont("SimHei", max(11, int(self.window_height * 0.24)), QFont.Bold)
        )
        self.countdown_label.setStyleSheet("color: #CFE8FF; background: transparent;")
        self.countdown_label.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.countdown_label.setMinimumWidth(int(self.window_height * 2.2))
        self.countdown_label.hide()
        main_layout.addWidget(self.countdown_label)

    def _layout_progress_line(self):
        """进度线贴着横条上沿，左右各留 12 px 圆角余量。"""
        try:
            if not hasattr(self, "progress_line") or self.progress_line is None:
                return
            width = self.centralWidget().width()
            self.progress_line.setGeometry(12, 2, max(0, width - 24), 2)
        except Exception as e:
            logger.debug(f"布局进度线失败：{e}")

    def _update_countdown(self, now=None):
        """每秒刷新「距下课 / 距上课」和顶部 2 像素进度线。"""
        if not hasattr(self, "countdown_label"):
            return
        try:
            now = now or datetime.now()
            if self.week > 5:
                self.countdown_label.hide()
                self.progress_line.hide()
                return
            info = ScheduleManager.get_period_countdown(self.schedule_data, now)
            if not info:
                self.countdown_label.hide()
                self.progress_line.hide()
                return
            seconds = max(0, int(info.get("seconds", 0)))
            minutes, secs = divmod(seconds, 60)
            self.countdown_label.setText(
                f"- {info.get('label', '')} {minutes:02d}:{secs:02d}"
            )
            self.countdown_label.show()
            self.progress_line.set_value(float(info.get("progress", 0.0)))
            self._layout_progress_line()
            self.progress_line.show()
            self.progress_line.raise_()
        except Exception as e:
            logger.error(f"刷新倒计时失败：{e}", exc_info=True)

    def _refresh_homework_marquee(self):
        """重新读取 homework.json，把当天作业拼成一条字幕。"""
        try:
            if not hasattr(self, "homework_marquee"):
                return
            self._homework_store.reload()
            subjects = ScheduleManager.get_day_courses(self.schedule_data)
            text = self._homework_store.build_marquee_text(subjects)
            if text:
                self.homework_marquee.set_text("📚 今日作业　" + text)
            else:
                self.homework_marquee.set_text(
                    "📝 今天还没有配置作业 · 点这里配置", placeholder=True
                )
        except Exception as e:
            logger.error(f"刷新作业字幕失败：{e}", exc_info=True)

    def apply_homework_display(self):
        """设置里改了字号/速度后立即生效（不用重启）。"""
        if not hasattr(self, "homework_marquee"):
            return
        try:
            cfg = ConfigManager().get_topbar_config()
            self.homework_marquee.set_style(
                font_size=int(cfg.get("homework_font_size", 28)),
                speed=float(cfg.get("homework_scroll_speed", 70)),
                color=str(cfg.get("homework_text_color", "#FFFFFF")),
            )
            self._refresh_homework_marquee()
        except Exception as e:
            logger.error(f"应用作业字幕设置失败：{e}", exc_info=True)

    def _check_evening_transition(self):
        """晚自习开始/结束时切换窗口形态（两种横条都要检查）。"""
        try:
            from ui.evening_switch import (
                should_show_evening_bar, leave_evening_mode, switch_to_evening_bar,
            )
            active = should_show_evening_bar(self.schedule_data)
            if active == self.evening_mode:
                return
            self._evening_timer.stop()
            if active:
                logger.info("晚自习开始，切换为晚自习横条")
                switch_to_evening_bar(self)
            else:
                logger.info("晚自习结束，切回普通主窗口")
                leave_evening_mode(self)
        except Exception as e:
            logger.error(f"晚自习边界切换失败：{e}", exc_info=True)


    # ---------- 横条外观 / 鼠标穿透 ----------
    def apply_click_through(self, enabled: bool, show_hint: bool = True):
        """
        Windows 下用 WS_EX_LAYERED | WS_EX_TRANSPARENT 让整条横条鼠标穿透。
        这与 ClassIsland 的做法一致；代价是开启期间横条本身点不到，
        所以这里配托盘菜单用于恢复。
        """
        self.click_through = bool(enabled)
        try:
            self.setAttribute(Qt.WA_TransparentForMouseEvents, self.click_through)
        except Exception:
            pass

        if sys.platform == "win32":
            try:
                import ctypes
                hwnd = int(self.winId())
                user32 = ctypes.windll.user32
                GWL_EXSTYLE = -20
                WS_EX_LAYERED = 0x00080000
                WS_EX_TRANSPARENT = 0x00000020
                WS_EX_TOOLWINDOW = 0x00000080
                style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
                if self.click_through:
                    style |= WS_EX_LAYERED | WS_EX_TRANSPARENT
                else:
                    style &= ~WS_EX_TRANSPARENT
                user32.SetWindowLongW(hwnd, GWL_EXSTYLE, style)
                SWP_NOMOVE = 0x0002
                SWP_NOSIZE = 0x0001
                SWP_NOZORDER = 0x0004
                SWP_FRAMECHANGED = 0x0020
                user32.SetWindowPos(
                    hwnd, 0, 0, 0, 0, 0,
                    SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_FRAMECHANGED
                )
            except Exception as e:
                logger.warning(f"设置鼠标穿透失败：{e}")

        try:
            ConfigManager().set_topbar_config(click_through=self.click_through)
        except Exception:
            pass

        if hasattr(self, "tray_through_action") and self.tray_through_action:
            self.tray_through_action.setChecked(self.click_through)

        if show_hint:
            if self.click_through:
                QMessageBox.information(
                    self, "鼠标穿透已开启",
                    "横条现在不会挡住后面的窗口，也不会抢点击。\n\n"
                    "要恢复点击：右键任务栏托盘里的课表图标 → 取消「鼠标穿透」。"
                )
            else:
                QMessageBox.information(self, "鼠标穿透已关闭", "横条恢复可点击。")

    def _setup_tray_icon(self):
        try:
            icon_path = self._get_resource_path("icon.ico")
            icon = QIcon(icon_path) if os.path.exists(icon_path) else self.windowIcon()
            self.tray_icon = QSystemTrayIcon(icon, self)
            self.tray_icon.setToolTip("Wwx 自动课表（横条）8.0")
            menu = QMenu()
            show_action = menu.addAction("显示 / 隐藏横条")
            show_action.triggered.connect(self._toggle_tray_visibility)
            menu.addSeparator()
            homework_action = menu.addAction("📝 配置今日作业")
            homework_action.triggered.connect(self._open_homework)
            self.tray_through_action = menu.addAction("鼠标穿透")
            self.tray_through_action.setCheckable(True)
            self.tray_through_action.setChecked(bool(self.topbar_cfg.get("click_through", False)))
            self.tray_through_action.toggled.connect(self.apply_click_through)
            settings_action = menu.addAction("打开设置")
            settings_action.triggered.connect(self._open_settings)
            exit_action = menu.addAction("退出课表")
            exit_action.triggered.connect(QApplication.quit)
            self.tray_menu = menu
            self.tray_icon.setContextMenu(menu)
            self.tray_icon.activated.connect(self._on_tray_activated)
            self.tray_icon.show()
            logger.info("横条托盘图标已创建")
        except Exception as e:
            logger.warning(f"创建托盘图标失败：{e}")

    def _toggle_tray_visibility(self):
        try:
            if self.isVisible():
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

    def enterEvent(self, event):
        try:
            if not getattr(self, "click_through", False):
                self.setWindowOpacity(max(0.35, self.hover_opacity))
        except Exception:
            pass
        super().enterEvent(event)

    def showEvent(self, event):
        super().showEvent(event)
        # 8.0：任务栏里不再留图标，只保留托盘
        if not self._taskbar_hidden:
            self._taskbar_hidden = hide_from_taskbar(self)
        self._layout_progress_line()
        self._update_countdown()

    def leaveEvent(self, event):
        try:
            if not getattr(self, "click_through", False):
                self.setWindowOpacity(self.normal_opacity)
        except Exception:
            pass
        super().leaveEvent(event)

    def _build_weekend_ui(self, layout):
        try:
            weekend_label = QLabel("🎉 周末愉快 🎉")
            weekend_label.setFont(QFont("SimSun", self.font_size + 4, QFont.Bold))
            weekend_label.setStyleSheet("color: #FFD700; background: transparent;")
            weekend_label.setAlignment(Qt.AlignCenter)
            weekend_label.setFixedHeight(self.btn_size)
            weekend_label.setMinimumWidth(200)
            layout.addWidget(weekend_label)

            spacer1 = QLabel("  ")
            spacer1.setFixedSize(int(self.btn_size * 0.75), self.btn_size)
            spacer1.setStyleSheet("background: transparent;")
            layout.addWidget(spacer1)
            spacer2 = QLabel("  ")
            spacer2.setFixedSize(int(self.btn_size * 0.75), self.btn_size)
            spacer2.setStyleSheet("background: transparent;")
            layout.addWidget(spacer2)
        except Exception as e:
            logger.error(f"构建周末UI失败: {e}", exc_info=True)

    def _build_course_buttons(self, layout):
        try:
            for i in reversed(range(layout.count())):
                widget = layout.itemAt(i).widget()
                keep = [self.time_label]
                if hasattr(self, 'countdown_label') and self.countdown_label:
                    keep.append(self.countdown_label)
                if hasattr(self, 'banner_widget') and self.banner_widget:
                    keep.append(self.banner_widget)
                if hasattr(self, 'btn_setting') and self.btn_setting:
                    keep.append(self.btn_setting)
                if hasattr(self, 'switch_mode_btn') and self.switch_mode_btn:
                    keep.append(self.switch_mode_btn)
                if widget and widget not in keep:
                    layout.removeWidget(widget)
                    widget.deleteLater()
            self.course_buttons.clear()

            display_week = self._custom_week if self._is_custom_week else self.week
            active_dir = self.class_dir_even if self.is_even_week else self.class_dir
            class_list = active_dir.get(display_week, [])
            if not class_list and self.is_even_week:
                class_list = self.class_dir.get(display_week, [])

            list_len = len(class_list)
            am_sep = "上午"
            pm_sep = "下午"
            am_idx = class_list.index(am_sep) if (list_len > 1 and am_sep in class_list) else 1
            pm_idx = class_list.index(pm_sep) if (list_len > am_idx+1 and pm_sep in class_list) else (am_idx + 6)

            zaodu = class_list[0] if list_len > 0 else ""
            am_courses = class_list[am_idx+1 : pm_idx] if pm_idx > am_idx+1 else []
            pm_courses = class_list[pm_idx+1 :] if pm_idx < list_len-1 else []

            def create_course_btn(text, tooltip="", period_idx=None, class_pos=None):
                btn = QPushButton(text[:1] if text else " ")
                btn.setFixedSize(self.btn_size, self.btn_size)
                btn.setFont(QFont("SimSun", self.font_size, QFont.Bold))
                btn.setStyleSheet(self.theme_manager.get_normal_btn_style((0,0,1,1)))
                btn.setToolTip(tooltip or text)
                btn.clicked.connect(lambda checked, b=btn, t=text: self._change_course_button(b, t))
                btn.full_text = text
                btn.period_idx = period_idx
                btn.class_list_pos = class_pos
                btn.period_cfg = (
                    self._course_time_configs_objs[period_idx]
                    if period_idx is not None and 0 <= period_idx < len(self._course_time_configs_objs)
                    else None
                )
                return btn

            btn = create_course_btn(zaodu, "早读", period_idx=0, class_pos=0)
            layout.addWidget(btn)
            if zaodu:
                self.course_buttons.append(btn)

            am_btn = QPushButton("上")
            am_btn.setFixedSize(int(self.btn_size * 0.75), self.btn_size)
            am_btn.setFont(QFont("SimSun", 12, QFont.Bold))
            am_btn.setStyleSheet("""
                QPushButton {
                    color: #FFD700;
                    background: rgba(255,215,0,0.15);
                    border-radius: 4px;
                }
                QPushButton:hover {
                    background: rgba(255,215,0,0.30);
                }
            """)
            am_btn.setToolTip("点击切换星期或查看明日课表")
            am_btn.clicked.connect(self._on_am_clicked)
            layout.addWidget(am_btn)

            for i, course in enumerate(am_courses, 1):
                btn = create_course_btn(
                    course, f"第{i}节 {course}",
                    period_idx=i, class_pos=am_idx + i,
                )
                layout.addWidget(btn)
                if course:
                    self.course_buttons.append(btn)

            pm_btn = QPushButton("下")
            pm_btn.setFixedSize(int(self.btn_size * 0.75), self.btn_size)
            pm_btn.setFont(QFont("SimSun", 12, QFont.Bold))
            pm_btn.setStyleSheet("""
                QPushButton {
                    color: #FFD700;
                    background: rgba(255,215,0,0.15);
                    border-radius: 4px;
                }
                QPushButton:hover {
                    background: rgba(255,215,0,0.30);
                }
            """)
            pm_btn.setToolTip("点击切换星期或查看明日课表")
            pm_btn.clicked.connect(self._on_pm_clicked)
            layout.addWidget(pm_btn)

            for i, course in enumerate(pm_courses, len(am_courses) + 1):
                btn = create_course_btn(
                    course, f"第{i}节 {course}",
                    period_idx=i, class_pos=pm_idx + i - len(am_courses),
                )
                layout.addWidget(btn)
                if course:
                    self.course_buttons.append(btn)

            layout.addStretch()
            self.adjustWidth()
        except Exception as e:
            logger.error(f"构建课程按钮失败: {e}", exc_info=True)

    # ---------- 上午/下午按钮点击事件 ----------
    def _on_am_clicked(self):
        self._show_topbar_menu("上午")

    def _on_pm_clicked(self):
        self._show_topbar_menu("下午")

    def _show_topbar_menu(self, label):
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

            action_homework = QAction("📝 查看今日作业 / 次日课程", self)
            action_homework.triggered.connect(self._open_homework)
            menu.addAction(action_homework)

            if self._is_custom_week:
                action_reset = QAction("🔙 返回真实今日课表", self)
                action_reset.triggered.connect(self._reset_to_today)
                menu.addSeparator()
                menu.addAction(action_reset)

            if label == "上午":
                btn = self.findChild(QPushButton, "上")
            else:
                btn = self.findChild(QPushButton, "下")
            if not btn:
                btn = self.time_label
            menu.exec_(btn.mapToGlobal(btn.rect().bottomLeft()))
        except Exception as e:
            logger.error(f"显示顶部菜单失败: {e}", exc_info=True)

    def _switch_weekday(self):
        try:
            dialog = SwitchWeekdayDialog(self.week, self)
            if dialog.exec_() == QDialog.Accepted:
                new_weekday = dialog.get_selected_weekday()
                if new_weekday != self.week:
                    ConfigManager().set_display_week_override(new_weekday)
                    self._is_custom_week = True
                    self._custom_week = new_weekday
                    self.week = new_weekday
                    self._rebuild_course_buttons()
                    self.refresh_wallpaper_now(force=True)
                    logger.info(f"横版切换课表日期至：{new_weekday}")
        except Exception as e:
            logger.error(f"切换课表日期失败: {e}", exc_info=True)

    def _reset_to_today(self):
        try:
            ConfigManager().clear_display_week_override()
            self._is_custom_week = False
            self.week = datetime.now().isocalendar()[2]
            self._custom_week = self.week
            self._rebuild_course_buttons()
            self.refresh_wallpaper_now(force=True)
            logger.info("横版恢复真实今日课表")
        except Exception as e:
            logger.error(f"恢复今日课表失败: {e}", exc_info=True)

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

    # ---------- 重建课程按钮 ----------
    def _rebuild_course_buttons(self):
        try:
            # 晚自习横条没有课程按钮，日期变化时只需要刷新作业字幕
            if self.evening_mode:
                self._refresh_homework_marquee()
                return
            central = self.centralWidget()
            main_layout = central.layout()

            keep_widgets = []
            if hasattr(self, 'time_label') and self.time_label:
                keep_widgets.append(self.time_label)
            if hasattr(self, 'countdown_label') and self.countdown_label:
                keep_widgets.append(self.countdown_label)
            if hasattr(self, 'banner_widget') and self.banner_widget:
                keep_widgets.append(self.banner_widget)
            if hasattr(self, 'btn_setting') and self.btn_setting:
                keep_widgets.append(self.btn_setting)
            if hasattr(self, 'switch_mode_btn') and self.switch_mode_btn:
                keep_widgets.append(self.switch_mode_btn)

            for i in reversed(range(main_layout.count())):
                item = main_layout.itemAt(i)
                if item is None:
                    continue
                widget = item.widget()
                if widget is None:
                    continue
                if widget not in keep_widgets:
                    main_layout.removeWidget(widget)
                    widget.deleteLater()

            display_week = self._custom_week if self._is_custom_week else self.week
            if display_week > 5:
                self._build_weekend_ui(main_layout)
            else:
                self._build_course_buttons(main_layout)

            self.refresh_theme()
            self._fix_position()
        except Exception as e:
            logger.error(f"重建课程按钮失败: {e}", exc_info=True)

    def adjustWidth(self):
        try:
            self.adjustSize()
            screen = QDesktopWidget().availableGeometry()
            max_width = int(screen.width() * 0.80)
            if self.width() > max_width:
                self.resize(max_width, self.height())
            self._fix_position()
        except Exception as e:
            logger.error(f"调整宽度失败: {e}", exc_info=True)

    def _fix_position(self):
        try:
            screen = QDesktopWidget().availableGeometry()
            x = screen.left() + (screen.width() - self.width()) // 2
            self.move(x, screen.top())
        except Exception as e:
            logger.error(f"固定位置失败: {e}", exc_info=True)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fix_position()
        self._layout_progress_line()

    # ---------- 换课功能（下拉选择） ----------
    def _is_past_period(self, button) -> bool:
        try:
            cfg = getattr(button, "period_cfg", None)
            if cfg is None:
                return False
            now = datetime.now()
            end_h, end_m = map(int, cfg.end_time.split(":")[:2])
            return now.hour * 60 + now.minute > end_h * 60 + end_m
        except Exception:
            return False

    def _change_course_button(self, button, old_text):
        try:
            if not old_text:
                return
            if self._is_past_period(button):
                self._open_homework_for_subject(old_text)
                return

            course_list = self.all_class_name_list[:]
            course_list = [c for c in course_list if c and c.strip()]
            course_list = list(dict.fromkeys(course_list))
            if not course_list:
                QMessageBox.warning(self, "提示", "没有可选的课程")
                return

            dialog = CourseSelectDialog(old_text, course_list, self)
            IdleAutoClose(dialog, 15)   # 15 秒无操作自动关闭
            if dialog.exec_() == QDialog.Accepted:
                new_name = dialog.get_selected_course()
                if not new_name or new_name == old_text:
                    return

                msg_box = QMessageBox(self)
                msg_box.setWindowTitle("换课范围")
                msg_box.setText("请选择换课范围：")
                btn_today = msg_box.addButton("仅更换当天", QMessageBox.YesRole)
                btn_all = msg_box.addButton("更换所有周的同一天", QMessageBox.NoRole)
                msg_box.addButton("取消", QMessageBox.RejectRole)
                IdleAutoClose(msg_box, 15)   # 15 秒无操作自动关闭
                msg_box.exec_()

                clicked = msg_box.clickedButton()
                display_week = self._custom_week if self._is_custom_week else self.week
                class_pos = getattr(button, "class_list_pos", None)
                if clicked == btn_today:
                    self._replace_course_scope(display_week, old_text, new_name,
                                               scope="today_only", index=class_pos)
                elif clicked == btn_all:
                    self._replace_course_scope(display_week, old_text, new_name,
                                               scope="all_weeks", index=class_pos)
                else:
                    return

                button.setText(new_name[:1] if new_name else " ")
                button.setToolTip(new_name)
                button.full_text = new_name
                self.refresh_wallpaper_now(force=True)
        except Exception as e:
            logger.error(f"修改课程按钮失败: {e}", exc_info=True)

    def _replace_at(self, day_list, old_name, new_name, index=None):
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
                # 只改视图 + 记进 config.json 当日覆盖，绝不写课表文件
                target = self.class_dir_even if self.is_even_week else self.class_dir
                if weekday in target:
                    self._replace_at(target[weekday], old_name, new_name, index)
                elif weekday in self.class_dir:
                    self._replace_at(self.class_dir[weekday], old_name, new_name, index)
                ConfigManager().add_daily_change(
                    weekday, old_name, new_name, self.is_even_week, index=index
                )
            elif scope == "all_weeks":
                # 基线 + 视图一起改，然后落盘
                for day_map in (self.class_dir, self.class_dir_even,
                                self._base_class_dir, self._base_class_dir_even):
                    if weekday in day_map:
                        self._replace_at(day_map[weekday], old_name, new_name, index)
                self._save_current_schedule()

            self.schedule_data["class_dir"] = {str(k): v for k, v in self.class_dir.items()}
            if self.class_dir_even:
                self.schedule_data["class_dir_even"] = {str(k): v for k, v in self.class_dir_even.items()}
            self.refresh_wallpaper_now(force=True)
            logger.info(f"横版替换课程：{old_name} -> {new_name}，范围：{scope}，index={index}")
        except Exception as e:
            logger.error(f"替换课程范围失败: {e}", exc_info=True)

    def _apply_daily_changes(self):
        """把 config.json 里"今天/本周"的换课覆盖叠加到视图上（不动基线）。"""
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
                logger.info(f"横版已应用当日/本周换课覆盖 {len(changes)} 条")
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
                mgr.clear_daily_changes()
                mgr.clear_weekly_changes_if_needed()
                mgr.clear_display_week_override()
                self._is_custom_week = False
                self.week = week
                self._custom_week = week
                logger.info(f"横版检测到日期变化：{old_date} → {today}")
            elif week_changed and not getattr(self, "_is_custom_week", False):
                self.week = week

            self.is_even_week = new_even
            self.class_dir = {k: list(v) for k, v in self._base_class_dir.items()}
            self.class_dir_even = {k: list(v) for k, v in self._base_class_dir_even.items()}
            self._apply_daily_changes()
            self.schedule_data["class_dir"] = {str(k): v for k, v in self.class_dir.items()}
            if self.class_dir_even:
                self.schedule_data["class_dir_even"] = {str(k): v for k, v in self.class_dir_even.items()}
            self._rebuild_course_buttons()
            self.refresh_wallpaper_now(force=True)
        except Exception as e:
            logger.error(f"横版日期校准失败: {e}", exc_info=True)

    def _replace_in_list(self, day_list, old_name, new_name):
        return self._replace_at(day_list, old_name, new_name, None)

    def _save_current_schedule(self):
        try:
            import json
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

    # ---------- 壁纸文字生成 ----------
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

            logger.debug(f"[壁纸] 当前周{self.week}，时间{now.strftime('%H:%M')}，"
                         f"current={current_course}, next={next_course}")

            if current_course:
                if period_type == "evening":
                    return f"{current_course}ing"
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
        try:
            text = self._get_wallpaper_text()
            if force or text != self.last_wallpaper_text:
                self.last_wallpaper_text = text
                self.wallpaper_engine.get_next_wallpaper(text)
                logger.debug(f"[壁纸] 已刷新：{text}")
        except Exception as e:
            logger.error(f"刷新壁纸失败: {e}", exc_info=True)

    # ---------- 时间更新 ----------
    def update_time(self):
        try:
            now = datetime.now()
            self.time_label.setText(now.strftime("%H:%M:%S"))
            self._update_countdown(now)

            if now.date() != getattr(self, "_today_marker", None):
                self._check_day_rollover()

            self.refresh_wallpaper_now()

            # 晚自习横条：作业可能刚在别的窗口改过，每 5 秒重读一次
            if self.evening_mode and hasattr(self, "homework_marquee"):
                self._marquee_tick += 1
                if self._marquee_tick % 5 == 0:
                    self._refresh_homework_marquee()

            if self.week <= 5 and not ScheduleManager.is_school_over(self.schedule_data, now.hour*60+now.minute):
                self._check_countdown_wallpaper()
        except Exception as e:
            logger.error(f"时间更新失败: {e}", exc_info=True)

    def _get_current_course_name(self):
        try:
            display_week = self._custom_week if self._is_custom_week else self.week
            status = ScheduleManager.get_current_course_status(self.schedule_data, display_week)
            return status.get("current_course") or status.get("next_course") or self.class_name
        except Exception as e:
            logger.error(f"获取当前课程名失败: {e}", exc_info=True)
            return self.class_name

    def _check_countdown_wallpaper(self):
        try:
            now = datetime.now()
            current_seconds = now.hour * 3600 + now.minute * 60 + now.second

            next_start_seconds = None
            for config in self._course_time_configs_objs:
                try:
                    h, m, s = map(int, config.start_time.split(":"))
                    start_sec = h * 3600 + m * 60 + s
                    if start_sec > current_seconds:
                        next_start_seconds = start_sec
                        break
                except Exception:
                    continue

            if next_start_seconds is None:
                return

            diff = next_start_seconds - current_seconds
            trigger_points = [60, 30, 15, 5]
            for point in trigger_points:
                if point <= diff < point + 1:
                    if point != self.last_countdown_triggered:
                        self.last_countdown_triggered = point
                        next_course = "上课"
                        status = ScheduleManager.get_current_course_status(self.schedule_data, self.week)
                        if status.get("next_course"):
                            next_course = status["next_course"]
                        countdown_text = f"下节 {next_course}\n距上课还有 {point} 秒"
                        self.wallpaper_engine.get_next_wallpaper(countdown_text)
                        logger.info(f"横版触发倒计时壁纸：{point}秒")
                    break
        except Exception as e:
            logger.error(f"倒计时壁纸检查失败: {e}", exc_info=True)

    # ---------- 主题刷新 ----------
    def refresh_theme(self):
        try:
            self.centralWidget().setStyleSheet("""
                #TopBarCentral {
                    background-color: rgba(55, 55, 80, 0.78);
                    border-radius: 14px;
                    border: 1px solid rgba(255,255,255,0.10);
                }
            """)
            style = self.theme_manager.get_normal_btn_style((0,0,1,1))
            for btn in self.course_buttons:
                btn.setStyleSheet(style)
            if hasattr(self, "switch_mode_btn") and self.switch_mode_btn:
                self.switch_mode_btn.setStyleSheet(self.theme_manager.get_normal_btn_style())
            self.btn_setting.setStyleSheet(self.theme_manager.get_am_pm_btn_style())
        except Exception as e:
            logger.error(f"刷新主题失败: {e}", exc_info=True)

    # ---------- 模式切换 ----------
    def _toggle_window_mode(self):
        try:
            config_mgr = ConfigManager()
            current = config_mgr.get_window_mode()
            new_mode = "topbar" if current == "vertical" else "vertical"
            config_mgr.set_window_mode(new_mode)
            try:
                from ui.evening_switch import mark_manual_window_mode
                mark_manual_window_mode()
            except Exception:
                pass
            logger.info(f"切换窗口模式至：{new_mode}")
            restart_application()
        except Exception as e:
            logger.error(f"切换窗口模式失败: {e}", exc_info=True)

    # ---------- 设置 ----------
    def _open_settings(self):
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
            if not hasattr(self, 'btn_setting') or not self.btn_setting:
                return

            from admin.message_store import MessageStore
            from network.client_manager import ClientManager

            store = MessageStore()
            client_mgr = ClientManager()
            my_id = client_mgr.get_my_id()
            unread = store.get_unread_count(my_id)

            if unread > 0:
                self.btn_setting.setText("⚙ *")
            else:
                self.btn_setting.setText("⚙")
        except Exception as e:
            # 网络模块未就绪时静默失败
            pass

    # ---------- 电源调度 ----------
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

    # ---------- 关闭事件 ----------
    def closeEvent(self, event):
        event.ignore()
        if hasattr(self, 'power_scheduler'):
            self.power_scheduler.stop()
        if self._shutdown_dialog:
            self._shutdown_dialog.reject()
            self._shutdown_dialog = None
        logger.info("横版主窗口已关闭（最小化到托盘）")