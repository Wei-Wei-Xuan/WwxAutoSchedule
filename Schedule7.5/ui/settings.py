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
from datetime import datetime, timedelta
from typing import Dict, Any

from PyQt5.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QGridLayout, QPushButton, QLabel,
    QInputDialog, QMessageBox, QApplication, QDesktopWidget, QFileDialog,
    QWidget, QCheckBox, QSpinBox, QDoubleSpinBox, QSlider, QComboBox,
    QDateEdit, QScrollArea, QColorDialog
)
from PyQt5.QtCore import Qt, pyqtSignal, QDate, QTimer, QUrl
from PyQt5.QtGui import QDesktopServices, QFont, QIcon, QColor

from ui.base_window import BaseWindow
from ui.idle_autoclose import IdleAutoClose
from ui.countdown import CountdownWindow
from ui.schedule_creator import ScheduleCreatorWindow
from ui.theme_preferences_window import ThemePreferencesWindow
from core.config_manager import ConfigManager
from utils.file_utils import get_data_path, safe_read_json, safe_write_json
from core.schedule_manager import ScheduleManager
from utils.logger import get_logger
from version import APP_VERSION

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
        # 独立顶层窗口：不能带 parent，否则会被主窗口"属主"关系绑住。
        # 7.8：只有主窗口保持置顶，设置/工具窗口允许被其它窗口遮挡。
        self.setWindowFlags(
            Qt.Window | Qt.FramelessWindowHint | Qt.WindowMinMaxButtonsHint
        )

        self._init_module()
        # 25 秒无操作自动关闭：误触后不会一直挡住主界面。
        # 只要还有其它窗口（如课表编辑器）或模态框开着，就暂缓，绝不误关。
        self._idle_autoclose = IdleAutoClose(self, 25, guard=self._allow_idle_close)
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
        # 8.0：多了一行「配置今日作业」，768p 屏幕上按 50% 高度会挤，改成 62% 并给下限
        init_height = max(int(screen_rect.height() * 0.62), 560)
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

        # 行2: 配置今日作业（8.0：课程按钮去掉后，这里是唯一稳定的作业入口）
        self.homework_btn = QPushButton("📝 配置今日作业")
        self.homework_btn.setToolTip("登记/修改今天的作业，晚自习横条会滚动显示")
        self.homework_btn.clicked.connect(self._open_homework)
        self.buttons_layout.addWidget(self.homework_btn, 2, 0, 1, 2)

        # 行3: 壁纸管理 和 倒计时
        self.wallpaper_btn = QPushButton("🖼️ 壁纸管理")
        self.wallpaper_btn.clicked.connect(self._open_wallpaper_manager)
        self.buttons_layout.addWidget(self.wallpaper_btn, 3, 0)

        self.reserve_btn3 = QPushButton("⏳ 倒计时工具")
        self.reserve_btn3.clicked.connect(self._reserve_func3)
        self.buttons_layout.addWidget(self.reserve_btn3, 3, 1)

        # 行4: 简易计算器 和 自动开关机
        self.reserve_btn4 = QPushButton("🧮 简易计算器")
        self.reserve_btn4.clicked.connect(self._reserve_func4)
        self.buttons_layout.addWidget(self.reserve_btn4, 4, 0)

        self.power_btn = QPushButton("⚙ 自动关机设置")
        self.power_btn.clicked.connect(self._open_power_schedule)
        self.buttons_layout.addWidget(self.power_btn, 4, 1)

        # 行5: 切换窗口模式 和 意见反馈
        self.mode_btn = QPushButton("🔄 切换窗口模式")
        self.mode_btn.clicked.connect(self._toggle_window_mode)
        self.buttons_layout.addWidget(self.mode_btn, 5, 0)

        self.feedback_btn = QPushButton("💬 意见反馈")
        self.feedback_btn.clicked.connect(self._open_feedback)
        self.buttons_layout.addWidget(self.feedback_btn, 5, 1)

        # 行6: 横版窗口设置（缩放 / 透明度 / 鼠标穿透 / 作业字幕）
        self.topbar_btn = QPushButton("🖥️ 横版窗口设置")
        self.topbar_btn.clicked.connect(self._open_topbar_settings)
        self.buttons_layout.addWidget(self.topbar_btn, 6, 0, 1, 2)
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
    def _open_about_html(self):
        """打开随程序打包的 about.html（开发历程）。"""
        try:
            path = self._get_resource_path("about.html")
            if not os.path.exists(path):
                QMessageBox.warning(
                    None, "找不到 About 页面",
                    f"没有找到 about.html：\n{path}\n\n"
                    "如果是打包版，请确认 about.html 已随程序一起安装。"
                )
                return False
            ok = QDesktopServices.openUrl(QUrl.fromLocalFile(path))
            if not ok:
                # 少数机器没有注册默认浏览器，退回 Windows 的 startfile
                os.startfile(path)
            logger.info(f"已打开 About 页面：{path}")
            return True
        except Exception as e:
            logger.error(f"打开 About 页面失败: {e}", exc_info=True)
            QMessageBox.warning(None, "打开失败", f"无法打开 About 页面：{e}")
            return False

    def _show_author_window(self):
        try:
            # 8.0：作者窗口里已有「📖 打开 About（开发历程）」按钮，
            # 点「作者及更多」时不再自动弹浏览器。
            author_win = QDialog(self)
            author_win.setWindowTitle("作者信息")
            author_win.setWindowFlags(Qt.FramelessWindowHint | Qt.Dialog)
            author_win.setMinimumSize(360, 340)
            author_win.setStyleSheet(self.theme_manager.get_am_pm_btn_style())

            layout = QVBoxLayout(author_win)
            layout.setContentsMargins(20, 20, 20, 20)
            layout.setSpacing(10)

            label = QLabel(f"开发作者：2025届 高二3班 魏苇轩\n版本号：{APP_VERSION}")
            label.setAlignment(Qt.AlignCenter)
            label.setStyleSheet(self.theme_manager.get_normal_btn_style())
            layout.addWidget(label)

            cfg = ConfigManager().get_github_update()
            pending = (cfg.get("pending_version") or "").strip()
            try:
                interval_min = int(float(cfg.get("interval_hours", 0.5)) * 60)
            except (TypeError, ValueError):
                interval_min = 30
            if pending:
                status_text = f"更新状态：v{pending} 已下载，重启后自动安装"
            elif cfg.get("enabled", True):
                status_text = f"自动检查：已开启（每 {interval_min} 分钟，静默下载）"
            else:
                status_text = "自动检查：已关闭"
            status_label = QLabel(status_text)
            status_label.setAlignment(Qt.AlignCenter)
            status_label.setWordWrap(True)
            layout.addWidget(status_label)

            chk = QCheckBox("自动检查 GitHub 更新")
            chk.setChecked(bool(cfg.get("enabled", True)))
            chk.stateChanged.connect(
                lambda state: ConfigManager().set_github_update(enabled=bool(state))
            )
            layout.addWidget(chk)

            check_btn = QPushButton("检查更新")
            check_btn.clicked.connect(lambda: self._manual_check_update(check_btn))
            layout.addWidget(check_btn)

            time_btn = QPushButton("同步系统时间")
            time_btn.clicked.connect(lambda: self._manual_time_sync(time_btn))
            layout.addWidget(time_btn)

            task_btn = QPushButton("开机自动校时（需管理员）")
            task_btn.clicked.connect(lambda: self._install_time_task(task_btn))
            layout.addWidget(task_btn)

            about_btn = QPushButton("📖 打开 About（开发历程）")
            about_btn.clicked.connect(self._open_about_html)
            layout.addWidget(about_btn)

            close_btn = QPushButton("关闭")
            close_btn.clicked.connect(author_win.close)
            layout.addWidget(close_btn, alignment=Qt.AlignCenter)

            layout.setSizeConstraint(QVBoxLayout.SetMinimumSize)
            author_win.exec_()
        except Exception as e:
            logger.error(f"显示作者窗口失败: {e}", exc_info=True)

    # ---------- 手动检查更新 ----------
    def _manual_check_update(self, button):
        """
        手动检查更新。

        7.8 加固：旧版把 QMessageBox 放在临时闭包里，设置窗口被 25/45 秒空闲
        自动关闭后，信号回来时父窗口已销毁，PyQt5 会在 slot 里抛异常并 qFatal
        闪退。这里改为绑定方法 + 无父窗口弹窗 + 检查期间暂停空闲关闭 + 超时兜底。
        """
        app = QApplication.instance()
        gu = getattr(app, "_github_updater", None) if app else None
        if gu is None:
            QMessageBox.information(None, "检查更新", "自动更新模块未初始化，请查看日志。")
            return
        if getattr(self, "_update_checking", False):
            QMessageBox.information(None, "检查更新", "正在检查或下载中，请稍候。")
            return

        self._update_checking = True
        self._manual_check_button = button
        try:
            button.setEnabled(False)
            button.setText("检查中…")
        except Exception:
            pass
        try:
            if hasattr(self, "_idle_autoclose") and self._idle_autoclose:
                self._idle_autoclose.stop()
        except Exception:
            pass

        try:
            gu.check_finished.disconnect(self._on_manual_check_finished)
        except Exception:
            pass
        gu.check_finished.connect(self._on_manual_check_finished)

        # 90 秒兜底：网络卡住时按钮不会永远灰着
        if not hasattr(self, "_update_check_timeout"):
            self._update_check_timeout = QTimer(self)
            self._update_check_timeout.setSingleShot(True)
            self._update_check_timeout.timeout.connect(
                lambda: self._on_manual_check_finished(False, "检查超时，请稍后再试")
            )
        self._update_check_timeout.start(90 * 1000)

        try:
            gu.check_now(manual=True)
        except Exception as e:
            logger.error(f"手动检查更新失败：{e}", exc_info=True)
            self._on_manual_check_finished(False, f"检查更新失败：{e}")

    def _on_manual_check_finished(self, found, message):
        try:
            if hasattr(self, "_update_check_timeout"):
                self._update_check_timeout.stop()
            button = getattr(self, "_manual_check_button", None)
            if button is not None:
                try:
                    button.setEnabled(True)
                    button.setText("检查更新")
                except RuntimeError:
                    pass
            self._update_checking = False
            try:
                app = QApplication.instance()
                gu = getattr(app, "_github_updater", None) if app else None
                if gu is not None:
                    gu.check_finished.disconnect(self._on_manual_check_finished)
            except Exception:
                pass
            try:
                if hasattr(self, "_idle_autoclose") and self._idle_autoclose:
                    self._idle_autoclose.start()
            except Exception:
                pass
            QMessageBox.information(None, "检查更新", message or "检查完成")
        except Exception as e:
            logger.error(f"处理检查更新结果失败：{e}", exc_info=True)

    # ---------- 手动校时 ----------
    def _manual_time_sync(self, button):
        from utils.time_sync import TimeSyncWorker
        if TimeSyncWorker is None:
            QMessageBox.information(self, "同步系统时间", "该功能只在 Windows 上可用。")
            return
        button.setEnabled(False)
        button.setText("同步中…")
        worker = TimeSyncWorker(allow_uac=True)

        def on_done(result):
            try:
                button.setEnabled(True)
                button.setText("同步系统时间")
            except Exception:
                pass
            ok = bool(result.get("ok"))
            text = "时间已校准" if ok else f"校时失败：{result.get('reason', '未知原因')}"
            detail = result.get("detail") or ""
            if detail:
                text += f"\n\n{detail}"
            QMessageBox.information(None, "同步系统时间", text)

        worker.done.connect(on_done)
        worker.start()
        self._time_worker = worker   # 持有引用，避免 QThread 被回收

    # ---------- 注册开机校时任务 ----------
    def _install_time_task(self, button):
        from utils.time_sync import TaskInstallWorker
        if TaskInstallWorker is None:
            QMessageBox.information(self, "开机自动校时", "该功能只在 Windows 上可用。")
            return
        button.setEnabled(False)
        button.setText("注册中…")
        worker = TaskInstallWorker()

        def on_done(result):
            try:
                button.setEnabled(True)
                button.setText("开机自动校时（需管理员）")
            except Exception:
                pass
            ok = bool(result.get("ok"))
            QMessageBox.information(
                None, "开机自动校时",
                ("已注册：登录后 20 秒以 SYSTEM 身份校时。" if ok else "注册失败：")
                + ("\n\n" + str(result.get("detail", "")) if result.get("detail") else "")
            )

        worker.done.connect(on_done)
        worker.start()
        self._task_worker = worker

    def _open_theme_preferences(self):
        try:
            from ui.window_registry import open_tool_window
            open_tool_window(
                "theme",
                lambda: ThemePreferencesWindow(parent=None, main_window=self.tkRun),
                owner=self,
                offset=30,
            )
            logger.info("打开外观设置窗口")
        except Exception as e:
            logger.error(f"打开外观设置失败: {e}", exc_info=True)

    def _open_wallpaper_manager(self):
        try:
            from ui.wallpaper_import_window import open_wallpaper_window
            open_wallpaper_window(self.tkRun, owner=self)
            logger.info("打开壁纸管理窗口")
        except Exception as e:
            logger.error(f"打开壁纸管理失败: {e}", exc_info=True)
            QMessageBox.critical(self, "错误", f"打开壁纸管理失败：{e}")

    def _open_homework(self):
        """8.0：设置里的「配置今日作业」入口。"""
        try:
            from ui.homework_window import open_homework_window
            open_homework_window(self.tkRun, owner=self)
        except Exception as e:
            logger.error(f"打开作业窗口失败: {e}", exc_info=True)
            QMessageBox.warning(self, "打开失败", f"无法打开作业窗口：{e}")

    def _open_topbar_settings(self):
        try:
            dialog = TopBarSettingsDialog(self)
            dialog.exec_()
        except Exception as e:
            logger.error(f"打开横版窗口设置失败: {e}", exc_info=True)
            QMessageBox.warning(self, "无法打开", f"打开横版窗口设置失败：{e}")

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
            from ui.evening_switch import mark_manual_window_mode
            config_mgr = ConfigManager()
            current = config_mgr.get_window_mode()
            new_mode = "topbar" if current == "vertical" else "vertical"
            config_mgr.set_window_mode(new_mode)
            # 8.0：手动选过模式，今天就不再被晚自习自动切换覆盖
            mark_manual_window_mode()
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

    def showEvent(self, event):
        # 窗口复用（再次点击"设置"）时，重新开始空闲倒计时与未读检查
        super().showEvent(event)
        try:
            if hasattr(self, '_idle_autoclose') and self._idle_autoclose is not None:
                self._idle_autoclose.start()
            if hasattr(self, '_unread_check_timer') and self._unread_check_timer is not None:
                self._unread_check_timer.start(10000)
        except Exception:
            pass

    def closeEvent(self, event):
        if hasattr(self, '_unread_check_timer'):
            self._unread_check_timer.stop()
        if hasattr(self, '_idle_autoclose') and self._idle_autoclose is not None:
            self._idle_autoclose.stop()
        event.accept()


