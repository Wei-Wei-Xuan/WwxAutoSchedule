"""
ui/settings.py
设置与工具窗口集合：主设置窗口、屏保设置、课表导入。
倒计时工具已抽离到独立的 countdown.py 模块。
新增：外观设置入口（原配色管理）
新增：意见反馈入口（7.0 新增）
增加日志记录
"""
import os
import json
import webbrowser
from datetime import datetime, timedelta
from typing import Dict, Any

from PyQt5.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QGridLayout, QPushButton, QLabel,
    QInputDialog, QMessageBox, QApplication, QDesktopWidget, QFileDialog,
    QWidget, QCheckBox, QSpinBox, QComboBox, QDateEdit, QScrollArea
)
from PyQt5.QtCore import Qt, pyqtSignal, QDate, QTimer
from PyQt5.QtGui import QFont, QIcon

from ui.base_window import BaseWindow
from ui.idle_autoclose import IdleAutoClose
from ui.countdown import CountdownWindow
from ui.schedule_creator import ScheduleCreatorWindow
from ui.theme_preferences_window import ThemePreferencesWindow
from core.config_manager import ConfigManager
from utils.file_utils import get_data_path, safe_read_json, safe_write_json
from core.schedule_manager import ScheduleManager
from utils.logger import get_logger

logger = get_logger(__name__)


