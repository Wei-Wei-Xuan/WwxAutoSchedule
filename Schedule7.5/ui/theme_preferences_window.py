"""
ui/theme_preferences_window.py
外观设置窗口 - 主题管理 + 壁纸设置（四种模式）
增加日志记录
"""
import re
import random

from PyQt5.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QListWidget, QListWidgetItem, QWidget, QComboBox, QSpinBox,
    QScrollArea, QGridLayout, QLineEdit, QMessageBox,
    QFrame, QRadioButton, QGroupBox, QColorDialog,
)
from PyQt5.QtCore import Qt
from PyQt5.QtGui import QColor, QFont

from ui.base_window import BaseWindow
from ui.theme_manager import ThemeManager
from utils.logger import get_logger

logger = get_logger(__name__)


# 浅色模板：只有 7 个核心色，hover/pressed 由 _add_custom_theme 自动推导
PALETTE_TEMPLATES = [
    ("云朵蓝 · Cloud", {
        "background": "#F4F8FD", "normal_start": "#BBD8F5", "normal_end": "#D6E7FA",
        "active1_start": "#BFE3D0", "active1_end": "#D9F0E4",
        "secondary": "#E4EDF7", "text": "#2C3E50",
    }),
    ("海盐青 · SeaSalt", {
        "background": "#F2FAF8", "normal_start": "#A8E0D4", "normal_end": "#C9EFE7",
        "active1_start": "#F6D6C7", "active1_end": "#FBE7DD",
        "secondary": "#DFF1EC", "text": "#2D4A46",
    }),
    ("奶油杏 · Cream", {
        "background": "#FFF9F1", "normal_start": "#F3D2A8", "normal_end": "#F8E3C6",
        "active1_start": "#C9E3C1", "active1_end": "#DFF0D9",
        "secondary": "#F4E8D8", "text": "#4A3B2A",
    }),
    ("樱花粉 · Sakura", {
        "background": "#FFF6F8", "normal_start": "#F6C7D2", "normal_end": "#FBDCE3",
        "active1_start": "#CBE3F0", "active1_end": "#E0F0F8",
        "secondary": "#F7E3E8", "text": "#4B3440",
    }),
    ("薄雾紫 · Mist", {
        "background": "#F8F5FC", "normal_start": "#D8C9ED", "normal_end": "#E9DFF6",
        "active1_start": "#C6E3D9", "active1_end": "#DFF1EA",
        "secondary": "#ECE5F6", "text": "#3E3450",
    }),
    ("青提绿 · Grape", {
        "background": "#F5FBF3", "normal_start": "#BFE0AE", "normal_end": "#D7EDCC",
        "active1_start": "#F3D8B8", "active1_end": "#FAE8D4",
        "secondary": "#E2F0DB", "text": "#33452D",
    }),
    ("燕麦灰 · Oat", {
        "background": "#FAF9F6", "normal_start": "#DED7CB", "normal_end": "#ECE7DE",
        "active1_start": "#C9DCE8", "active1_end": "#E0EDF5",
        "secondary": "#EDE9E1", "text": "#3E3A34",
    }),
    ("薄荷苏打 · Mint", {
        "background": "#F3FBF9", "normal_start": "#B9E6D8", "normal_end": "#D4F2E9",
        "active1_start": "#F4D3D0", "active1_end": "#FBE5E3",
        "secondary": "#DDF2EC", "text": "#2F4742",
    }),
    ("香槟金 · Champagne", {
        "background": "#FDFBF5", "normal_start": "#E9D7B0", "normal_end": "#F3E7CD",
        "active1_start": "#C9DDD0", "active1_end": "#E0EEE5",
        "secondary": "#F1E9D8", "text": "#4A4130",
    }),
    ("雾霾蓝 · Haze", {
        "background": "#F6F8FB", "normal_start": "#C3D2E3", "normal_end": "#DAE4EF",
        "active1_start": "#D8D0E6", "active1_end": "#E9E3F2",
        "secondary": "#E3E9F0", "text": "#34404F",
    }),
]


def _darken(hex_color: str, factor: float = 0.12) -> str:
    try:
        c = QColor(hex_color)
        if not c.isValid():
            return hex_color
        return c.darker(int(100 + factor * 100)).name()
    except Exception:
        return hex_color


