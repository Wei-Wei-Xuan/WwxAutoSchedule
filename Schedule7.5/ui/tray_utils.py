"""
ui/tray_utils.py - 托盘图标与"隐藏任务栏按钮"的公共小工具（8.0 新增）

需求：8.0 起主窗口只留在系统托盘里，不再占用任务栏。
做法：给窗口加上 Windows 的 WS_EX_TOOLWINDOW 扩展样式（托盘类工具窗口的
标准做法），再配合 QSystemTrayIcon。注意 Qt 在 show() 时可能重写扩展样式，
所以调用点放在 showEvent 里。
"""
import sys

from PyQt5.QtWidgets import QMenu, QSystemTrayIcon
from PyQt5.QtGui import QIcon

from utils.logger import get_logger

logger = get_logger(__name__)

GWL_EXSTYLE = -20
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_APPWINDOW = 0x00040000
SWP_NOMOVE = 0x0002
SWP_NOSIZE = 0x0001
SWP_NOZORDER = 0x0004
SWP_FRAMECHANGED = 0x0020


def hide_from_taskbar(widget) -> bool:
    """把顶层窗口从任务栏/Alt+Tab 里摘掉（只影响外观，不影响窗口本身）。"""
    if sys.platform != "win32":
        return False
    try:
        import ctypes
        hwnd = int(widget.winId())
        if not hwnd:
            return False
        user32 = ctypes.windll.user32
        style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        style = (style | WS_EX_TOOLWINDOW) & ~WS_EX_APPWINDOW
        user32.SetWindowLongW(hwnd, GWL_EXSTYLE, style)
        user32.SetWindowPos(hwnd, 0, 0, 0, 0, 0,
                            SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_FRAMECHANGED)
        return True
    except Exception as e:
        logger.warning(f"隐藏任务栏按钮失败：{e}")
        return False


def create_tray_icon(parent, icon_path: str, tooltip: str):
    """创建托盘图标（菜单由调用方通过 build_menu 填充）。"""
    icon = QIcon(icon_path) if icon_path else QIcon()
    tray = QSystemTrayIcon(icon if not icon.isNull() else parent.windowIcon(), parent)
    tray.setToolTip(tooltip)
    return tray


def build_menu(items):
    """
    items: [(文本, 回调, 是否可勾选, 是否已勾选), ...]；文本为空串时插入分隔线。
    """
    menu = QMenu()
    for item in items:
        label = item[0]
        if not label:
            menu.addSeparator()
            continue
        callback = item[1] if len(item) > 1 else None
        checkable = bool(item[2]) if len(item) > 2 else False
        checked = bool(item[3]) if len(item) > 3 else False
        action = menu.addAction(label)
        action.setCheckable(checkable)
        if checkable:
            action.setChecked(checked)
        if callback is not None:
            if checkable:
                action.toggled.connect(callback)
            else:
                action.triggered.connect(callback)
    return menu
