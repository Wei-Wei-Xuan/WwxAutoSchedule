"""
ui/progress_line.py - 横条顶部的一根细进度线（8.0 新增）

需求：横版课表上方只要一条"像边框一样"的极细进度条（1~2 像素），
从教室屏幕看过去能看出走到哪就够了，不占额外高度。

用法：
    line = ProgressLine(parent=central_widget)
    line.setGeometry(12, 2, width - 24, 2)
    line.set_value(0.0 ~ 1.0)
"""
from PyQt5.QtCore import Qt
from PyQt5.QtGui import QColor, QPainter
from PyQt5.QtWidgets import QWidget


class ProgressLine(QWidget):
    """2 像素高的圆角进度线（轨道 + 已走过的部分）。"""

    def __init__(self, parent=None, thickness: int = 2,
                 track_color: QColor = None, fill_color: QColor = None):
        super().__init__(parent)
        self._thickness = max(1, int(thickness))
        self._value = 0.0
        self._track_color = track_color or QColor(255, 255, 255, 60)
        self._fill_color = fill_color or QColor(232, 243, 255, 200)
        # 不抢鼠标事件：横条本身要能点按钮
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setFixedHeight(self._thickness)

    def set_value(self, value: float):
        value = min(1.0, max(0.0, float(value or 0.0)))
        if abs(value - self._value) < 0.001:
            return
        self._value = value
        self.update()

    def value(self) -> float:
        return self._value

    def set_colors(self, track: QColor = None, fill: QColor = None):
        if track is not None:
            self._track_color = track
        if fill is not None:
            self._fill_color = fill
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setPen(Qt.NoPen)

        radius = self._thickness / 2.0
        rect = self.rect()
        painter.setBrush(self._track_color)
        painter.drawRoundedRect(rect, radius, radius)

        fill_width = int(rect.width() * self._value)
        if fill_width > 0:
            painter.setBrush(self._fill_color)
            painter.drawRoundedRect(0, 0, fill_width, rect.height(), radius, radius)