class SettingsWindow(QDialog, BaseWindow):
    """主程序设置窗口 - 独立非模态"""
    request_reload_schedule = pyqtSignal()
    request_close_app = pyqtSignal()

    def __init__(self, main_window, parent=None):
        super().__init__(parent)
        self.tkRun = main_window
        self.logger = logger

        self.setModal(False)
        self.setWindowFlags(Qt.Window | Qt.FramelessWindowHint | Qt.WindowMinMaxButtonsHint)

        self._init_module()
        # 45 秒无操作自动关闭：误触后不会一直挡住主界面。
        # 只要还有其它窗口（如课表编辑器）或模态框开着，就暂缓，绝不误关。
        self._idle_autoclose = IdleAutoClose(self, 45, guard=self._allow_idle_close)
        # 启动定时器定期检查未读消息
        self._unread_check_timer = QTimer(self)
        self._unread_check_timer.timeout.connect(self._update_feedback_button_style)
        self._unread_check_timer.start(10000)  # 每10秒检查一次
        logger.info("设置窗口已打开")

    def _allow_idle_close(self) -> bool:
        """
        是否允许空闲自动关闭本窗口。
        只要还存在其它可见窗口（例如课表编辑器、外观设置）或模态对话框，
        就返回 False —— 用户很可能正在配置，不能被自动关掉。
        """
        try:
            if QApplication.activeModalWidget() is not None:
                return False
            for widget in QApplication.topLevelWidgets():
                if widget is self or widget is self.tkRun:
                    continue
                if not widget.isVisible():
                    continue
                if widget.windowType() in (Qt.Popup, Qt.ToolTip):
                    continue
                return False
            return True
        except Exception as e:
            logger.error(f"判断空闲关闭条件失败: {e}", exc_info=True)
            return False

    def _init_module(self):
        self.setWindowTitle('课表设置')
        self.setWindowIcon(QIcon(self._get_resource_path('icon.ico')))

        screen_rect = QDesktopWidget().availableGeometry()
        init_width = int(screen_rect.width() * 0.4)
        init_height = int(screen_rect.height() * 0.5)
        self.resize(init_width, init_height)

        self.setStyleSheet(f"""
            QDialog {{
                background-color: {self.theme_manager.get_background_color()};
            }}
            QLabel {{
                color: {self.theme_manager.get_text_color()};
                font-family: SimSun;
                font-size: 14px;
            }}
            QPushButton {{
                background-color: {self.theme_manager.get_primary_color()};
                color: {self.theme_manager.get_text_color()};
                border: none;
                border-radius: 5px;
                font-family: SimSun;
                font-size: 14px;
                height: 40px;
            }}
            QPushButton:hover {{
                background-color: {self.theme_manager.get_primary_hover()};
            }}
            QPushButton:pressed {{
                background-color: {self.theme_manager.get_primary_pressed()};
            }}
        """)

        self.title_bar = QWidget()
        self.title_bar.setFixedHeight(30)
        self.title_layout = QHBoxLayout(self.title_bar)
        self.title_layout.setContentsMargins(5, 0, 5, 0)
        self.title_layout.setSpacing(5)

        self.title_label = QLabel("课表设置")
        self.title_label.setStyleSheet(self.theme_manager.get_title_label_style())
        self.title_layout.addWidget(self.title_label)
        self.title_layout.addStretch()

        self.main_layout = QVBoxLayout(self)
        self.main_layout.setContentsMargins(0, 0, 0, 0)
        self.main_layout.setSpacing(0)

        self.main_layout.addWidget(self.title_bar)

        self.content_layout = QVBoxLayout()
        self.content_layout.setContentsMargins(20, 20, 20, 20)
        self.content_layout.setSpacing(15)
        self.main_layout.addLayout(self.content_layout)

        self.buttons_layout = QGridLayout()
        self.buttons_layout.setSpacing(15)

        # 行0: 作者及更多（占两列）
        self.author_btn = QPushButton("👤 作者及更多")
        self.author_btn.clicked.connect(self._show_author_window)
        self.buttons_layout.addWidget(self.author_btn, 0, 0, 1, 2)

        # 行1: 创建新课表 和 外观设置
        self.reserve_btn1 = QPushButton("📝 创建新的课表")
        self.reserve_btn1.clicked.connect(self._reserve_func1)
        self.buttons_layout.addWidget(self.reserve_btn1, 1, 0)

        self.theme_btn = QPushButton("🎨 外观设置")
        self.theme_btn.clicked.connect(self._open_theme_preferences)
        self.buttons_layout.addWidget(self.theme_btn, 1, 1)

        # 行2: 倒计时工具 和 计算器
        self.reserve_btn3 = QPushButton("⏳ 倒计时工具")
        self.reserve_btn3.clicked.connect(self._reserve_func3)
        self.buttons_layout.addWidget(self.reserve_btn3, 2, 0)

        self.reserve_btn4 = QPushButton("🧮 简易计算器")
        self.reserve_btn4.clicked.connect(self._reserve_func4)
        self.buttons_layout.addWidget(self.reserve_btn4, 2, 1)

        # 行3: 自动开关机 和 切换窗口模式
        self.power_btn = QPushButton("⚙ 自动开关机")
        self.power_btn.clicked.connect(self._open_power_schedule)
        self.buttons_layout.addWidget(self.power_btn, 3, 0)

        self.mode_btn = QPushButton("🔄 切换窗口模式（竖版/横条）")
        self.mode_btn.clicked.connect(self._toggle_window_mode)
        self.buttons_layout.addWidget(self.mode_btn, 3, 1)

        # 行4: 意见反馈（占两列）【7.0 新增】
        self.feedback_btn = QPushButton("💬 意见反馈")
        self.feedback_btn.clicked.connect(self._open_feedback)
        self.buttons_layout.addWidget(self.feedback_btn, 4, 0, 1, 2)
        # 初始更新样式
        self._update_feedback_button_style()

        self.content_layout.addLayout(self.buttons_layout)

        self.close_btn = QPushButton("关闭此窗口（设置窗口）")
        self.close_btn.setFixedHeight(45)
        self.close_btn.clicked.connect(self.reject)
        self.content_layout.addWidget(self.close_btn, alignment=Qt.AlignCenter)

        self.close_main_win = QPushButton("⚠️关闭课表程序（主程序）")
        self.close_main_win.setFixedHeight(45)
        self.close_main_win.clicked.connect(self._close_main_win)
        self.content_layout.addWidget(self.close_main_win, alignment=Qt.AlignCenter)

        self.drag_pos = None
        self.title_bar.mousePressEvent = self._on_title_bar_press
        self.title_bar.mouseMoveEvent = self._on_title_bar_move

        logger.debug("[设置窗口] UI 初始化完成")

    # ================= 窗口拖动 =================
    def _on_title_bar_press(self, event):
        if event.button() == Qt.LeftButton:
            self.drag_pos = event.globalPos() - self.frameGeometry().topLeft()
            event.accept()

    def _on_title_bar_move(self, event):
        if event.buttons() == Qt.LeftButton and self.drag_pos is not None:
            self.move(event.globalPos() - self.drag_pos)
            event.accept()

    # ================= 功能按钮 =================
    def _show_author_window(self):
        try:
            html_path = self._get_resource_path('about.html')
            if os.path.exists(html_path):
                webbrowser.open(html_path)
            author_win = QDialog(self)
            author_win.setWindowTitle("作者信息")
            author_win.setWindowFlags(Qt.FramelessWindowHint | Qt.Dialog)
            author_win.setMinimumSize(200, 150)
            author_win.setStyleSheet(self.theme_manager.get_am_pm_btn_style())

            layout = QVBoxLayout(author_win)
            layout.setContentsMargins(20, 20, 20, 20)
            layout.setSpacing(15)

            label = QLabel("开发作者：2025届 高二3班 魏苇轩\n版本号：7.5")
            label.setAlignment(Qt.AlignCenter)
            label.setStyleSheet(self.theme_manager.get_normal_btn_style())
            layout.addWidget(label)

            close_btn = QPushButton("关闭")
            close_btn.clicked.connect(author_win.close)
            layout.addWidget(close_btn, alignment=Qt.AlignCenter)

            layout.setSizeConstraint(QVBoxLayout.SetMinimumSize)
            author_win.exec_()
        except Exception as e:
            logger.error(f"显示作者窗口失败: {e}", exc_info=True)

    def _open_theme_preferences(self):
        try:
            win = ThemePreferencesWindow(self)
            win.exec_()
        except Exception as e:
            logger.error(f"打开外观设置失败: {e}", exc_info=True)

    def _reserve_func1(self):
        try:
            window = ScheduleCreatorWindow(parent=None, modal=False)
            window.show()
            logger.info("打开课表创建窗口")
        except Exception as e:
            logger.error(f"打开课表创建窗口失败: {e}", exc_info=True)

    def _reserve_func3(self):
        try:
            window = CountdownWindow(parent=self)
            window.exec_()
        except Exception as e:
            logger.error(f"打开倒计时工具失败: {e}", exc_info=True)

    def _reserve_func4(self):
        try:
            os.startfile('calc.exe')
        except Exception as e:
            logger.error(f"打开计算器失败: {e}", exc_info=True)

    def _open_power_schedule(self):
        try:
            from ui.power_schedule_window import PowerScheduleWindow
            win = PowerScheduleWindow(parent=None)
            win.show()
        except Exception as e:
            logger.error(f"打开电源调度窗口失败: {e}", exc_info=True)

    def _toggle_window_mode(self):
        try:
            from hardware.system_utils import restart_application
            config_mgr = ConfigManager()
            current = config_mgr.get_window_mode()
            new_mode = "topbar" if current == "vertical" else "vertical"
            config_mgr.set_window_mode(new_mode)
            logger.info(f"切换窗口模式至：{new_mode}")
            restart_application()
        except Exception as e:
            logger.error(f"切换窗口模式失败: {e}", exc_info=True)

    def _close_main_win(self):
        try:
            if QMessageBox.question(self, "确认", "确定要关闭程序吗？", QMessageBox.Yes | QMessageBox.No) == QMessageBox.Yes:
                logger.info("用户关闭主程序")
                self.request_close_app.emit()
        except Exception as e:
            logger.error(f"关闭主程序失败: {e}", exc_info=True)

    # ================= 【7.0 新增】意见反馈 =================
    def _open_feedback(self):
        """打开意见反馈窗口（无弹窗，直接打开）"""
        try:
            from ui.feedback_window import FeedbackWindow
            from ui.admin_window import AdminWindow
            from admin.admin_auth import AdminAuth

            admin_auth = AdminAuth()

            if admin_auth.is_admin_mode:
                # 管理员模式：直接打开管理员窗口（U盘已插入）
                win = AdminWindow(self)
                win.show()
            else:
                # 普通用户模式：直接打开反馈窗口
                win = FeedbackWindow(self)
                win.show()

            # 清除未读标记（打开窗口后星号消失）
            self._update_feedback_button_style()

        except Exception as e:
            logger.error(f"打开意见反馈失败：{e}", exc_info=True)
            QMessageBox.critical(self, "错误", f"打开意见反馈失败：{e}")

    def _update_feedback_button_style(self):
        """更新意见反馈按钮样式（星号指示未读消息）"""
        try:
            from admin.message_store import MessageStore
            from network.client_manager import ClientManager

            store = MessageStore()
            client_mgr = ClientManager()
            my_id = client_mgr.get_my_id()

            unread = store.get_unread_count(my_id)

            if unread > 0:
                self.feedback_btn.setText("💬 意见反馈 *")
                self.feedback_btn.setStyleSheet("""
                    QPushButton {
                        background-color: #e67e22;
                        color: white;
                        border: none;
                        border-radius: 5px;
                        font-family: SimSun;
                        font-size: 14px;
                        height: 40px;
                    }
                    QPushButton:hover {
                        background-color: #d35400;
                    }
                """)
                logger.debug(f"[设置窗口] 更新按钮：有 {unread} 条未读")
            else:
                self.feedback_btn.setText("💬 意见反馈")
                self.feedback_btn.setStyleSheet("""
                    QPushButton {
                        background-color: #8e44ad;
                        color: white;
                        border: none;
                        border-radius: 5px;
                        font-family: SimSun;
                        font-size: 14px;
                        height: 40px;
                    }
                    QPushButton:hover {
                        background-color: #6c3483;
                    }
                """)
        except Exception as e:
            # 模块未初始化时使用默认样式
            logger.debug(f"更新反馈按钮样式失败（网络模块可能未就绪）：{e}")
            self.feedback_btn.setText("💬 意见反馈")
            self.feedback_btn.setStyleSheet("""
                QPushButton {
                    background-color: #8e44ad;
                    color: white;
                    border: none;
                    border-radius: 5px;
                    font-family: SimSun;
                    font-size: 14px;
                    height: 40px;
                }
                QPushButton:hover {
                    background-color: #6c3483;
                }
            """)

    def closeEvent(self, event):
        if hasattr(self, '_unread_check_timer'):
            self._unread_check_timer.stop()
        event.accept()