class ThemePreferencesWindow(QDialog, BaseWindow):
    """外观设置窗口（配色管理 + 字体设置）"""

    PALETTE_TEMPLATES = PALETTE_TEMPLATES

    def __init__(self, parent=None, main_window=None):
        # 独立顶层窗口，避免被设置窗口的属主关系绑住
        super().__init__(None)
        self.logger = logger
        self.theme_mgr = ThemeManager()
        self.all_themes = self.theme_mgr.get_all_themes()
        self.current_index = self.theme_mgr._current_index
        self.main_window = main_window

        self.setWindowTitle("外观设置")
        self.setModal(False)
        # 7.8：只有主窗口置顶
        self.setWindowFlags(
            Qt.Window | Qt.FramelessWindowHint | Qt.WindowMinMaxButtonsHint
        )
        self.resize(1100, 850)

        self._init_ui()
        self._populate_list()
        self._select_current()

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

        custom_group = QGroupBox("自定义配色（快速版）")
        custom_group.setFont(QFont("Microsoft YaHei", 11))
        custom_layout = QVBoxLayout(custom_group)
        custom_layout.setSpacing(8)

        tip = QLabel(
            "不用再记 #RRGGBB：点色块直接选颜色，或先用模板/随机浅色一键填满，再微调。"
        )
        tip.setWordWrap(True)
        tip.setStyleSheet("color: #666; font-size: 12px;")
        custom_layout.addWidget(tip)

        preset_row = QHBoxLayout()
        preset_row.addWidget(QLabel("配色模板："))
        self.palette_combo = QComboBox()
        self.palette_combo.addItem("（选择模板一键填充）", "")
        for tpl_name, _colors in self.PALETTE_TEMPLATES:
            self.palette_combo.addItem(tpl_name, tpl_name)
        self.palette_combo.currentIndexChanged.connect(self._on_palette_selected)
        preset_row.addWidget(self.palette_combo, stretch=1)
        self.random_palette_btn = QPushButton("🎲 随机浅色")
        self.random_palette_btn.clicked.connect(self._random_light_palette)
        preset_row.addWidget(self.random_palette_btn)
        self.copy_current_btn = QPushButton("📋 复制当前配色")
        self.copy_current_btn.clicked.connect(self._copy_current_palette)
        preset_row.addWidget(self.copy_current_btn)
        custom_layout.addLayout(preset_row)

        name_layout = QHBoxLayout()
        name_layout.addWidget(QLabel("名称："))
        self.custom_name_edit = QLineEdit()
        self.custom_name_edit.setPlaceholderText("例如：雾蓝晨读")
        name_layout.addWidget(self.custom_name_edit)
        custom_layout.addLayout(name_layout)

        color_grid = QGridLayout()
        color_grid.setVerticalSpacing(6)
        color_grid.setHorizontalSpacing(10)
        self.color_inputs = {}
        # 只让用户填 7 个核心颜色，hover/pressed 由代码自动推导
        fields = [
            ("背景", "background"),
            ("主按钮 A", "normal_start"),
            ("主按钮 B", "normal_end"),
            ("选中 A", "active1_start"),
            ("选中 B", "active1_end"),
            ("辅助按钮", "secondary"),
            ("文字颜色", "text"),
        ]
        for row, (label, key) in enumerate(fields):
            col = row % 2
            grid_row = row // 2
            color_grid.addWidget(QLabel(label), grid_row, col * 3)
            edit = QLineEdit()
            edit.setPlaceholderText("#RRGGBB")
            edit.setFixedWidth(95)
            color_grid.addWidget(edit, grid_row, col * 3 + 1)
            swatch = QPushButton()
            swatch.setFixedSize(28, 28)
            swatch.setStyleSheet(
                "background: #ffffff; border: 1px solid #999; border-radius: 5px;"
            )
            swatch.setToolTip("点击选颜色")
            swatch.clicked.connect(
                lambda checked=False, k=key: self._pick_color(k)
            )
            color_grid.addWidget(swatch, grid_row, col * 3 + 2)
            edit.textChanged.connect(
                lambda text, k=key: self._update_swatch(k, text)
            )
            self.color_inputs[key] = (edit, swatch)

        custom_layout.addLayout(color_grid)
        btn_add = QPushButton("➕ 保存为自定义配色")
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

    # ---------- 自定义配色辅助 ----------
    def _fill_palette(self, colors: dict):
        for key, value in (colors or {}).items():
            if key in self.color_inputs:
                self.color_inputs[key][0].setText(value)

    def _on_palette_selected(self, index):
        if index <= 0:
            return
        name = self.palette_combo.itemData(index)
        for tpl_name, colors in PALETTE_TEMPLATES:
            if tpl_name == name:
                self._fill_palette(colors)
                self.custom_name_edit.setText(name.split(" · ")[0])
                break

    def _random_light_palette(self):
        """一键生成浅色配色：背景很浅、按钮/选中为同色系中浅色。"""
        try:
            base_hue = random.randint(0, 359)
            def c(h, s, l):
                return QColor.fromHsl(h % 360, s, l).name()
            bg = c(base_hue, 60, 247)
            normal_a = c(base_hue, 110, 205)
            normal_b = c(base_hue, 95, 225)
            accent_hue = (base_hue + random.choice([120, 180, 240])) % 360
            active_a = c(accent_hue, 95, 210)
            active_b = c(accent_hue, 80, 230)
            secondary = c(base_hue, 50, 232)
            self._fill_palette({
                "background": bg, "normal_start": normal_a, "normal_end": normal_b,
                "active1_start": active_a, "active1_end": active_b,
                "secondary": secondary, "text": "#2C3E50",
            })
            self.custom_name_edit.setText(f"浅色 {base_hue}°")
        except Exception as e:
            logger.error(f"生成随机浅色失败: {e}", exc_info=True)

    def _copy_current_palette(self):
        try:
            theme = self.theme_mgr.get_current_theme() or {}
            self._fill_palette({
                "background": theme.get("background", "#F5F7FA"),
                "normal_start": theme.get("normal_start", "#CCCCCC"),
                "normal_end": theme.get("normal_end", "#DDDDDD"),
                "active1_start": theme.get("active1_start", "#AADDAA"),
                "active1_end": theme.get("active1_end", "#BBDDBB"),
                "secondary": theme.get("secondary", "#EEEEEE"),
                "text": theme.get("text", "#2C3E50"),
            })
            self.custom_name_edit.setText(f"{theme.get('name', '当前配色')} 副本")
        except Exception as e:
            logger.error(f"复制当前配色失败: {e}", exc_info=True)

    def _pick_color(self, key):
        try:
            edit = self.color_inputs[key][0]
            color = QColorDialog.getColor(
                QColor(edit.text().strip() or "#FFFFFF"), self, "选择颜色"
            )
            if color.isValid():
                edit.setText(color.name())
        except Exception as e:
            logger.error(f"选择颜色失败: {e}", exc_info=True)

    def _update_swatch(self, key, text):
        try:
            edit, swatch = self.color_inputs[key]
            color = QColor(text.strip())
            if color.isValid():
                swatch.setStyleSheet(
                    f"background: {color.name()}; border: 1px solid #666; border-radius: 5px;"
                )
            else:
                swatch.setStyleSheet(
                    "background: #ffffff; border: 1px solid #E74C3C; border-radius: 5px;"
                )
        except Exception:
            pass

    def _add_custom_theme(self):
        try:
            colors = {}
            labels = {
                "background": "背景", "normal_start": "主按钮 A", "normal_end": "主按钮 B",
                "active1_start": "选中 A", "active1_end": "选中 B",
                "secondary": "辅助按钮", "text": "文字颜色",
            }
            for key, (edit, swatch) in self.color_inputs.items():
                color_text = edit.text().strip()
                if not color_text:
                    QMessageBox.warning(self, "缺少颜色", f"请填写「{labels.get(key, key)}」。")
                    return
                if not re.match(r'^#[0-9A-Fa-f]{6}$', color_text):
                    QMessageBox.warning(
                        self, "颜色格式不对",
                        f"「{labels.get(key, key)}」不是 #RRGGBB 格式。\n"
                        "可以直接点右边的色块选颜色。"
                    )
                    return
                colors[key] = color_text

            name = self.custom_name_edit.text().strip()
            if not name:
                name = f"自定义 {len(self.theme_mgr._custom_themes) + 1}"

            # hover/pressed 自动推导，用户不用填 11 个颜色
            theme = {
                "name": name,
                "is_custom": True,
                "normal_start": colors["normal_start"],
                "normal_end": colors["normal_end"],
                "normal_hover": colors["normal_end"],
                "normal_pressed": _darken(colors["normal_start"], 0.18),
                "active1_start": colors["active1_start"],
                "active1_end": colors["active1_end"],
                "active1_hover": colors["active1_end"],
                "active1_pressed": _darken(colors["active1_start"], 0.18),
                "active2_start": colors["active1_start"],
                "active2_end": colors["active1_end"],
                "active2_hover": colors["active1_end"],
                "active2_pressed": _darken(colors["active1_start"], 0.18),
                "secondary": colors["secondary"],
                "secondary_hover": _darken(colors["secondary"], 0.10),
                "secondary_pressed": _darken(colors["secondary"], 0.20),
                "background": colors["background"],
                "text": colors["text"],
            }
            index = self.theme_mgr.add_custom_theme(theme)
            self._populate_list()
            self.list_widget.setCurrentRow(index)
            self._on_item_selected(self.list_widget.currentItem())
            self._refresh_preview()
            self.palette_combo.setCurrentIndex(0)
            self.custom_name_edit.clear()
            logger.info(f"添加自定义主题：{name}")
            QMessageBox.information(
                self, "已添加", f"自定义配色「{name}」已添加。\n"
                "点左侧列表选中它，再点「设为当前配色」即可使用。"
            )
        except Exception as e:
            logger.error(f"添加自定义主题失败: {e}", exc_info=True)
            QMessageBox.warning(self, "添加失败", f"添加自定义配色失败：{e}")

    def _on_font_weight_changed(self, index):
        try:
            weight = self.font_weight_combo.itemData(index)
            if weight:
                self.theme_mgr.set_font_weight(weight)
                logger.info(f"字体粗细修改为：{weight}")
        except Exception as e:
            logger.error(f"字体粗细修改失败: {e}", exc_info=True)

    def showEvent(self, event):
        super().showEvent(event)
        try:
            self.theme_mgr.theme_changed.connect(
                self._refresh_current_info, Qt.UniqueConnection
            )
        except Exception:
            pass
        try:
            self._refresh_current_info()
        except Exception:
            pass

    def closeEvent(self, event):
        try:
            self.theme_mgr.theme_changed.disconnect(self._refresh_current_info)
        except Exception:
            pass
        event.accept()