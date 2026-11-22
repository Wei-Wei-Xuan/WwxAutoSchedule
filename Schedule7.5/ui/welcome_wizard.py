"""
ui/welcome_wizard.py - 新用户欢迎向导（7步）
修复：多进程方式打开课表编辑器，彻底解决卡顿
增加日志记录
"""
import os
import sys
import json
import time
import shutil
import multiprocessing
from datetime import datetime

from PyQt5.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QWidget, QStackedWidget, QLineEdit, QCheckBox, QFileDialog,
    QMessageBox, QApplication, QDesktopWidget, QScrollArea, QGroupBox,
    QComboBox
)
from PyQt5.QtCore import Qt, QTimer, pyqtSignal
from PyQt5.QtGui import QFont, QIcon, QPixmap

from ui.base_window import BaseWindow
from ui.schedule_creator import ScheduleCreatorWindow
from core.config_manager import ConfigManager
from utils.file_utils import get_resource_path, get_data_path, safe_read_json, safe_write_json
from hardware.system_utils import get_current_wallpaper_path, set_wallpaper
from utils.logger import get_logger

logger = get_logger(__name__)


def run_creator_in_process(is_used=False):
    """
    在独立进程中运行课表编辑器（由 multiprocessing 调用）
    """
    if sys.platform == "win32":
        multiprocessing.freeze_support()

    from PyQt5.QtWidgets import QApplication
    from PyQt5.QtCore import Qt

    app = QApplication(sys.argv)
    win = ScheduleCreatorWindow(is_used=is_used, parent=None, modal=False)
    win.setWindowFlags(Qt.Window | Qt.FramelessWindowHint)
    win.show()
    sys.exit(app.exec_())