# ================= 屏保设置窗口（保持不变，增加日志） =================
class ScreensaverSettingsWindow(QDialog, BaseWindow):
    """放学屏保设置窗口"""
    def __init__(self, config: Dict[str, Any], parent=None):
        super().__init__(parent)
        self.config = dict(config)
        self._init_ui()

    def _init_ui(self):
        self.setWindowTitle("屏保设置")
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Dialog)
        self.setModal(True)
        self.setFixedSize(420, 520)
        self.setStyleSheet("""
            QDialog { background-color: #1E1E2E; }
            QLabel, QCheckBox { color: #ddd; font-family: "Microsoft YaHei"; font-size: 13px; }
            QComboBox, QDateEdit, QSpinBox { color: #ddd; background-color: #2A2A3E; border: 1px solid #444; border-radius: 4px; padding: 4px; }
            QPushButton { background-color: #4A4A7C; color: white; border: none; border-radius: 6px; padding: 8px 20px; font-size: 14px; }
            QPushButton:hover { background-color: #5A5A9C; }
        """)

        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(20, 15, 20, 15)
        main_layout.setSpacing(12)

        title = QLabel("⏱ 屏保设置")
        title.setStyleSheet("color: #fff; font-size: 18px; font-weight: bold;")
        title.setAlignment(Qt.AlignCenter)
        main_layout.addWidget(title)

        self.cb_enabled = QCheckBox("启用屏保模式（放学期间闲置自动全屏）")
        self.cb_enabled.setChecked(self.config.get("enabled", True))
        main_layout.addWidget(self.cb_enabled)

        idle_layout = QHBoxLayout()
        idle_layout.addWidget(QLabel("闲置时间："))
        self.spinbox_idle = QSpinBox()
        self.spinbox_idle.setRange(10, 3600)
        self.spinbox_idle.setValue(self.config.get("idle_timeout_seconds", 300))
        self.spinbox_idle.setSuffix(" 秒")
        idle_layout.addWidget(self.spinbox_idle)
        main_layout.addLayout(idle_layout)

        mode_layout = QHBoxLayout()
        mode_layout.addWidget(QLabel("显示模式："))
        self.combo_mode = QComboBox()
        self.combo_mode.addItem("完全全屏", "fullscreen")
        self.combo_mode.addItem("窗口最大化", "maximized")
        self.combo_mode.setCurrentIndex(0 if self.config.get("display_mode") == "fullscreen" else 1)
        mode_layout.addWidget(self.combo_mode)
        main_layout.addLayout(mode_layout)

        self.cb_exam = QCheckBox("显示中/高考倒计时")
        self.cb_exam.setChecked(self.config.get("show_gaokao_zhongkao", True))
        self.cb_exam.toggled.connect(self._toggle_exam_dates)
        main_layout.addWidget(self.cb_exam)

        self.date_gaokao = QDateEdit()
        self.date_gaokao.setCalendarPopup(True)
        self.date_gaokao.setDisplayFormat("yyyy-MM-dd")
        self.date_gaokao.setDate(QDate.fromString(self.config.get("gaokao_date", "2028-06-07"), "yyyy-MM-dd"))

        self.date_zhongkao = QDateEdit()
        self.date_zhongkao.setCalendarPopup(True)
        self.date_zhongkao.setDisplayFormat("yyyy-MM-dd")
        self.date_zhongkao.setDate(QDate.fromString(self.config.get("zhongkao_date", "2028-06-15"), "yyyy-MM-dd"))

        gk_layout = QHBoxLayout()
        gk_layout.addWidget(QLabel("高考：")); gk_layout.addWidget(self.date_gaokao)
        main_layout.addLayout(gk_layout)

        zk_layout = QHBoxLayout()
        zk_layout.addWidget(QLabel("中考：")); zk_layout.addWidget(self.date_zhongkao)
        main_layout.addLayout(zk_layout)

        self._toggle_exam_dates(self.cb_exam.isChecked())

        self.cb_custom = QCheckBox("显示自定义倒计时")
        self.cb_custom.setChecked(self.config.get("show_custom_countdowns", True))
        main_layout.addWidget(self.cb_custom)

        btn_layout = QHBoxLayout()
        save_btn = QPushButton("保存")
        save_btn.clicked.connect(self.accept)
        cancel_btn = QPushButton("取消")
        cancel_btn.setStyleSheet("background-color: #555;")
        cancel_btn.clicked.connect(self.reject)
        btn_layout.addWidget(save_btn)
        btn_layout.addWidget(cancel_btn)
        main_layout.addLayout(btn_layout)

    def _toggle_exam_dates(self, checked: bool):
        self.date_gaokao.setEnabled(checked)
        self.date_zhongkao.setEnabled(checked)

    def get_config(self) -> Dict[str, Any]:
        return {
            "enabled": self.cb_enabled.isChecked(),
            "idle_timeout_seconds": self.spinbox_idle.value(),
            "display_mode": self.combo_mode.currentData(),
            "show_gaokao_zhongkao": self.cb_exam.isChecked(),
            "show_custom_countdowns": self.cb_custom.isChecked(),
            "gaokao_date": self.date_gaokao.date().toString("yyyy-MM-dd"),
            "zhongkao_date": self.date_zhongkao.date().toString("yyyy-MM-dd")
        }


