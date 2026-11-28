"""
ui/idle_autoclose.py
空闲自动关闭：给"提示/辅助类"小窗口附加"一段时间无操作就自动消失"的能力。

设计约束（来自实际使用场景：学校一体机）
1. **只对提示类窗口启用**。配置类窗口（课表编辑、外观设置等）绝不启用，
   避免用户填了一半被关掉。
2. 计时靠 **点击 / 按键 / 触摸 / 滚轮**，鼠标移动不算。一体机多数没有鼠标，
   且鼠标一扫而过不应该续命。
3. 任何一次操作都把计时器归零，从"最后一次操作"重新计时。
4. 支持 guard 回调：返回 False 时暂缓关闭（例如用户正在别的子窗口里操作）。

用法：
    from ui.idle_autoclose import IdleAutoClose
    IdleAutoClose(dialog, 15)                       # 15 秒无操作自动关
    IdleAutoClose(window, 45, guard=can_close_now)  # 有条件地关
"""
from PyQt5.QtCore import QEvent, QObject, QTimer
from PyQt5.QtWidgets import QApplication

# 视为"用户有操作"的事件类型
_ACTIVITY_EVENTS = {
    QEvent.MouseButtonPress,
    QEvent.MouseButtonDblClick,
    QEvent.KeyPress,
    QEvent.Wheel,
}
# 触摸屏：Qt 通常会合成鼠标事件，但不同版本/平台行为不一致，显式监听更稳
_TOUCH_BEGIN = getattr(QEvent, "TouchBegin", None)
if _TOUCH_BEGIN is not None:
    _ACTIVITY_EVENTS.add(_TOUCH_BEGIN)


class IdleAutoClose(QObject):
    """在 seconds 秒内没有任何点击/按键/触摸后，自动关闭 target。"""

    def __init__(self, target, seconds, guard=None):
        super().__init__(target)
        self._target = target
        self._seconds = max(1, int(seconds))
        self._guard = guard
        self._app = QApplication.instance()
        self._installed = False

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._on_timeout)

        if self._app is not None:
            self._app.installEventFilter(self)

        # 窗口正常关闭（确认/取消）时，及时卸载事件过滤器
        finished = getattr(target, "finished", None)
        if finished is not None:
            try:
                finished.connect(self._on_finished)
            except Exception:
                pass

        self.start()

    def start(self):
        """开始（或重新开始）一轮计时；窗口重新显示时调用。"""
        try:
            if self._app is not None and not self._installed:
                self._app.installEventFilter(self)
                self._installed = True
            self._timer.start(self._seconds * 1000)
        except Exception:
            pass

    # ---------- 事件过滤 ----------
    def eventFilter(self, obj, event):
        try:
            if event.type() in _ACTIVITY_EVENTS and self._timer.isActive():
                # 任何操作都归零，重新开始计时
                self._timer.start(self._seconds * 1000)
        except Exception:
            pass
        return False

    # ---------- 超时 ----------
    def _on_timeout(self):
        try:
            if self._guard is not None and not self._guard():
                # 条件不满足（例如用户正在课表编辑器里），延后一轮
                self._timer.start(self._seconds * 1000)
                return
            self.stop()
            if hasattr(self._target, "reject"):
                self._target.reject()      # 等价于用户点了"取消"
            else:
                self._target.close()
        except Exception:
            pass

    def _on_finished(self, *args):
        self.stop()

    def stop(self):
        try:
            self._timer.stop()
            if self._app is not None and self._installed:
                self._app.removeEventFilter(self)
                self._installed = False
        except Exception:
            pass
