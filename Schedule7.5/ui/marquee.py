"""
ui/marquee.py - 横向滚动字幕控件（8.0 新增）

用途：晚自习横版主窗口中间那条"当天作业"字幕。
- 文字比控件窄时静止居中显示（例如"今天还没配置作业"提示）；
- 文字比控件宽时从右向左循环滚动，首尾相接不留空档；
- 字号（pt）与滚动速度（像素/秒）都可以在「设置 → 横版窗口设置」里调；
- 鼠标移上去暂停滚动，方便看清；点击发出 clicked 信号。
"""
from PyQt5.QtCore import Qt, QTimer, pyqtSignal
from PyQt5.QtGui import QColor, QFont, QFontMetrics, QPainter
from PyQt5.QtWidgets import QWidget


class MarqueeLabel(QWidget):
    """无缝循环滚动的单行文字控件。"""

    clicked = pyqtSignal()

    def __init__(self, text: str = "", font_size: int = 28, speed: float = 70.0,
                 color: str = "#FFFFFF", parent=None):
        super().__init__(parent)
        self._text = text or ""
        self._font_size = max(8, int(font_size))
        self._speed = max(0.0, float(speed))
        self._color = color
        self._placeholder_color = "#FFD27F"
        self._is_placeholder = False
        self._offset = 0.0
        self._gap = 110          # 循环时两段文字之间的空隙（像素）
        self._paused = False     # 鼠标悬停暂停
        self._interval_ms = 30

        self._font = QFont("SimHei", self._font_size, QFont.Bold)
        self.setCursor(Qt.PointingHandCursor)
        self.setMinimumHeight(self._font_size + 8)
        self.setAttribute(Qt.WA_TranslucentBackground, True)

        self._timer = QTimer(self)
        self._timer.setInterval(self._interval_ms)
        self._timer.timeout.connect(self._on_tick)

    # ---------------- 对外接口 ----------------
    def set_text(self, text: str, placeholder: bool = False):
        text = text or ""
        if text == self._text and placeholder == self._is_placeholder:
            return
        self._text = text
        self._is_placeholder = bool(placeholder)
        self._offset = 0.0
        self._sync_timer()
        self.update()

    def set_style(self, font_size: int = None, speed: float = None, color: str = None):
        changed = False
        if font_size is not None and int(font_size) != self._font_size:
            self._font_size = max(8, int(font_size))
            self._font = QFont("SimHei", self._font_size, QFont.Bold)
            changed = True
        if speed is not None and float(speed) != self._speed:
            self._speed = max(0.0, float(speed))
            changed = True
        if color and color != self._color:
            self._color = color
            changed = True
        if changed:
            self._offset = 0.0
            self._sync_timer()
            self.update()

    def text(self) -> str:
        return self._text

    # ---------------- 内部 ----------------
    def _text_width(self) -> int:
        return QFontMetrics(self._font).horizontalAdvance(self._text)

    def _needs_scroll(self) -> bool:
        return self._speed > 0 and self._text_width() > max(10, self.width() - 8)

    def _sync_timer(self):
        should_run = self._needs_scroll() and self.isVisible()
        if should_run and not self._timer.isActive():
            self._timer.start()
        elif not should_run and self._timer.isActive():
            self._timer.stop()
            self._offset = 0.0

    def _on_tick(self):
        if self._paused or not self._needs_scroll():
            return
        step = self._speed * self._interval_ms / 1000.0
        self._offset -= step
        cycle = self._text_width() + self._gap
        if cycle > 0 and self._offset <= -cycle:
            self._offset += cycle
        self.update()

    # ---------------- 事件 ----------------
    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._sync_timer()

    def showEvent(self, event):
        super().showEvent(event)
        self._sync_timer()

    def hideEvent(self, event):
        super().hideEvent(event)
        self._timer.stop()

    def enterEvent(self, event):
        self._paused = True
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._paused = False
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.clicked.emit()
            event.accept()
            return
        super().mousePressEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setRenderHint(QPainter.TextAntialiasing, True)
        painter.setFont(self._font)
        painter.setPen(QColor(self._placeholder_color if self._is_placeholder else self._color))

        if not self._text:
            return

        if not self._needs_scroll():
            painter.drawText(self.rect(), Qt.AlignVCenter | Qt.AlignHCenter, self._text)
            return

        fm = painter.fontMetrics()
        y = (self.height() - fm.height()) // 2 + fm.ascent()
        width = fm.horizontalAdvance(self._text)
        x = int(self._offset)
        painter.drawText(x, int(y), self._text)
        painter.drawText(x + width + self._gap, int(y), self._text)
