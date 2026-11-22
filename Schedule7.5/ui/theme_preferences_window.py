"""
ui/theme_preferences_window.py
外观设置窗口 - 主题管理 + 壁纸设置（四种模式）
增加日志记录
"""
import re
import os
import json
import shutil
from datetime import datetime
from typing import Dict, List, Any

from PyQt5.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QListWidget, QListWidgetItem, QWidget, QComboBox, QSpinBox,
    QScrollArea, QGridLayout, QLineEdit, QMessageBox, QColorDialog,
    QFrame, QButtonGroup, QRadioButton, QGroupBox, QFormLayout, QFileDialog,
    QCheckBox
)
from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtGui import QColor, QPalette, QFont, QPixmap

from ui.base_window import BaseWindow
from ui.theme_manager import ThemeManager
from core.wallpaper_engine import WallpaperEngine
from core.schedule_manager import ScheduleManager
from utils.file_utils import get_resource_path, get_data_path
from utils.logger import get_logger

logger = get_logger(__name__)


class ThemePreferencesWindow(QDialog, BaseWindow):
    """外观设置窗口（主题管理 + 壁纸设置）"""

    def __init__(self, parent=None, main_window=None):
        super().__init__(parent)
        self.logger = logger
        self.theme_mgr = ThemeManager()
        self.all_themes = self.theme_mgr.get_all_themes()
        self.current_index = self.theme_mgr._current_index
        self.main_window = main_window

        self.wallpaper_engine = WallpaperEngine()

        self.setWindowTitle("外观设置")
        self.setModal(True)
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Dialog | Qt.WindowMinMaxButtonsHint)
        self.resize(1100, 850)

        self._init_ui()
        self._populate_list()
        self._select_current()
        self._update_wallpaper_preview()

        self.init_window_drag(self.title_bar)
        logger.info("外观设置窗口已打开")

    def _init_ui(self):
        self.title_bar = self.setup_custom_title_bar("🎨 外观设置", show_minimize=True)
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.addWidget(self.title_bar)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.NoFrame)
        content = QWidget()
        content_layout = QVBoxLayout(content)
        content_layout.setSpacing(20)
        content_layout.setContentsMargins(15, 15, 15, 15)

        # ---- 配色管理 ----
        theme_group = QGroupBox("配色方案管理")
        theme_group.setFont(QFont("Microsoft YaHei", 11))
        theme_layout = QHBoxLayout(theme_group)

        left_panel = QWidget()
        left_panel.setFixedWidth(350)
        left_vbox = QVBoxLayout(left_panel)
        left_vbox.setContentsMargins(0, 0, 0, 0)
        left_vbox.setSpacing(8)

        self.current_info_label = QLabel("当前配色：未选择")
        self.current_info_label.setFont(QFont("Microsoft YaHei", 12, QFont.Bold))
        self.current_info_label.setStyleSheet("color: #2E86C1; padding: 6px 0;")
        left_vbox.addWidget(self.current_info_label)

        list_label = QLabel("点击选中主题进行编辑")
        list_label.setFont(QFont("Microsoft YaHei", 10))
        left_vbox.addWidget(list_label)

        self.list_widget = QListWidget()
        self.list_widget.setSelectionMode(QListWidget.SingleSelection)
        self.list_widget.itemClicked.connect(self._on_item_selected)
        self.list_widget.setStyleSheet("""
            QListWidget {
                border: 1px solid #ccc;
                border-radius: 6px;
                background-color: #f8f9fa;
                outline: none;
            }
            QListWidget::item {
                padding: 0px;
                margin: 2px 2px;
                border: none;
                background: transparent;
            }
            QListWidget::item:selected {
                background: transparent;
                border: none;
            }
        """)
        left_vbox.addWidget(self.list_widget, stretch=1)

        btn_hbox = QHBoxLayout()
        btn_hbox.setSpacing(8)
        self.btn_apply = QPushButton("✅ 设为当前配色")
        self.btn_apply.clicked.connect(self._apply_current_theme)
        self.btn_enable = QPushButton("启用/禁用")
        self.btn_enable.clicked.connect(self._toggle_enable)
        self.btn_priority = QPushButton("⭐ 优先 (权重5)")
        self.btn_priority.clicked.connect(self._set_priority)
        btn_hbox.addWidget(self.btn_apply)
        btn_hbox.addWidget(self.btn_enable)
        btn_hbox.addWidget(self.btn_priority)
        left_vbox.addLayout(btn_hbox)

        weight_layout = QHBoxLayout()
        weight_layout.setSpacing(6)
        weight_layout.addWidget(QLabel("权重值:"))
        self.weight_spin = QSpinBox()
        self.weight_spin.setRange(1, 20)
        self.weight_spin.valueChanged.connect(self._on_weight_changed)
        weight_layout.addWidget(self.weight_spin)
        weight_layout.addWidget(QLabel("  (权重越高，随机到的概率越大)"))
        weight_layout.addStretch()
        left_vbox.addLayout(weight_layout)

        reset_btn = QPushButton("🔄 重置所有偏好 (所有主题启用，权重=1)")
        reset_btn.clicked.connect(self._reset_all_preferences)
        left_vbox.addWidget(reset_btn)

        right_panel = QWidget()
        right_vbox = QVBoxLayout(right_panel)
        right_vbox.setContentsMargins(10, 0, 0, 0)
        preview_group = QGroupBox("当前选中主题预览")
        preview_layout = QVBoxLayout(preview_group)
        self.preview_widget = QWidget()
        self.preview_widget.setMinimumHeight(200)
        self.preview_widget.setStyleSheet("background: #f0f0f0; border-radius: 6px;")
        preview_layout.addWidget(self.preview_widget)
        right_vbox.addWidget(preview_group, stretch=1)

        custom_group = QGroupBox("自定义主题")
        custom_layout = QVBoxLayout(custom_group)
        name_layout = QHBoxLayout()
        name_layout.addWidget(QLabel("名称:"))
        self.custom_name_edit = QLineEdit()
        self.custom_name_edit.setPlaceholderText("请输入自定义主题名称")
        name_layout.addWidget(self.custom_name_edit)
        custom_layout.addLayout(name_layout)

        color_grid = QGridLayout()
        color_grid.setVerticalSpacing(5)
        color_grid.setHorizontalSpacing(10)
        self.color_inputs = {}
        fields = [
            ("背景", "background"),
            ("主按钮起始", "normal_start"),
            ("主按钮结束", "normal_end"),
            ("激活1起始", "active1_start"),
            ("激活1结束", "active1_end"),
            ("激活2起始", "active2_start"),
            ("激活2结束", "active2_end"),
            ("辅助按钮", "secondary"),
            ("辅助悬停", "secondary_hover"),
            ("辅助按下", "secondary_pressed"),
            ("文字颜色", "text")
        ]
        for row, (label, key) in enumerate(fields):
            col = row % 2
            grid_row = row // 2
            color_grid.addWidget(QLabel(label), grid_row, col*3)
            edit = QLineEdit()
            edit.setPlaceholderText("#RRGGBB")
            edit.setFixedWidth(95)
            color_grid.addWidget(edit, grid_row, col*3+1)
            preview = QFrame()
            preview.setFixedSize(20, 20)
            preview.setStyleSheet("background: #ffffff; border: 1px solid #999; border-radius: 3px;")
            color_grid.addWidget(preview, grid_row, col*3+2)
            self.color_inputs[key] = (edit, preview)

        custom_layout.addLayout(color_grid)
        btn_add = QPushButton("➕ 添加自定义主题")
        btn_add.clicked.connect(self._add_custom_theme)
        custom_layout.addWidget(btn_add)
        right_vbox.addWidget(custom_group)

        theme_layout.addWidget(left_panel)
        theme_layout.addWidget(right_panel, stretch=1)
        content_layout.addWidget(theme_group)

        # ---- 字体设置 ----
        font_group = QGroupBox("字体设置")
        font_group.setFont(QFont("Microsoft YaHei", 11))
        font_layout = QVBoxLayout(font_group)
        font_info = QLabel("竖版课表使用瘦金体字体，可调节粗细")
        font_info.setStyleSheet("color: #555; font-size: 11px;")
        font_layout.addWidget(font_info)

        weight_row = QHBoxLayout()
        weight_row.addWidget(QLabel("瘦金体粗细："))
        self.font_weight_combo = QComboBox()
        self.font_weight_combo.addItem("细", "light")
        self.font_weight_combo.addItem("中", "medium")
        self.font_weight_combo.addItem("粗", "bold")
        current_weight = self.theme_mgr.get_font_weight()
        for i in range(self.font_weight_combo.count()):
            if self.font_weight_combo.itemData(i) == current_weight:
                self.font_weight_combo.setCurrentIndex(i)
                break
        self.font_weight_combo.currentIndexChanged.connect(self._on_font_weight_changed)
        weight_row.addWidget(self.font_weight_combo)
        weight_row.addStretch()
        font_layout.addLayout(weight_row)
        content_layout.addWidget(font_group)

        # ---- 壁纸设置（四种模式） ----
        wallpaper_group = QGroupBox("🖼️ 壁纸设置")
        wallpaper_group.setFont(QFont("Microsoft YaHei", 11))
        wallpaper_layout = QVBoxLayout(wallpaper_group)

        mode_group = QGroupBox("壁纸模式")
        mode_group.setFont(QFont("Microsoft YaHei", 10))
        mode_layout = QVBoxLayout(mode_group)

        self.mode_off = QRadioButton("① 保持原有壁纸（完全关闭课表自动切换）")
        self.mode_off.setStyleSheet("color: #ddd;")
        mode_layout.addWidget(self.mode_off)

        self.mode_text = QRadioButton("② 保持原有壁纸，但允许文字渲染")
        self.mode_text.setStyleSheet("color: #ddd;")
        mode_layout.addWidget(self.mode_text)

        self.mode_random = QRadioButton("③ 随机（每天自动切换一种风格）")
        self.mode_random.setStyleSheet("color: #ddd;")
        mode_layout.addWidget(self.mode_random)

        self.mode_custom = QRadioButton("④ 自定义壁纸（上传自己的图片）")
        self.mode_custom.setStyleSheet("color: #ddd;")
        mode_layout.addWidget(self.mode_custom)

        wallpaper_layout.addWidget(mode_group)

        upload_row = QHBoxLayout()
        self.upload_custom_btn = QPushButton("📤 选择自定义图片")
        self.upload_custom_btn.clicked.connect(self._upload_custom_wallpaper)
        upload_row.addWidget(self.upload_custom_btn)
        upload_row.addStretch()
        wallpaper_layout.addLayout(upload_row)

        apply_row = QHBoxLayout()
        self.apply_wallpaper_btn = QPushButton("✅ 立即应用")
        self.apply_wallpaper_btn.setStyleSheet("""
            QPushButton {
                background-color: #27ae60;
                color: white;
                border: none;
                border-radius: 4px;
                padding: 8px 20px;
                font-weight: bold;
            }
            QPushButton:hover {
                background-color: #1e8449;
            }
        """)
        self.apply_wallpaper_btn.clicked.connect(self._apply_wallpaper_changes)
        apply_row.addWidget(self.apply_wallpaper_btn)
        apply_row.addStretch()
        wallpaper_layout.addLayout(apply_row)

        preview_row = QHBoxLayout()
        self.wallpaper_preview_label = QLabel()
        self.wallpaper_preview_label.setFixedSize(240, 135)
        self.wallpaper_preview_label.setStyleSheet("border: 1px solid #aaa; background: #333;")
        self.wallpaper_preview_label.setAlignment(Qt.AlignCenter)
        preview_row.addWidget(self.wallpaper_preview_label)
        self.wallpaper_status_label = QLabel()
        self.wallpaper_status_label.setStyleSheet("color: #555; font-size: 12px;")
        preview_row.addWidget(self.wallpaper_status_label)
        preview_row.addStretch()
        wallpaper_layout.addLayout(preview_row)

        content_layout.addWidget(wallpaper_group)

        # ---- 底部 ----
        bottom_bar = QWidget()
        bottom_layout = QHBoxLayout(bottom_bar)
        bottom_layout.setContentsMargins(10, 8, 10, 8)
        btn_close = QPushButton("关闭")
        btn_close.clicked.connect(self.accept)
        bottom_layout.addStretch()
        bottom_layout.addWidget(btn_close)
        content_layout.addWidget(bottom_bar)

        scroll.setWidget(content)
        main_layout.addWidget(scroll)

        self.theme_mgr.theme_changed.connect(self._refresh_current_info)

        self._load_wallpaper_mode_state()

    def _load_wallpaper_mode_state(self):
        try:
            config = self.wallpaper_engine.config_mgr.get_wallpaper_config()
            enabled = self.wallpaper_engine.config_mgr.is_wallpaper_enabled()
            text_only = self.wallpaper_engine.config_mgr.is_wallpaper_text_only()
            mode = config.get("mode", "random")

            if not enabled:
                self.mode_off.setChecked(True)
            elif text_only:
                self.mode_text.setChecked(True)
            elif mode == "custom":
                self.mode_custom.setChecked(True)
            else:
                self.mode_random.setChecked(True)

            self._update_ui_state()
            self._update_wallpaper_preview()
        except Exception as e:
            logger.error(f"加载壁纸模式状态失败: {e}", exc_info=True)

    def _update_ui_state(self):
        is_custom = self.mode_custom.isChecked()
        self.upload_custom_btn.setEnabled(is_custom)

    def _update_wallpaper_preview(self):
        try:
            if self.mode_custom.isChecked():
                styles_dir = get_resource_path("Resource/wallpaper_styles")
                custom_dir = os.path.join(styles_dir, "custom")
                if os.path.exists(custom_dir):
                    images = [f for f in os.listdir(custom_dir) if f.lower().endswith(('.jpg', '.png'))]
                    if images:
                        pixmap = QPixmap(os.path.join(custom_dir, images[0]))
                        if not pixmap.isNull():
                            scaled = pixmap.scaled(240, 135, Qt.KeepAspectRatio, Qt.SmoothTransformation)
                            self.wallpaper_preview_label.setPixmap(scaled)
                            self.wallpaper_preview_label.setStyleSheet("border: 1px solid #aaa; background: transparent;")
                            self.wallpaper_status_label.setText("自定义壁纸")
                            return
                self.wallpaper_preview_label.setText("📤\n请上传自定义图片")
                self.wallpaper_preview_label.setStyleSheet("border: 1px solid #aaa; background: #333; color: white; font-size: 20px;")
                self.wallpaper_status_label.setText("未上传自定义壁纸")
            elif self.mode_random.isChecked():
                self.wallpaper_preview_label.setText("🎲\n随机切换")
                self.wallpaper_preview_label.setStyleSheet("border: 1px solid #aaa; background: #333; color: white; font-size: 20px;")
                self.wallpaper_status_label.setText("每天随机选择一种风格")
            elif self.mode_text.isChecked() or self.mode_off.isChecked():
                self.wallpaper_preview_label.setText("🖼️\n保持原有壁纸")
                self.wallpaper_preview_label.setStyleSheet("border: 1px solid #aaa; background: #333; color: white; font-size: 20px;")
                self.wallpaper_status_label.setText("使用原始壁纸背景")
        except Exception as e:
            logger.error(f"更新壁纸预览失败: {e}", exc_info=True)

    def _apply_wallpaper_changes(self):
        try:
            is_off = self.mode_off.isChecked()
            is_text = self.mode_text.isChecked()
            is_random = self.mode_random.isChecked()
            is_custom = self.mode_custom.isChecked()

            mode = "random"
            if is_custom:
                mode = "custom"
            elif is_random:
                mode = "random"
            else:
                mode = "random"

            enabled = not is_off
            text_only = is_text

            self.wallpaper_engine.config_mgr.set_wallpaper_enabled(enabled)
            self.wallpaper_engine.config_mgr.set_wallpaper_text_only(text_only)
            self.wallpaper_engine.config_mgr.set_wallpaper_mode(mode)

            self.wallpaper_engine.last_date = ""
            self.wallpaper_engine.used_indices = []
            self.wallpaper_engine._save_state()
            self.wallpaper_engine.mode = mode
            self.wallpaper_engine._initialize_day()

            course_name = self.main_window.class_name if self.main_window else "课表"
            if self.main_window:
                try:
                    now = datetime.now()
                    current_minutes = now.hour * 60 + now.minute

                    if self.main_window.week > 5:
                        course_name = "周末愉快 🎉"
                    elif ScheduleManager.is_school_over(self.main_window.schedule_data, current_minutes):
                        course_name = self.main_window.class_name
                    else:
                        status = ScheduleManager.get_current_course_status(
                            self.main_window.schedule_data,
                            self.main_window.week
                        )
                        current = status.get("current_course")
                        next_course = status.get("next_course")

                        if current:
                            for cfg in self.main_window._course_time_configs_objs:
                                btn = getattr(self.main_window, cfg.button_attr, None)
                                if btn and btn.text() == current:
                                    try:
                                        h, m, s = map(int, cfg.end_time.split(":"))
                                        end_minutes = h * 60 + m
                                        if 0 <= end_minutes - current_minutes <= 15:
                                            if next_course:
                                                course_name = f"下节 {next_course}"
                                            else:
                                                course_name = f"{current}ing"
                                        else:
                                            course_name = f"{current}ing"
                                    except Exception:
                                        course_name = f"{current}ing"
                                    break
                            else:
                                course_name = f"{current}ing"
                        elif next_course:
                            course_name = f"下节 {next_course}"
                        else:
                            course_name = self.main_window.class_name
                except Exception as e:
                    logger.error(f"获取课程名失败: {e}", exc_info=True)
                    course_name = self.main_window.class_name

            success = self.wallpaper_engine.get_next_wallpaper(course_name)
            self._update_wallpaper_preview()

            if success:
                mode_desc = "关闭" if is_off else ("文字渲染" if is_text else ("自定义" if is_custom else "随机"))
                logger.info(f"壁纸模式已更新：{mode_desc}")
                QMessageBox.information(
                    self,
                    "成功",
                    f"✅ 壁纸模式已更新！\n当前模式：{mode_desc}\n当前状态：{course_name}"
                )
            else:
                logger.warning("壁纸更新失败")
                QMessageBox.warning(
                    self,
                    "失败",
                    "❌ 壁纸更新失败，请检查配置。"
                )
        except Exception as e:
            logger.error(f"应用壁纸更改失败: {e}", exc_info=True)

    def _upload_custom_wallpaper(self):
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

            theme = self.theme_mgr.get_current_theme()
            style_config = {
                "text_color": theme.get("text", "#FFFFFF"),
                "glow_color": "#00F5FF",
                "glow_width": 20,
                "border_color": "#FFFFFF",
                "border_width": 2,
                "size": 280,
                "weight": "bold"
            }
            json_path = os.path.join(custom_dir, "style.json")
            with open(json_path, 'w', encoding='utf-8') as f:
                json.dump(style_config, f, ensure_ascii=False, indent=4)

            self.wallpaper_engine.styles_config = self.wallpaper_engine._load_all_styles()
            self._update_wallpaper_preview()
            self.mode_custom.setChecked(True)
            self._update_ui_state()
            logger.info(f"自定义壁纸已上传：{file_path}")
            QMessageBox.information(self, "成功", "自定义壁纸已上传！点击「立即应用」生效。")
        except Exception as e:
            logger.error(f"上传自定义壁纸失败: {e}", exc_info=True)
            QMessageBox.warning(self, "错误", f"上传失败：{e}")

    # ---------- 原有主题管理方法（保持不变，增加日志） ----------
    def _populate_list(self):
        try:
            self.list_widget.clear()
            self.all_themes = self.theme_mgr.get_all_themes()
            current_index = self.theme_mgr._current_index

            for i, theme in enumerate(self.all_themes):
                name = theme.get("name", f"主题 {i+1}")
                is_custom = theme.get("is_custom", False)
                pref = self.theme_mgr.get_theme_preference(i)
                enabled = pref["enabled"]
                weight = pref["weight"]
                is_current = (i == current_index)

                widget = QWidget()
                widget.setMinimumHeight(44)
                widget._index = i
                widget.setProperty("selected", False)
                layout = QHBoxLayout(widget)
                layout.setContentsMargins(8, 4, 8, 4)
                layout.setSpacing(10)

                color_block = QFrame()
                color_block.setFixedSize(24, 24)
                color_block.setStyleSheet(f"background: {theme['background']}; border: 1px solid #888; border-radius: 4px;")
                layout.addWidget(color_block)

                name_label = QLabel(name)
                name_label.setFont(QFont("Microsoft YaHei", 10))
                if is_custom:
                    name_label.setStyleSheet("color: #2E86C1; font-style: italic;")
                else:
                    name_label.setStyleSheet("color: #2C3E50;")
                layout.addWidget(name_label)

                if is_current:
                    current_label = QLabel("⭐ 当前使用")
                    current_label.setStyleSheet("color: #E67E22; font-weight: bold; font-size: 11px;")
                    layout.addWidget(current_label)

                status_label = QLabel()
                if not enabled:
                    status_label.setText("🚫 禁用")
                    status_label.setStyleSheet("color: #E74C3C; font-weight: bold; font-size: 11px;")
                elif weight > 1:
                    status_label.setText(f"⭐ 优先 (x{weight})")
                    status_label.setStyleSheet("color: #F39C12; font-weight: bold; font-size: 11px;")
                else:
                    status_label.setText("✓ 正常")
                    status_label.setStyleSheet("color: #27AE60; font-weight: bold; font-size: 11px;")
                layout.addWidget(status_label)

                layout.addStretch()

                if is_custom:
                    del_btn = QPushButton("✕")
                    del_btn.setFixedSize(24, 24)
                    del_btn.setStyleSheet("""
                        QPushButton {
                            background: #E74C3C;
                            color: white;
                            border-radius: 12px;
                            font-size: 13px;
                            font-weight: bold;
                        }
                        QPushButton:hover {
                            background: #C0392B;
                        }
                    """)
                    del_btn.clicked.connect(lambda checked, idx=i: self._delete_custom_theme(idx))
                    layout.addWidget(del_btn)

                if i == self.current_index:
                    widget.setStyleSheet("background-color: #D6EAF8; border: 2px solid #2E86C1; border-radius: 4px;")
                    widget.setProperty("selected", True)
                else:
                    widget.setStyleSheet("")
                    widget.setProperty("selected", False)

                item = QListWidgetItem()
                item.setSizeHint(widget.sizeHint())
                self.list_widget.addItem(item)
                self.list_widget.setItemWidget(item, widget)

            self._refresh_current_info()
        except Exception as e:
            logger.error(f"填充主题列表失败: {e}", exc_info=True)

    def _refresh_current_info(self):
        try:
            current = self.theme_mgr.get_current_theme()
            name = current.get("name", "未命名")
            self.current_info_label.setText(f"⭐ 当前配色：{name}")
            self.current_index = self.theme_mgr._current_index
            self._select_current()
        except Exception as e:
            logger.error(f"刷新当前信息失败: {e}", exc_info=True)

    def _select_current(self):
        try:
            for i in range(self.list_widget.count()):
                item = self.list_widget.item(i)
                if item:
                    widget = self.list_widget.itemWidget(item)
                    if widget:
                        if i == self.current_index:
                            widget.setStyleSheet("background-color: #D6EAF8; border: 2px solid #2E86C1; border-radius: 4px;")
                            widget.setProperty("selected", True)
                            self.list_widget.setCurrentRow(i)
                        else:
                            widget.setStyleSheet("")
                            widget.setProperty("selected", False)
        except Exception as e:
            logger.error(f"选择当前主题失败: {e}", exc_info=True)

    def _on_item_selected(self, item):
        try:
            if item is None:
                return
            index = self.list_widget.row(item)
            self.current_index = index
            pref = self.theme_mgr.get_theme_preference(index)
            self.weight_spin.setValue(pref["weight"])
            self._select_current()
            self._refresh_preview()
        except Exception as e:
            logger.error(f"主题选择失败: {e}", exc_info=True)

    def _refresh_preview(self):
        try:
            layout = self.preview_widget.layout()
            if layout:
                while layout.count():
                    child = layout.takeAt(0)
                    if child.widget():
                        child.widget().deleteLater()
            else:
                layout = QVBoxLayout(self.preview_widget)
                layout.setContentsMargins(12, 12, 12, 12)

            theme = self.all_themes[self.current_index]

            grid = QGridLayout()
            grid.setSpacing(8)
            colors = [
                ("背景", theme.get("background", "#FFFFFF")),
                ("主按钮", theme.get("normal_start", "#CCCCCC")),
                ("主按钮悬停", theme.get("normal_hover", "#DDDDDD")),
                ("激活1", theme.get("active1_start", "#AADDAA")),
                ("激活2", theme.get("active2_start", "#AABBDD")),
                ("辅助", theme.get("secondary", "#EEEEEE")),
                ("文字", theme.get("text", "#000000"))
            ]
            for i, (label, color) in enumerate(colors):
                row = i // 3
                col = i % 3
                block = QFrame()
                block.setFixedSize(70, 40)
                block.setStyleSheet(f"background: {color}; border: 1px solid #888; border-radius: 4px;")
                block.setToolTip(f"{label}: {color}")
                grid.addWidget(block, row, col*2)
                label_w = QLabel(label)
                label_w.setAlignment(Qt.AlignCenter)
                label_w.setFont(QFont("Arial", 9))
                grid.addWidget(label_w, row, col*2+1)

            layout.addLayout(grid)

            name = theme.get("name", "未命名")
            pref = self.theme_mgr.get_theme_preference(self.current_index)
            status = "启用" if pref["enabled"] else "禁用"
            weight = pref["weight"]
            is_current = (self.current_index == self.theme_mgr._current_index)
            current_tag = " ⭐ 当前使用" if is_current else ""
            info = f"{name}{current_tag}  |  状态: {status}  |  权重: {weight}"
            info_label = QLabel(info)
            info_label.setAlignment(Qt.AlignCenter)
            info_label.setFont(QFont("Microsoft YaHei", 11))
            info_label.setStyleSheet("padding: 8px; background: rgba(0,0,0,0.06); border-radius: 4px;")
            layout.addWidget(info_label)
        except Exception as e:
            logger.error(f"刷新预览失败: {e}", exc_info=True)

    def _apply_current_theme(self):
        try:
            index = self.list_widget.currentRow()
            if index < 0:
                QMessageBox.information(self, "提示", "请先在列表中点击选中一个配色方案")
                return
            pref = self.theme_mgr.get_theme_preference(index)
            if not pref["enabled"]:
                QMessageBox.warning(self, "警告", "该主题已被禁用，无法设为当前配色。请先启用。")
                return
            self.theme_mgr.set_current_theme_by_index(index)
            self._populate_list()
            self._select_current()
            self.list_widget.setCurrentRow(index)
            self._on_item_selected(self.list_widget.currentItem())
            logger.info(f"切换到配色：{self.all_themes[index]['name']}")
            QMessageBox.information(self, "成功", f"已切换到配色：{self.all_themes[index]['name']}")
        except Exception as e:
            logger.error(f"应用当前主题失败: {e}", exc_info=True)

    def _toggle_enable(self):
        try:
            index = self.list_widget.currentRow()
            if index < 0:
                QMessageBox.information(self, "提示", "请先在列表中点击选中一个配色方案")
                return
            pref = self.theme_mgr.get_theme_preference(index)
            new_enabled = not pref["enabled"]
            self.theme_mgr.set_theme_preference(index, new_enabled, pref["weight"])
            self._populate_list()
            self.list_widget.setCurrentRow(index)
            self._on_item_selected(self.list_widget.currentItem())
            logger.info(f"主题 {self.all_themes[index]['name']} 状态切换为：{'启用' if new_enabled else '禁用'}")
        except Exception as e:
            logger.error(f"切换主题状态失败: {e}", exc_info=True)

    def _set_priority(self):
        try:
            index = self.list_widget.currentRow()
            if index < 0:
                QMessageBox.information(self, "提示", "请先在列表中点击选中一个配色方案")
                return
            self.weight_spin.setValue(5)
            self._on_weight_changed(5)
        except Exception as e:
            logger.error(f"设置优先级失败: {e}", exc_info=True)

    def _on_weight_changed(self, value):
        try:
            index = self.list_widget.currentRow()
            if index < 0:
                return
            pref = self.theme_mgr.get_theme_preference(index)
            self.theme_mgr.set_theme_preference(index, pref["enabled"], value)
            self._populate_list()
            self.list_widget.setCurrentRow(index)
            self._on_item_selected(self.list_widget.currentItem())
        except Exception as e:
            logger.error(f"权重修改失败: {e}", exc_info=True)

    def _reset_all_preferences(self):
        try:
            reply = QMessageBox.question(
                self,
                "确认重置",
                "确定要重置所有配色偏好吗？\n所有主题将被启用，权重设为 1。",
                QMessageBox.Yes | QMessageBox.No
            )
            if reply == QMessageBox.Yes:
                for i in range(len(self.all_themes)):
                    self.theme_mgr.set_theme_preference(i, True, 1)
                self._populate_list()
                self._select_current()
                logger.info("所有主题偏好已重置")
                QMessageBox.information(self, "成功", "已重置所有偏好！")
        except Exception as e:
            logger.error(f"重置偏好失败: {e}", exc_info=True)

    def _delete_custom_theme(self, index):
        try:
            reply = QMessageBox.question(self, "确认删除", "确定要删除该自定义主题吗？",
                                         QMessageBox.Yes | QMessageBox.No)
            if reply == QMessageBox.Yes:
                self.theme_mgr.delete_custom_theme(index)
                self._populate_list()
                self._select_current()
                self._refresh_preview()
                logger.info(f"删除自定义主题索引：{index}")
        except Exception as e:
            logger.error(f"删除自定义主题失败: {e}", exc_info=True)

    def _add_custom_theme(self):
        try:
            colors = {}
            for key, (edit, preview) in self.color_inputs.items():
                color_text = edit.text().strip()
                if not color_text:
                    QMessageBox.warning(self, "错误", f"请填写 {key} 的颜色值")
                    return
                if not re.match(r'^#[0-9A-Fa-f]{6}$', color_text):
                    QMessageBox.warning(self, "错误", f"{key} 的颜色格式不正确，应为 #RRGGBB")
                    return
                colors[key] = color_text

            name = self.custom_name_edit.text().strip()
            if not name:
                name = f"自定义 {len(self.theme_mgr._custom_themes)+1}"

            theme = {
                "name": name,
                "is_custom": True,
                "normal_start": colors["normal_start"],
                "normal_end": colors["normal_end"],
                "normal_hover": colors["normal_start"],
                "normal_pressed": colors["normal_end"],
                "active1_start": colors["active1_start"],
                "active1_end": colors["active1_end"],
                "active1_hover": colors["active1_start"],
                "active1_pressed": colors["active1_end"],
                "active2_start": colors["active2_start"],
                "active2_end": colors["active2_end"],
                "active2_hover": colors["active2_start"],
                "active2_pressed": colors["active2_end"],
                "secondary": colors["secondary"],
                "secondary_hover": colors["secondary_hover"],
                "secondary_pressed": colors["secondary_pressed"],
                "background": colors["background"],
                "text": colors["text"]
            }
            self.theme_mgr.add_custom_theme(theme)
            self._populate_list()
            new_index = len(self.theme_mgr._builtin_themes) + len(self.theme_mgr._custom_themes) - 1
            self.list_widget.setCurrentRow(new_index)
            self._on_item_selected(self.list_widget.currentItem())
            logger.info(f"添加自定义主题：{name}")
            QMessageBox.information(self, "成功", f"自定义主题 '{name}' 已添加！")
        except Exception as e:
            logger.error(f"添加自定义主题失败: {e}", exc_info=True)

    def _on_font_weight_changed(self, index):
        try:
            weight = self.font_weight_combo.itemData(index)
            if weight:
                self.theme_mgr.set_font_weight(weight)
                logger.info(f"字体粗细修改为：{weight}")
        except Exception as e:
            logger.error(f"字体粗细修改失败: {e}", exc_info=True)

    def closeEvent(self, event):
        try:
            self.theme_mgr.theme_changed.disconnect(self._refresh_current_info)
        except Exception:
            pass
        event.accept()