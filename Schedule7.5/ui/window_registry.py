"""
ui/window_registry.py - 非模态工具窗口的统一打开方式

背景
以前设置窗口、外观设置、壁纸配置都是 `QDialog(parent=主窗口)` + `exec_()`，
在 Windows 上会形成"父子/属主窗口"关系：子窗口盖住主窗口，主窗口点不动，
一层套一层时非常难受。

这里统一约定：
1. 工具窗口一律 **parent=None**，是独立顶层窗口（任务栏可切、可拖动）；
2. 一律 **非模态**，打开后主窗口/上一层窗口仍可点击；
3. 同一 key 只保留一个实例，重复点击时把已有窗口提到前面，避免叠窗；
4. 打开位置优先贴在 owner 右侧，右侧放不下就放左侧，再不行居中。
"""
from typing import Any, Callable, Dict

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QApplication
from utils.logger import get_logger

logger = get_logger(__name__)

_windows: Dict[str, Any] = {}


def _available_geometry():
    app = QApplication.instance()
    if app is None:
        return None
    screen = app.primaryScreen()
    if screen is None:
        return None
    return screen.availableGeometry()


def place_window(window, owner=None, offset: int = 24):
    """把窗口放到 owner 旁边；空间不够时换边或居中，并夹在屏幕可用区域内。"""
    avail = _available_geometry()
    if avail is None:
        return
    width = max(1, window.width())
    height = max(1, window.height())

    if owner is not None:
        try:
            if owner.isVisible():
                rect = owner.frameGeometry()
                if rect.width() > avail.width() * 0.6:
                    # 横条主窗口几乎占满屏幕宽度：放到它下面，别盖住课表
                    x = max(avail.left() + 8, rect.left() + offset)
                    y = rect.bottom() + offset
                    y = min(max(y, avail.top() + 8), avail.bottom() - height - 8)
                else:
                    x = rect.right() + offset
                    y = rect.top()
                    if x + width > avail.right():
                        x = rect.left() - width - offset
                    if x < avail.left():
                        x = avail.left() + max(8, (avail.width() - width) // 2)
                    y = min(max(y, avail.top() + 8), avail.bottom() - height - 8)
                window.move(x, y)
                return
        except RuntimeError:
            pass

    x = avail.left() + max(8, (avail.width() - width) // 2)
    y = avail.top() + max(8, (avail.height() - height) // 2)
    window.move(x, y)


def open_tool_window(
    key: str,
    factory: Callable[[], Any],
    owner=None,
    offset: int = 24,
):
    """
    打开（或复用）一个非模态工具窗口。
    :param key: 唯一标识，例如 "settings" / "theme" / "wallpaper"
    :param factory: 真正创建窗口的可调用对象；只有需要新建时才调用
    :param owner: 用于定位的参照窗口（通常是主窗口或上一级设置窗口）
    """
    window = _windows.get(key)
    if window is not None:
        try:
            if not window.isVisible():
                window.show()
                place_window(window, owner, offset)
            window.raise_()
            window.activateWindow()
            return window
        except RuntimeError:
            # 底层 C++ 对象已被销毁，重新创建
            _windows.pop(key, None)

    window = factory()
    try:
        window.setWindowModality(Qt.NonModal)
        if hasattr(window, "setModal"):
            window.setModal(False)
        window.setAttribute(Qt.WA_DeleteOnClose, False)
    except Exception:
        pass

    _windows[key] = window
    window.show()
    place_window(window, owner, offset)
    window.raise_()
    window.activateWindow()
    logger.info(f"工具窗口已打开：{key}")
    return window


def get_tool_window(key: str):
    return _windows.get(key)


def close_tool_window(key: str):
    window = _windows.pop(key, None)
    if window is not None:
        try:
            window.close()
        except RuntimeError:
            pass