class WelcomeWizard(QDialog, BaseWindow):
    """新用户欢迎向导"""

    wizard_finished = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.logger = logger
        self.config_mgr = ConfigManager()
        self.current_index = 0
        self.creator_process = None
        self.setWindowTitle("欢迎使用 Wwx 自动课表")
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Dialog)
        self.setFixedSize(800, 600)
        self.setStyleSheet("""
            QDialog {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
                                            stop:0 #0f0c29, stop:0.5 #302b63, stop:1 #24243e);
                border-radius: 10px;
            }
            QLabel { color: #e0e0e0; }
            QPushButton {
                background-color: #4a90d9;
                color: white;
                border: none;
                border-radius: 6px;
                padding: 10px 25px;
                font-size: 14px;
                font-weight: bold;
            }
            QPushButton:hover { background-color: #357abd; }
            QPushButton:disabled { background-color: #555; color: #888; }
            QLineEdit {
                background-color: #1a1a2e;
                color: white;
                border: 1px solid #4a90d9;
                border-radius: 4px;
                padding: 8px 12px;
                font-size: 16px;
            }
            QComboBox {
                background-color: #1a1a2e;
                color: white;
                border: 1px solid #4a90d9;
                border-radius: 4px;
                padding: 4px 8px;
                font-size: 14px;
                min-height: 30px;
            }
            QGroupBox {
                color: #e0e0e0;
                border: 1px solid #4a90d9;
                border-radius: 6px;
                margin-top: 10px;
            }
            QGroupBox::title {
                subcontrol-origin: margin;
                left: 10px;
                padding: 0 5px 0 5px;
                color: #4a90d9;
            }
            QScrollArea { border: none; background: transparent; }
            QPushButton#upload_btn {
                background-color: #e67e22;
                font-size: 13px;
                padding: 6px 15px;
            }
            QPushButton#upload_btn:hover { background-color: #d35400; }
        """)

        self._init_ui()
        self.init_window_drag(self.title_bar)
        self.show_page(0)
        logger.info("欢迎向导已启动")

    def _init_ui(self):
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        self.title_bar = QWidget()
        self.title_bar.setFixedHeight(40)
        self.title_bar.setStyleSheet("background: rgba(0,0,0,0.3);")
        title_layout = QHBoxLayout(self.title_bar)
        title_layout.setContentsMargins(15, 0, 15, 0)
        title_label = QLabel("✨ Wwx 自动课表 · 配置向导")
        title_label.setFont(QFont("Microsoft YaHei", 12, QFont.Bold))
        title_label.setStyleSheet("color: white;")
        title_layout.addWidget(title_label)
        title_layout.addStretch()

        self.min_btn = QPushButton("—")
        self.min_btn.setFixedSize(25, 25)
        self.min_btn.setStyleSheet("""
            QPushButton {
                background-color: rgba(255,255,255,0.2);
                color: white;
                border: none;
                border-radius: 3px;
                font-size: 16px;
                font-weight: bold;
            }
            QPushButton:hover { background-color: rgba(255,255,255,0.4); }
        """)
        self.min_btn.clicked.connect(self.showMinimized)
        title_layout.addWidget(self.min_btn)

        main_layout.addWidget(self.title_bar)

        self.stack = QStackedWidget()
        self.stack.setContentsMargins(20, 20, 20, 20)
        self.stack.setStyleSheet("background: transparent;")

        self.page_welcome = self._create_page_welcome()
        self.page_class = self._create_page_class()
        self.page_security = self._create_page_security()
        self.page_schedule = self._create_page_schedule()
        self.page_wallpaper = self._create_page_wallpaper()
        self.page_tips = self._create_page_tips()
        self.page_finish = self._create_page_finish()

        self.stack.addWidget(self.page_welcome)
        self.stack.addWidget(self.page_class)
        self.stack.addWidget(self.page_security)
        self.stack.addWidget(self.page_schedule)
        self.stack.addWidget(self.page_wallpaper)
        self.stack.addWidget(self.page_tips)
        self.stack.addWidget(self.page_finish)

        main_layout.addWidget(self.stack, stretch=1)

        bottom_bar = QWidget()
        bottom_bar.setFixedHeight(60)
        bottom_bar.setStyleSheet("background: rgba(0,0,0,0.2);")
        bottom_layout = QHBoxLayout(bottom_bar)
        bottom_layout.setContentsMargins(20, 0, 20, 0)

        self.page_indicator = QLabel("1 / 7")
        self.page_indicator.setStyleSheet("color: #aaa; font-size: 13px;")
        bottom_layout.addWidget(self.page_indicator)

        bottom_layout.addStretch()

        self.btn_prev = QPushButton("上一步")
        self.btn_prev.clicked.connect(self.prev_page)
        self.btn_prev.setEnabled(False)
        bottom_layout.addWidget(self.btn_prev)

        self.btn_next = QPushButton("下一步")
        self.btn_next.clicked.connect(self.next_page)
        bottom_layout.addWidget(self.btn_next)

        main_layout.addWidget(bottom_bar)

        self._update_buttons()

    # ---------- 创建各页面 ----------
    def _create_page_welcome(self):
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setAlignment(Qt.AlignCenter)
        layout.setSpacing(20)

        icon_label = QLabel("📚")
        icon_label.setFont(QFont("Segoe UI Emoji", 48))
        icon_label.setAlignment(Qt.AlignCenter)
        layout.addWidget(icon_label)

        title = QLabel("欢迎使用 Wwx 自动课表！")
        title.setFont(QFont("Microsoft YaHei", 24, QFont.Bold))
        title.setStyleSheet("color: #4a90d9;")
        title.setAlignment(Qt.AlignCenter)
        layout.addWidget(title)

        desc = QLabel(
            "检测到您是第一次使用本程序，我们将引导您完成初始配置。\n"
            "整个配置过程大约需要 3-5 分钟，共 7 个步骤。\n\n"
            "📌 配置流程概览：\n"
            "  1️⃣ 输入班级信息\n"
            "  2️⃣ 安全软件白名单设置\n"
            "  3️⃣ 创建或导入课表\n"
            "  4️⃣ 壁纸风格偏好设置\n"
            "  5️⃣ 了解更多实用小技巧\n"
            "  6️⃣ 完成配置，开始使用！"
        )
        desc.setFont(QFont("Microsoft YaHei", 12))
        desc.setAlignment(Qt.AlignCenter)
        desc.setWordWrap(True)
        layout.addWidget(desc)

        layout.addStretch()
        return widget

    def _create_page_class(self):
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setSpacing(20)

        title = QLabel("📋 请选择您的班级")
        title.setFont(QFont("Microsoft YaHei", 20, QFont.Bold))
        title.setStyleSheet("color: #4a90d9;")
        layout.addWidget(title)

        desc = QLabel(
            "班级名称将用于：\n"
            "• 局域网通信时识别您的身份\n"
            "• 放学时段在壁纸上显示班级信息\n"
            "• 课表数据的标识"
        )
        desc.setFont(QFont("Microsoft YaHei", 12))
        desc.setWordWrap(True)
        layout.addWidget(desc)

        input_layout = QHBoxLayout()
        input_layout.addStretch()

        self.grade_combo = QComboBox()
        self.grade_combo.addItems(["高一", "高二", "高三", "初一", "初二", "初三"])
        self.grade_combo.setFixedWidth(80)
        input_layout.addWidget(self.grade_combo)

        self.class_number_combo = QComboBox()
        self.class_number_combo.addItems([f"{i}" for i in range(1, 31)])
        self.class_number_combo.setFixedWidth(60)
        input_layout.addWidget(self.class_number_combo)

        label = QLabel("班")
        label.setStyleSheet("color: #ddd; font-size: 16px;")
        input_layout.addWidget(label)

        self.class_preview = QLabel("高一1班")
        self.class_preview.setStyleSheet("color: #4a90d9; font-size: 18px; font-weight: bold;")
        input_layout.addWidget(self.class_preview)

        input_layout.addStretch()
        layout.addLayout(input_layout)

        self.grade_combo.currentIndexChanged.connect(self._update_class_preview)
        self.class_number_combo.currentIndexChanged.connect(self._update_class_preview)

        example_label = QLabel("💡 选择年级和班级编号，程序将自动组合成完整班级名")
        example_label.setStyleSheet("color: #888; font-size: 12px;")
        example_label.setAlignment(Qt.AlignCenter)
        layout.addWidget(example_label)

        layout.addStretch()
        return widget

    def _update_class_preview(self):
        grade = self.grade_combo.currentText()
        num = self.class_number_combo.currentText()
        self.class_preview.setText(f"{grade}{num}班")

    def _create_page_security(self):
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setSpacing(15)

        title = QLabel("🛡️ 安全软件白名单设置")
        title.setFont(QFont("Microsoft YaHei", 20, QFont.Bold))
        title.setStyleSheet("color: #f39c12;")
        layout.addWidget(title)

        desc = QLabel(
            "为了确保本程序在未来能够正常运行（尤其是升级推送和局域网通信功能），\n"
            "我们需要将本程序添加到安全软件（如 360、腾讯电脑管家、Windows Defender）的白名单中。\n\n"
            "⚠️ 注意：本程序绝对不含任何病毒或恶意代码，请放心添加！\n\n"
            "👉 接下来的操作中，程序会执行以下操作以触发安全软件的提示：\n"
            "   1. 模拟鼠标移动 0.5 秒\n"
            "   2. 启动计算器程序\n"
            "   3. 读取一次注册表信息\n\n"
            "   请在安全软件弹窗出现后，点击「允许本次操作」或「添加白名单」。"
        )
        desc.setFont(QFont("Microsoft YaHei", 11))
        desc.setWordWrap(True)
        layout.addWidget(desc)

        btn_layout = QHBoxLayout()
        btn_layout.addStretch()
        self.btn_security_demo = QPushButton("🎯 点击此处触发白名单引导")
        self.btn_security_demo.clicked.connect(self._trigger_security_demo)
        self.btn_security_demo.setStyleSheet("background-color: #e67e22; font-size: 15px; padding: 12px 30px;")
        btn_layout.addWidget(self.btn_security_demo)
        btn_layout.addStretch()
        layout.addLayout(btn_layout)

        self.security_status = QLabel("状态：等待操作...")
        self.security_status.setStyleSheet("color: #aaa; font-size: 12px;")
        self.security_status.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.security_status)

        manual_label = QLabel(
            "💡 如果没有触发弹窗，您可以手动将本程序文件夹添加到安全软件白名单中。\n"
            "程序安装路径：" + os.path.dirname(sys.executable) if getattr(sys, 'frozen', False) else os.getcwd()
        )
        manual_label.setStyleSheet("color: #666; font-size: 11px;")
        manual_label.setWordWrap(True)
        manual_label.setAlignment(Qt.AlignCenter)
        layout.addWidget(manual_label)

        layout.addStretch()
        return widget

    def _create_page_schedule(self):
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setSpacing(20)

        title = QLabel("📝 创建或导入课表")
        title.setFont(QFont("Microsoft YaHei", 20, QFont.Bold))
        title.setStyleSheet("color: #4a90d9;")
        layout.addWidget(title)

        desc = QLabel(
            "现在我们需要设置您的课程表。\n"
            "点击下方按钮打开课表编辑器，您可以：\n"
            "  • 从零开始创建新课表\n"
            "  • 导入已有的课表文件进行微调\n\n"
            "完成编辑后，请点击「生成 JSON 文件」保存。\n"
            "💡 课表编辑器在独立窗口中运行，不会影响本向导。"
        )
        desc.setFont(QFont("Microsoft YaHei", 12))
        desc.setWordWrap(True)
        layout.addWidget(desc)

        btn_layout = QHBoxLayout()
        btn_layout.addStretch()

        self.btn_open_creator = QPushButton("📂 打开课表编辑器")
        self.btn_open_creator.clicked.connect(self._open_schedule_creator_process)
        self.btn_open_creator.setStyleSheet("background-color: #27ae60; font-size: 15px; padding: 12px 30px;")
        btn_layout.addWidget(self.btn_open_creator)

        self.btn_import_schedule = QPushButton("📂 导入课表文件")
        self.btn_import_schedule.clicked.connect(self._import_schedule_file)
        self.btn_import_schedule.setStyleSheet("background-color: #e67e22; font-size: 15px; padding: 12px 30px;")
        btn_layout.addWidget(self.btn_import_schedule)

        btn_layout.addStretch()
        layout.addLayout(btn_layout)

        self.schedule_status = QLabel("状态：未创建课表")
        self.schedule_status.setStyleSheet("color: #e74c3c; font-size: 14px;")
        self.schedule_status.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.schedule_status)

        layout.addStretch()
        return widget

    def _create_page_wallpaper(self):
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setSpacing(15)

        title = QLabel("🖼️ 壁纸风格设置")
        title.setFont(QFont("Microsoft YaHei", 20, QFont.Bold))
        title.setStyleSheet("color: #4a90d9;")
        layout.addWidget(title)

        desc = QLabel(
            "程序会在每节课自动切换桌面壁纸，您可以从以下四种模式中选择。"
        )
        desc.setFont(QFont("Microsoft YaHei", 11))
        desc.setWordWrap(True)
        layout.addWidget(desc)

        style_group = QGroupBox("选择壁纸模式")
        style_group.setFont(QFont("Microsoft YaHei", 11))
        style_layout = QVBoxLayout(style_group)

        self.wp_keep = QCheckBox("① 保持原有壁纸（完全关闭课表自动切换）")
        self.wp_keep.setStyleSheet("color: #ddd;")
        style_layout.addWidget(self.wp_keep)

        self.wp_text = QCheckBox("② 保持原有壁纸，但允许文字渲染")
        self.wp_text.setStyleSheet("color: #ddd;")
        style_layout.addWidget(self.wp_text)

        self.wp_random = QCheckBox("③ 随机（每天自动切换一种风格）")
        self.wp_random.setChecked(True)
        self.wp_random.setStyleSheet("color: #ddd;")
        style_layout.addWidget(self.wp_random)

        self.wp_custom = QCheckBox("④ 自定义壁纸（上传自己的图片）")
        self.wp_custom.setStyleSheet("color: #ddd;")
        style_layout.addWidget(self.wp_custom)

        upload_row = QHBoxLayout()
        upload_row.addSpacing(30)
        self.upload_btn = QPushButton("📤 选择自定义图片")
        self.upload_btn.setObjectName("upload_btn")
        self.upload_btn.setEnabled(False)
        self.upload_btn.clicked.connect(self._upload_custom_image)
        upload_row.addWidget(self.upload_btn)
        upload_row.addStretch()
        style_layout.addLayout(upload_row)

        self.custom_status = QLabel("未上传")
        self.custom_status.setStyleSheet("color: #888; font-size: 11px; padding-left: 30px;")
        style_layout.addWidget(self.custom_status)

        style_layout.addWidget(QLabel("（选择后点击「下一步」即可应用）"))

        self.wp_keep.toggled.connect(lambda: self._exclusive_wallpaper("keep"))
        self.wp_text.toggled.connect(lambda: self._exclusive_wallpaper("text"))
        self.wp_random.toggled.connect(lambda: self._exclusive_wallpaper("random"))
        self.wp_custom.toggled.connect(lambda: self._exclusive_wallpaper("custom"))

        layout.addWidget(style_group)
        layout.addStretch()
        return widget

    def _create_page_tips(self):
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setSpacing(15)

        title = QLabel("💡 实用小技巧")
        title.setFont(QFont("Microsoft YaHei", 20, QFont.Bold))
        title.setStyleSheet("color: #4a90d9;")
        layout.addWidget(title)

        tips = [
            "🔄 切换窗口模式：设置 → 切换窗口模式，可在竖版和横条之间切换",
            "🎨 随机换色：点击「下午」按钮，可随机更换课表主题配色",
            "📅 查看/切换星期：点击「上午」按钮，可查看明日课表或切换显示星期",
            "✏️ 换课：点击任意课程按钮，可从下拉框中选择替换为其他课程",
            "⏰ 课前提醒：上课前 60 秒开始闪烁并最小化，下课后自动恢复",
            "🖥️ 放学壁纸：放学后桌面会显示班级信息及倒计时"
        ]

        tip_scroll = QScrollArea()
        tip_scroll.setWidgetResizable(True)
        tip_widget = QWidget()
        tip_layout = QVBoxLayout(tip_widget)
        tip_layout.setSpacing(12)

        for tip in tips:
            label = QLabel(tip)
            label.setFont(QFont("Microsoft YaHei", 12))
            label.setWordWrap(True)
            label.setStyleSheet("padding: 8px 12px; background: rgba(255,255,255,0.05); border-radius: 4px;")
            tip_layout.addWidget(label)

        tip_layout.addStretch()
        tip_scroll.setWidget(tip_widget)
        layout.addWidget(tip_scroll)

        return widget

    def _create_page_finish(self):
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setAlignment(Qt.AlignCenter)
        layout.setSpacing(25)

        icon_label = QLabel("🎉")
        icon_label.setFont(QFont("Segoe UI Emoji", 64))
        icon_label.setAlignment(Qt.AlignCenter)
        layout.addWidget(icon_label)

        title = QLabel("配置完成！")
        title.setFont(QFont("Microsoft YaHei", 28, QFont.Bold))
        title.setStyleSheet("color: #27ae60;")
        title.setAlignment(Qt.AlignCenter)
        layout.addWidget(title)

        desc = QLabel(
            "您已成功完成所有配置，现在可以开始使用 Wwx 自动课表了！\n\n"
            "点击下方「开始使用」按钮，程序将正式启动。\n"
            "后续您可以在「设置」中随时调整各项配置。"
        )
        desc.setFont(QFont("Microsoft YaHei", 13))
        desc.setAlignment(Qt.AlignCenter)
        desc.setWordWrap(True)
        layout.addWidget(desc)

        btn_layout = QHBoxLayout()
        btn_layout.addStretch()
        self.btn_finish = QPushButton("🚀 开始使用")
        self.btn_finish.clicked.connect(self._on_finish)
        self.btn_finish.setStyleSheet("background-color: #27ae60; font-size: 18px; padding: 15px 50px;")
        btn_layout.addWidget(self.btn_finish)
        btn_layout.addStretch()
        layout.addLayout(btn_layout)

        return widget

    # ---------- 页面切换 ----------
    def show_page(self, index):
        self.stack.setCurrentIndex(index)
        self.current_index = index
        self.page_indicator.setText(f"{index + 1} / 7")
        self._update_buttons()
        if index == 3:
            self._check_schedule_status()
        if index == 4:
            self._update_upload_btn_state()

    def next_page(self):
        if self.current_index == 1:
            grade = self.grade_combo.currentText()
            num = self.class_number_combo.currentText()
            class_name = f"{grade}{num}班"
            self.config_mgr.set_class_name(class_name)
            logger.info(f"设置班级名称：{class_name}")
        elif self.current_index == 4:
            self._apply_wallpaper_choice()

        if self.current_index < 6:
            self.show_page(self.current_index + 1)

    def prev_page(self):
        if self.current_index > 0:
            self.show_page(self.current_index - 1)

    def _update_buttons(self):
        self.btn_prev.setEnabled(self.current_index > 0)
        self.btn_next.setEnabled(self.current_index < 6)
        if self.current_index == 6:
            self.btn_next.hide()
        else:
            self.btn_next.show()

    # ---------- 功能方法 ----------
    def _trigger_security_demo(self):
        try:
            QMessageBox.information(
                self,
                "操作说明",
                "程序将执行以下操作以触发安全软件的弹窗：\n\n"
                "1. 模拟鼠标移动 0.5 秒\n"
                "2. 启动计算器程序\n"
                "3. 读取一次注册表信息\n\n"
                "请留意屏幕右下角或中央的安全软件提示窗口，\n"
                "点击「允许本次操作」或「添加白名单」。\n\n"
                "本程序绝对安全，请放心操作！"
            )

            self.security_status.setText("状态：正在执行引导操作...")
            self.security_status.setStyleSheet("color: #f39c12; font-size: 12px;")
            QApplication.processEvents()

            import ctypes
            import winreg
            import subprocess

            class POINT(ctypes.Structure):
                _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]
            pt = POINT()
            ctypes.windll.user32.GetCursorPos(ctypes.byref(pt))
            for _ in range(5):
                ctypes.windll.user32.SetCursorPos(pt.x + 20, pt.y)
                time.sleep(0.05)
                ctypes.windll.user32.SetCursorPos(pt.x - 20, pt.y)
                time.sleep(0.05)
            ctypes.windll.user32.SetCursorPos(pt.x, pt.y)

            subprocess.Popen("calc.exe", shell=True)
            time.sleep(0.3)

            try:
                key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run", 0, winreg.KEY_READ)
                winreg.CloseKey(key)
            except Exception:
                pass

            os.system("taskkill /f /im calc.exe 2>nul")

            self.security_status.setText("✅ 引导操作已完成！请检查安全软件弹窗。")
            self.security_status.setStyleSheet("color: #27ae60; font-size: 12px;")
            logger.info("安全白名单引导操作已完成")

            QMessageBox.information(
                self,
                "已完成",
                "✅ 所有引导操作已完成！\n\n"
                "如果看到了安全软件提示，请点击「允许」或「添加白名单」。\n"
                "如果没有看到，说明您的安全软件较为宽松，无需担心。\n\n"
                "您也可以手动将本程序目录添加到白名单中。"
            )

        except Exception as e:
            logger.error(f"安全白名单引导失败: {e}", exc_info=True)
            self.security_status.setText(f"⚠️ 操作执行失败: {str(e)[:50]}")
            self.security_status.setStyleSheet("color: #e74c3c; font-size: 12px;")
            QMessageBox.warning(self, "提示", f"引导操作执行失败: {e}\n您也可以手动将本程序目录添加到白名单中。")

    # ================= 核心修改：多进程打开课表编辑器 =================
    def _open_schedule_creator_process(self):
        if self.creator_process and self.creator_process.is_alive():
            QMessageBox.information(
                self,
                "提示",
                "课表编辑器已在运行中，请勿重复打开。\n"
                "如果编辑器没有响应，请关闭后重试。"
            )
            return

        self.schedule_status.setText("状态：正在打开课表编辑器...")
        self.schedule_status.setStyleSheet("color: #f39c12; font-size: 14px;")
        QApplication.processEvents()

        try:
            self.creator_process = multiprocessing.Process(
                target=run_creator_in_process,
                args=(False,),
                name="ScheduleCreatorProcess"
            )
            self.creator_process.start()

            self.schedule_status.setText("状态：课表编辑器已打开（独立进程）")
            self.schedule_status.setStyleSheet("color: #27ae60; font-size: 14px;")
            logger.info("课表编辑器进程已启动")

            self._process_check_timer = QTimer(self)
            self._process_check_timer.timeout.connect(self._check_creator_process)
            self._process_check_timer.start(1000)

        except Exception as e:
            logger.error(f"启动课表编辑器失败: {e}", exc_info=True)
            self.schedule_status.setText(f"⚠️ 启动失败: {str(e)[:30]}")
            self.schedule_status.setStyleSheet("color: #e74c3c; font-size: 14px;")
            QMessageBox.critical(self, "错误", f"无法启动课表编辑器：\n{str(e)}\n\n请尝试手动打开。")

    def _check_creator_process(self):
        if self.creator_process:
            if not self.creator_process.is_alive():
                self._process_check_timer.stop()
                self._check_schedule_status()
                data_dir = get_data_path()
                files = [f for f in os.listdir(data_dir) if f.endswith('_schedule.json')]
                if files:
                    self.schedule_status.setText("✅ 课表已创建！")
                    self.schedule_status.setStyleSheet("color: #27ae60; font-size: 14px;")
                    logger.info("课表已创建")
                else:
                    self.schedule_status.setText("⚠️ 课表编辑器已关闭，但未检测到课表")
                    self.schedule_status.setStyleSheet("color: #e67e22; font-size: 14px;")
                self.creator_process = None

    def _import_schedule_file(self):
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

            with open(file_path, 'r', encoding='utf-8') as f:
                data = json.load(f)
            required_keys = ["course_time_configs", "class_dir", "class_timeTable", "all_class_name_list"]
            if not all(k in data for k in required_keys):
                QMessageBox.warning(self, "错误", "选择的文件不是有效的课表文件")
                return

            data_dir = get_data_path()
            filename = os.path.basename(file_path)
            dest_path = os.path.join(data_dir, filename)
            shutil.copy2(file_path, dest_path)

            last_schedule_path = os.path.join(data_dir, "last_schedule_path.json")
            with open(last_schedule_path, 'w', encoding='utf-8') as f:
                json.dump({"last_schedule_path": dest_path}, f, ensure_ascii=False, indent=4)

            self.schedule_status.setText("✅ 课表导入成功！")
            self.schedule_status.setStyleSheet("color: #27ae60; font-size: 14px;")
            logger.info(f"导入课表文件成功：{filename}")
            QMessageBox.information(self, "成功", f"课表已导入：\n{filename}")

        except json.JSONDecodeError as e:
            logger.error(f"导入课表JSON格式错误: {e}", exc_info=True)
            QMessageBox.critical(self, "错误", "文件格式错误，请选择有效的 JSON 文件")
        except Exception as e:
            logger.error(f"导入课表失败: {e}", exc_info=True)
            QMessageBox.critical(self, "错误", f"导入失败：{e}")

    def _check_schedule_status(self):
        data_dir = get_data_path()
        files = [f for f in os.listdir(data_dir) if f.endswith('_schedule.json')]
        if files:
            self.schedule_status.setText("✅ 课表已存在！")
            self.schedule_status.setStyleSheet("color: #27ae60; font-size: 14px;")
            return True
        else:
            self.schedule_status.setText("⚠️ 未检测到课表，请创建或导入课表")
            self.schedule_status.setStyleSheet("color: #e74c3c; font-size: 14px;")
            return False

    def _exclusive_wallpaper(self, selected):
        if selected == "keep":
            if self.wp_keep.isChecked():
                self.wp_text.setChecked(False)
                self.wp_random.setChecked(False)
                self.wp_custom.setChecked(False)
                self.upload_btn.setEnabled(False)
        elif selected == "text":
            if self.wp_text.isChecked():
                self.wp_keep.setChecked(False)
                self.wp_random.setChecked(False)
                self.wp_custom.setChecked(False)
                self.upload_btn.setEnabled(False)
        elif selected == "random":
            if self.wp_random.isChecked():
                self.wp_keep.setChecked(False)
                self.wp_text.setChecked(False)
                self.wp_custom.setChecked(False)
                self.upload_btn.setEnabled(False)
        elif selected == "custom":
            if self.wp_custom.isChecked():
                self.wp_keep.setChecked(False)
                self.wp_text.setChecked(False)
                self.wp_random.setChecked(False)
                self.upload_btn.setEnabled(True)
                styles_dir = get_resource_path("Resource/wallpaper_styles")
                custom_dir = os.path.join(styles_dir, "custom")
                if os.path.exists(custom_dir) and os.listdir(custom_dir):
                    self.custom_status.setText("✅ 已上传自定义图片")
                    self.custom_status.setStyleSheet("color: #27ae60; font-size: 11px;")
                else:
                    self.custom_status.setText("⚠️ 请点击「选择自定义图片」上传")
                    self.custom_status.setStyleSheet("color: #e74c3c; font-size: 11px;")

        self._update_upload_btn_state()

    def _update_upload_btn_state(self):
        self.upload_btn.setEnabled(self.wp_custom.isChecked())

    def _upload_custom_image(self):
        try:
            desktop_path = os.path.expanduser("~/Desktop")
            file_path, _ = QFileDialog.getOpenFileName(
                self,
                "选择壁纸图片",
                desktop_path,
                "图片文件 (*.jpg *.png *.jpeg *.bmp)"
            )
            if not file_path:
                return

            styles_dir = get_resource_path("Resource/wallpaper_styles")
            custom_dir = os.path.join(styles_dir, "custom")
            os.makedirs(custom_dir, exist_ok=True)

            ext = os.path.splitext(file_path)[1]
            dest_path = os.path.join(custom_dir, f"bg_01{ext}")
            shutil.copy2(file_path, dest_path)

            style_config = {
                "text_color": "#FFFFFF",
                "glow_color": "#00F5FF",
                "glow_width": 20,
                "border_color": "#FFFFFF",
                "border_width": 2,
                "size": 220,
                "weight": "bold"
            }
            json_path = os.path.join(custom_dir, "style.json")
            with open(json_path, 'w', encoding='utf-8') as f:
                json.dump(style_config, f, ensure_ascii=False, indent=4)

            self.custom_status.setText("✅ 自定义图片已上传！")
            self.custom_status.setStyleSheet("color: #27ae60; font-size: 11px;")
            logger.info(f"自定义壁纸已上传：{file_path}")
            QMessageBox.information(self, "成功", "自定义壁纸已上传！点击「下一步」完成配置。")
        except Exception as e:
            logger.error(f"上传自定义壁纸失败: {e}", exc_info=True)
            QMessageBox.warning(self, "错误", f"上传失败：{e}")

    def _apply_wallpaper_choice(self):
        try:
            mode = "random"
            enabled = True

            if self.wp_keep.isChecked():
                enabled = False
                mode = "random"
            elif self.wp_text.isChecked():
                enabled = True
                mode = "random"
                self.config_mgr.set_wallpaper_text_only(True)
            elif self.wp_custom.isChecked():
                mode = "custom"
            else:
                mode = "random"

            self.config_mgr.set_wallpaper_mode(mode)
            self.config_mgr.set_wallpaper_enabled(enabled)
            if not self.wp_text.isChecked():
                self.config_mgr.set_wallpaper_text_only(False)
            logger.info(f"壁纸配置已应用：mode={mode}, enabled={enabled}")
        except Exception as e:
            logger.error(f"应用壁纸配置失败: {e}", exc_info=True)

    def _on_finish(self):
        try:
            if not self.config_mgr.get_original_wallpaper():
                orig = get_current_wallpaper_path()
                if orig:
                    self.config_mgr.set_original_wallpaper(orig)
                    logger.info(f"保存原始壁纸：{orig}")

            grade = self.grade_combo.currentText()
            if grade.startswith("高一") or grade.startswith("高二") or grade.startswith("高三"):
                now = datetime.now()
                year = now.year
                if grade.startswith("高三"):
                    gaokao_date = datetime(year, 6, 7).date()
                    if now.date() > gaokao_date:
                        gaokao_date = datetime(year+1, 6, 7).date()
                elif grade.startswith("高二"):
                    gaokao_date = datetime(year+1, 6, 7).date()
                else:
                    gaokao_date = datetime(year+2, 6, 7).date()
                date_str = gaokao_date.strftime("%Y-%m-%d")
                data_path = get_data_path("countdown_data.json")
                countdowns = safe_read_json(data_path, default=[])
                exists = any(item.get("name") == "高考" for item in countdowns)
                if not exists:
                    countdowns.append({"name": "高考", "date": date_str})
                    safe_write_json(data_path, countdowns)
                    logger.info(f"自动添加高考倒计时：{date_str}")

            data_dir = get_data_path()
            files = [f for f in os.listdir(data_dir) if f.endswith('_schedule.json')]
            if not files:
                QMessageBox.warning(
                    self,
                    "课表未创建",
                    "您还没有创建或导入课表！\n\n"
                    "请先点击「上一步」回到第4步创建或导入课表。"
                )
                self.show_page(3)
                return

            logger.info("欢迎向导完成，进入主程序")
            self.wizard_finished.emit()
            self.accept()
        except Exception as e:
            logger.error(f"完成向导失败: {e}", exc_info=True)
            QMessageBox.critical(self, "错误", f"完成配置失败：{e}")

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            reply = QMessageBox.question(
                self,
                "确认退出",
                "确定要退出配置向导吗？\n（您可以在下次启动时重新配置）",
                QMessageBox.Yes | QMessageBox.No
            )
            if reply == QMessageBox.Yes:
                logger.info("用户退出欢迎向导")
                self.reject()
        else:
            super().keyPressEvent(event)

    def closeEvent(self, event):
        if self.creator_process and self.creator_process.is_alive():
            logger.info("课表编辑器进程仍在运行，等待用户关闭...")
        event.accept()