def open_settings_window(main_window):
    """从主窗口/横条窗口打开设置窗口：独立、非模态、同 key 只保留一个。"""
    from ui.window_registry import open_tool_window

    def _create():
        window = SettingsWindow(main_window, None)
        try:
            window.request_close_app.connect(main_window._close_app)
        except Exception:
            pass
        return window

    return open_tool_window("settings", _create, owner=main_window, offset=18)


class TopBarSettingsDialog(QDialog, BaseWindow):
    """横版窗口外观设置：高度、整体缩放、透明度、鼠标穿透。"""

    def __init__(self, parent=None):
        super().__init__(None)
        self.setModal(True)
        self.setWindowFlags(Qt.Window | Qt.FramelessWindowHint | Qt.Dialog)
        self.setWindowTitle("横版窗口设置")
        self.setFixedSize(600, 700)
        self.setStyleSheet(f"""
            QDialog {{ background-color: {self.theme_manager.get_background_color()}; }}
            QLabel {{ color: {self.theme_manager.get_text_color()}; font-size: 14px; }}
            QPushButton {{
                background-color: {self.theme_manager.get_primary_color()};
                color: {self.theme_manager.get_text_color()}; border: none;
                border-radius: 6px; padding: 9px 18px; font-size: 14px;
            }}
            QPushButton:hover {{ background-color: {self.theme_manager.get_primary_hover()}; }}
            QPushButton#cancel {{ background-color: #95A5A6; color: white; }}
        """)

        self.cfg = ConfigManager().get_topbar_config()
        self._homework_color = str(self.cfg.get("homework_text_color", "#FFFFFF"))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 22)
        layout.setSpacing(14)

        title = QLabel("🖥️ 横版窗口设置")
        title.setStyleSheet("font-size: 20px; font-weight: bold;")
        layout.addWidget(title)
        hint = QLabel(
            "高度/缩放/透明度在重启后生效；作业字幕的字号和速度保存后立即生效。\n"
            "「鼠标穿透」会让横条完全不抢点击，开启后请用托盘图标关闭。"
        )
        hint.setWordWrap(True)
        hint.setStyleSheet("font-size: 12px; color: #7F8C8D;")
        layout.addWidget(hint)

        # 高度
        row1 = QHBoxLayout()
        row1.addWidget(QLabel("横条高度："))
        self.height_spin = QDoubleSpinBox()
        self.height_spin.setRange(2.5, 12.0)
        self.height_spin.setSingleStep(0.5)
        self.height_spin.setDecimals(1)
        self.height_spin.setSuffix(" % 屏幕高")
        self.height_spin.setValue(float(self.cfg.get("height_percent", 5.5)))
        self.height_spin.setMinimumHeight(38)
        row1.addWidget(self.height_spin)
        row1.addStretch()
        layout.addLayout(row1)

        # 缩放
        row2 = QHBoxLayout()
        row2.addWidget(QLabel("按钮/文字缩放："))
        self.scale_spin = QDoubleSpinBox()
        self.scale_spin.setRange(0.7, 2.0)
        self.scale_spin.setSingleStep(0.1)
        self.scale_spin.setDecimals(1)
        self.scale_spin.setSuffix(" 倍")
        self.scale_spin.setValue(float(self.cfg.get("scale", 1.0)))
        self.scale_spin.setMinimumHeight(38)
        row2.addWidget(self.scale_spin)
        row2.addStretch()
        layout.addLayout(row2)

        # 透明度
        row3 = QHBoxLayout()
        row3.addWidget(QLabel("静止透明度："))
        self.opacity_slider = QSlider(Qt.Horizontal)
        self.opacity_slider.setRange(40, 100)
        self.opacity_slider.setValue(int(float(self.cfg.get("opacity", 0.90)) * 100))
        self.opacity_slider.setMinimumHeight(36)
        row3.addWidget(self.opacity_slider, stretch=1)
        self.opacity_label = QLabel(f"{self.opacity_slider.value()}%")
        self.opacity_label.setFixedWidth(46)
        row3.addWidget(self.opacity_label)
        layout.addLayout(row3)
        self.opacity_slider.valueChanged.connect(
            lambda v: self.opacity_label.setText(f"{v}%")
        )

        # 鼠标穿透
        self.click_through_check = QCheckBox("开启鼠标穿透（横条不挡后方窗口点击）")
        self.click_through_check.setChecked(bool(self.cfg.get("click_through", False)))
        self.click_through_check.setStyleSheet("font-size: 14px;")
        layout.addWidget(self.click_through_check)

        # ---- 8.0：晚自习作业字幕 ----
        sep = QLabel("🌙 晚自习作业字幕")
        sep.setStyleSheet("font-size: 16px; font-weight: bold; padding-top: 6px;")
        layout.addWidget(sep)

        row4 = QHBoxLayout()
        row4.addWidget(QLabel("字幕字号："))
        self.homework_font_spin = QSpinBox()
        self.homework_font_spin.setRange(14, 72)
        self.homework_font_spin.setSingleStep(2)
        self.homework_font_spin.setSuffix(" pt")
        self.homework_font_spin.setValue(int(self.cfg.get("homework_font_size", 28)))
        self.homework_font_spin.setMinimumHeight(38)
        row4.addWidget(self.homework_font_spin)

        row4.addSpacing(18)
        row4.addWidget(QLabel("颜色："))
        self.homework_color_btn = QPushButton("")
        self.homework_color_btn.setFixedSize(58, 32)
        self.homework_color_btn.setToolTip("点击选择作业字幕颜色")
        self.homework_color_btn.clicked.connect(self._pick_homework_color)
        row4.addWidget(self.homework_color_btn)
        self.homework_color_value = QLabel(self._homework_color.upper())
        self.homework_color_value.setStyleSheet("font-size: 12px; color: #7F8C8D;")
        row4.addWidget(self.homework_color_value)
        row4.addStretch()
        layout.addLayout(row4)
        self._update_homework_color_btn()

        row5 = QHBoxLayout()
        row5.addWidget(QLabel("滚动速度："))
        self.homework_speed_slider = QSlider(Qt.Horizontal)
        self.homework_speed_slider.setRange(0, 200)
        self.homework_speed_slider.setValue(int(self.cfg.get("homework_scroll_speed", 70)))
        self.homework_speed_slider.setMinimumHeight(36)
        row5.addWidget(self.homework_speed_slider, stretch=1)
        self.homework_speed_label = QLabel(f"{self.homework_speed_slider.value()} 像素/秒")
        self.homework_speed_label.setFixedWidth(100)
        row5.addWidget(self.homework_speed_label)
        layout.addLayout(row5)
        self.homework_speed_slider.valueChanged.connect(
            lambda v: self.homework_speed_label.setText("不滚动" if v == 0 else f"{v} 像素/秒")
        )

        self.auto_evening_check = QCheckBox("晚自习时段自动切换成横版主窗口")
        self.auto_evening_check.setChecked(bool(self.cfg.get("auto_evening_switch", True)))
        self.auto_evening_check.setStyleSheet("font-size: 14px;")
        layout.addWidget(self.auto_evening_check)

        legend = QLabel(
            "💡 晚自习横条的排版是「左时间 / 中作业 / 右设置」；\n"
            "　 作业没登记时中间会提示“点这里配置”，点一下就能填。"
        )
        legend.setWordWrap(True)
        legend.setStyleSheet("font-size: 12px; color: #7F8C8D; padding-top: 8px;")
        layout.addWidget(legend)

        layout.addStretch()
        btns = QHBoxLayout()
        btns.addStretch()
        cancel = QPushButton("取消")
        cancel.setObjectName("cancel")
        cancel.clicked.connect(self.reject)
        save = QPushButton("保存并重启")
        save.clicked.connect(self._save)
        btns.addWidget(cancel)
        btns.addWidget(save)
        layout.addLayout(btns)

    def _update_homework_color_btn(self):
        """把颜色按钮画成当前选中的颜色。"""
        try:
            color = self._homework_color or "#FFFFFF"
            self.homework_color_btn.setStyleSheet(
                f"QPushButton{{background:{color};border:1px solid #BCC3CD;border-radius:5px;}}"
                f"QPushButton:hover{{border:2px solid #4A90D9;}}"
            )
            if hasattr(self, "homework_color_value"):
                self.homework_color_value.setText(color.upper())
        except Exception as e:
            logger.debug(f"更新颜色按钮失败：{e}")

    def _pick_homework_color(self):
        color = QColorDialog.getColor(
            QColor(self._homework_color or "#FFFFFF"), self, "选择作业字幕颜色"
        )
        if color.isValid():
            self._homework_color = color.name()
            self._update_homework_color_btn()

    def _apply_live(self):
        """把字号/速度/自动切换立刻应用到当前横条窗口（不用重启）。"""
        try:
            app = QApplication.instance()
            window = getattr(app, "_main_window", None) if app else None
            if window is not None and hasattr(window, "apply_homework_display"):
                window.apply_homework_display()
        except Exception as e:
            logger.warning(f"立即应用横条设置失败：{e}")

    def _save(self):
        try:
            ConfigManager().set_topbar_config(
                height_percent=float(self.height_spin.value()),
                scale=float(self.scale_spin.value()),
                opacity=float(self.opacity_slider.value()) / 100.0,
                click_through=bool(self.click_through_check.isChecked()),
                homework_font_size=int(self.homework_font_spin.value()),
                homework_scroll_speed=int(self.homework_speed_slider.value()),
                homework_text_color=str(self._homework_color or "#FFFFFF"),
                auto_evening_switch=bool(self.auto_evening_check.isChecked()),
            )
            self._apply_live()
            if QMessageBox.question(
                self, "保存成功",
                "设置已保存，作业字幕已立即生效。\n\n"
                "横条高度/缩放/透明度需要重启程序才生效，现在重启吗？",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
            ) == QMessageBox.Yes:
                from hardware.system_utils import restart_application
                restart_application()
            else:
                self.accept()
        except Exception as e:
            logger.error(f"保存横版设置失败: {e}", exc_info=True)
            QMessageBox.warning(self, "保存失败", f"保存失败：{e}")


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