# ================= 导入课表窗口（保持不变，增加日志） =================
class ImportScheduleWindow(QDialog, BaseWindow):
    """导入课表窗口"""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.selected_path = None
        self._init_ui()

    def _init_ui(self):
        self.setWindowTitle("选择课表JSON文件")
        self.setFixedSize(400, 150)
        layout = QVBoxLayout(self)

        select_btn = QPushButton("浏览并选择课表文件（.json）")
        select_btn.clicked.connect(self._select_file)
        layout.addWidget(select_btn)

        btn_layout = QHBoxLayout()
        confirm_btn = QPushButton("确认")
        confirm_btn.clicked.connect(self.accept)
        cancel_btn = QPushButton("取消")
        cancel_btn.clicked.connect(self.reject)
        btn_layout.addWidget(confirm_btn)
        btn_layout.addWidget(cancel_btn)
        layout.addLayout(btn_layout)

    def _select_file(self):
        try:
            data_dir = get_data_path()
            file_path, _ = QFileDialog.getOpenFileName(
                self,
                "选择课表文件",
                data_dir,
                "JSON Files (*.json);;All Files (*)"
            )
            if file_path:
                self.selected_path = file_path
                QMessageBox.information(self, "提示", f"已选择文件：{file_path}")
                logger.info(f"导入课表文件：{file_path}")
        except Exception as e:
            logger.error(f"选择课表文件失败: {e}", exc_info=True)