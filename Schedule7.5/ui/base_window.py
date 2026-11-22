"""
ui/base_window.py
所有 UI 窗口的基类/Mixin，封装了通用的无边框标题栏、窗口拖动、资源/数据路径获取及主题刷新逻辑。

【使用示例】
class MyWindow(QMainWindow, BaseWindow):
    def __init__(self):
        super().__init__()

        # 1. 应用基础窗口设置（无边框、置顶、图标）
        self.apply_base_window_settings("我的窗口标题", stay_on_top=True)

        # 2. 创建自定义标题栏
        self.title_bar = self.setup_custom_title_bar("我的窗口标题")

        # 3. 初始化窗口拖动（将拖动事件绑定到标题栏）
        self.init_window_drag(self.title_bar)

        # 4. 构建主界面布局
        central_widget = QWidget()
        self.setCentralWidget(central_widget)
        main_layout = QVBoxLayout(central_widget)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        # 将标题栏添加到主布局顶部
        main_layout.addWidget(self.title_bar)

        # ... 添加其他 UI 组件 ...
"""

"""
ui/base_window.py
所有 UI 窗口的基类/Mixin，封装了通用的无边框标题栏、窗口拖动、资源/数据路径获取及主题刷新逻辑。
增加日志记录
"""
import sys
import os
from typing import Optional, Callable

from PyQt5.QtWidgets import (
    QWidget, QHBoxLayout, QLabel, QPushButton,
    QApplication, QVBoxLayout
)
from PyQt5.QtCore import Qt, QPoint
from PyQt5.QtGui import QIcon, QFont

from utils.logger import get_logger

logger = get_logger(__name__)


class BaseWindow:
    """
    UI 窗口基类 (Mixin)。
    设计为多重继承使用，不直接继承 Qt 窗口类，避免 MRO (方法解析顺序) 冲突。
    """

    @property
    def theme_manager(self):
        if not hasattr(self, '_theme_manager'):
            from ui.theme_manager import ThemeManager
            self._theme_manager = ThemeManager()
        return self._theme_manager

    @property
    def file_utils(self):
        if not hasattr(self, '_file_utils'):
            from utils.file_utils import FileUtils
            self._file_utils = FileUtils()
        return self._file_utils

    def _get_resource_path(self, relative_path: str) -> str:
        return self.file_utils.get_resource_path(relative_path)

    def _get_data_path(self, relative_path: str = "", see_and_create: bool = True) -> str:
        return self.file_utils.get_data_path(relative_path, see_and_create)

    def apply_base_window_settings(self, title: str = "Wwx 自动课表7.5", stay_on_top: bool = True):
        self.setWindowTitle(title)

        icon_path = self._get_resource_path("icon.ico")
        if os.path.exists(icon_path):
            self.setWindowIcon(QIcon(icon_path))

        flags = Qt.FramelessWindowHint
        if stay_on_top:
            flags |= Qt.WindowStaysOnTopHint

        self.setWindowFlags(self.windowFlags() | flags)

    def setup_custom_title_bar(
        self,
        title_text: str = "Wwx 自动课表7.5",
        show_minimize: bool = True,
        show_close: bool = True,
        close_callback: Optional[Callable] = None
    ) -> QWidget:
        title_bar = QWidget()
        title_bar.setFixedHeight(30)
        title_bar.setObjectName("custom_title_bar")
        title_bar.setStyleSheet(self.theme_manager.get_title_bar_style())

        layout = QHBoxLayout(title_bar)
        layout.setContentsMargins(10, 0, 10, 0)
        layout.setSpacing(5)

        title_label = QLabel(title_text)
        title_label.setFont(QFont("SimHei", 10, QFont.Bold))
        title_label.setStyleSheet(self.theme_manager.get_title_label_style())
        layout.addWidget(title_label)

        layout.addStretch()

        if show_minimize:
            btn_minimize = QPushButton("—")
            btn_minimize.setFixedSize(25, 25)
            btn_minimize.setStyleSheet(self.theme_manager.get_normal_btn_style())
            btn_minimize.clicked.connect(self.showMinimized)
            layout.addWidget(btn_minimize)

        if show_close:
            btn_close = QPushButton("×")
            btn_close.setFixedSize(25, 25)
            btn_close.setStyleSheet(self.theme_manager.get_close_btn_style())

            if close_callback:
                btn_close.clicked.connect(close_callback)
            else:
                btn_close.clicked.connect(self.close)
            layout.addWidget(btn_close)

        self._custom_title_bar = title_bar

        try:
            self.theme_manager.theme_changed.connect(
                self.refresh_theme, type=Qt.UniqueConnection
            )
        except TypeError:
            pass

        return title_bar

    def init_window_drag(self, drag_widget: QWidget):
        drag_widget.mousePressEvent = self._on_drag_press
        drag_widget.mouseMoveEvent = self._on_drag_move
        drag_widget.mouseReleaseEvent = self._on_drag_release

    def _on_drag_press(self, event):
        if event.button() == Qt.LeftButton:
            self._drag_pos = event.globalPos() - self.frameGeometry().topLeft()
            event.accept()

    def _on_drag_move(self, event):
        if event.buttons() == Qt.LeftButton and hasattr(self, '_drag_pos') and self._drag_pos is not None:
            self.move(event.globalPos() - self._drag_pos)
            event.accept()

    def _on_drag_release(self, event):
        if hasattr(self, '_drag_pos'):
            self._drag_pos = None

    def refresh_theme(self):
        try:
            if hasattr(self, '_custom_title_bar') and self._custom_title_bar:
                self._custom_title_bar.setStyleSheet(self.theme_manager.get_title_bar_style())

                for btn in self._custom_title_bar.findChildren(QPushButton):
                    if btn.text() == "×":
                        btn.setStyleSheet(self.theme_manager.get_close_btn_style())
                    else:
                        btn.setStyleSheet(self.theme_manager.get_normal_btn_style())

                for lbl in self._custom_title_bar.findChildren(QLabel):
                    lbl.setStyleSheet(self.theme_manager.get_title_label_style())
        except Exception as e:
            logger.error(f"刷新主题失败: {e}", exc_info=True)