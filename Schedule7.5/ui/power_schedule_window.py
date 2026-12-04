"""
ui/power_schedule_window.py
自动开关机可视化设置窗口（最终优化版）
- 窗口大小自适应屏幕
- 完全独立，不阻塞其他窗口
- 保存立即生效（调度器自动重载）
【7.5 修改】保存配置后调用 PowerScheduler.reload_config() 立即生效
增加日志记录
"""
import sys
import os
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from typing import List, Dict, Tuple, Optional
from datetime import datetime

from PyQt5.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QWidget, QCheckBox, QComboBox, QListWidget, QListWidgetItem,
    QMessageBox, QApplication, QScrollArea, QTimeEdit, QFormLayout,
    QDialogButtonBox, QToolTip, QMenu, QDesktopWidget, QScroller
)
from PyQt5.QtCore import Qt, QRect, QPoint, QPointF, QRectF, QLineF, QEvent, QTime, QTimer, pyqtSignal
from PyQt5.QtGui import (
    QPainter, QColor, QPen, QBrush, QFont, QLinearGradient,
    QPainterPath, QMouseEvent
)

from ui.base_window import BaseWindow
from core.config_manager import ConfigManager
from utils.logger import get_logger

logger = get_logger(__name__)


class TimeLineWidget(QWidget):
    segmentsChanged = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(150)
        self.setMouseTracking(True)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self._show_context_menu)

        self.segments: List[Dict] = []
        self.dragging_idx = -1
        self.drag_type = None
        self.drag_start_mouse_x = 0
        self.drag_original_start = 0
        self.drag_original_end = 0

        self.margin_left = 50
        self.margin_right = 50
        self.track_y = 30
        self.track_height = 40

        self.colors = {
            'track_bg': QColor(245, 245, 250),
            'track_border': QColor(200, 200, 210),
            'boot': QColor(46, 204, 113),
            'boot_light': QColor(46, 204, 113, 180),
            'shutdown': QColor(231, 76, 60),
            'shutdown_light': QColor(231, 76, 60, 180),
            'text': QColor(80, 80, 90),
            'now_line': QColor(255, 80, 80, 200),
            'handle': QColor(255, 255, 255, 200),
        }

        self.now_minutes = 0
        self.update_now_time()
        self.status_text = "就绪"

    def update_now_time(self):
        now = datetime.now()
        self.now_minutes = now.hour * 60 + now.minute

    def set_segments(self, segments: List[Dict]):
        cleaned = []
        for seg in segments or []:
            try:
                start = int(seg.get("start", 0))
                end = int(seg.get("end", 0))
            except (TypeError, ValueError):
                continue
            if start >= end:
                continue
            cleaned.append({"start": start, "end": end, "state": 1})
        self.segments = sorted(cleaned, key=lambda x: x['start'])
        self.update()
        self.segmentsChanged.emit()

    def get_segments(self) -> List[Dict]:
        return self.segments[:]

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)

        try:
            w = self.width()
            h = self.height()
            total_width = w - self.margin_left - self.margin_right
            self.total_width = total_width
            self.track_y = 30
            self.track_height = 40

            track_rect = QRectF(self.margin_left, self.track_y, total_width, self.track_height)
            path = QPainterPath()
            path.addRoundedRect(track_rect, 8, 8)
            painter.fillPath(path, QBrush(self.colors['track_bg']))
            painter.setPen(QPen(self.colors['track_border'], 1))
            painter.drawPath(path)

            for seg in self.segments:
                start = seg['start']
                end = seg['end']
                state = seg['state']
                x1 = self.margin_left + (start / 1440) * total_width
                x2 = self.margin_left + (end / 1440) * total_width
                rect = QRectF(x1, self.track_y, x2 - x1, self.track_height)
                path2 = QPainterPath()
                path2.addRoundedRect(rect, 4, 4)
                # 【7.5】state=0 开机(绿色)，state=1 关机(红色)
                color = self.colors['boot'] if state == 0 else self.colors['shutdown']
                painter.fillPath(path2, QBrush(color))
                grad = QLinearGradient(rect.topLeft(), rect.bottomLeft())
                grad.setColorAt(0, QColor(255,255,255,50))
                grad.setColorAt(1, QColor(0,0,0,20))
                painter.fillPath(path2, QBrush(grad))

            painter.setPen(QPen(self.colors['text'], 1))
            font = painter.font()
            font.setPointSize(8)
            painter.setFont(font)
            for hour in range(0, 25):
                x = self.margin_left + (hour / 24) * total_width
                painter.drawLine(QLineF(x, self.track_y + self.track_height, x, self.track_y + self.track_height + 6))
                if hour % 2 == 0:
                    painter.drawText(QRectF(x-15, self.track_y + self.track_height + 10, 30, 15),
                                    Qt.AlignCenter, f"{hour:02d}")

            x_now = self.margin_left + (self.now_minutes / 1440) * total_width
            painter.setPen(QPen(self.colors['now_line'], 2))
            painter.drawLine(QLineF(x_now, self.track_y-5, x_now, self.track_y + self.track_height + 5))
            painter.setBrush(QBrush(self.colors['now_line']))
            painter.setPen(Qt.NoPen)
            painter.drawEllipse(QPointF(x_now, self.track_y-5), 4, 4)

            if self.dragging_idx != -1 and self.drag_type:
                seg = self.segments[self.dragging_idx]
                x1 = self.margin_left + (seg['start'] / 1440) * total_width
                x2 = self.margin_left + (seg['end'] / 1440) * total_width
                painter.setPen(QPen(QColor(255, 200, 0, 200), 2, Qt.DashLine))
                painter.drawRect(QRectF(x1, self.track_y, x2-x1, self.track_height))
        finally:
            painter.end()

    def mousePressEvent(self, event: QMouseEvent):
        if event.button() == Qt.LeftButton:
            pos = event.pos()
            seg_idx, boundary = self._hit_test_boundary(pos)
            if seg_idx != -1:
                self.dragging_idx = seg_idx
                self.drag_type = boundary
                self.drag_start_mouse_x = pos.x()
                seg = self.segments[seg_idx]
                self.drag_original_start = seg['start']
                self.drag_original_end = seg['end']
                self.setCursor(Qt.SizeHorCursor)
                self._show_tip_at(pos, f"{self._format_minutes(seg['start'])} - {self._format_minutes(seg['end'])}")
                return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent):
        if self.dragging_idx != -1 and self.drag_type:
            dx = event.pos().x() - self.drag_start_mouse_x
            delta_min = round((dx / self.total_width) * 1440)
            seg = self.segments[self.dragging_idx]
            new_start = self.drag_original_start
            new_end = self.drag_original_end
            if self.drag_type == 'left':
                new_start = max(0, min(self.drag_original_start + delta_min, new_end - 5))
            else:
                new_end = min(1440, max(self.drag_original_end + delta_min, new_start + 5))
            if not self._would_overlap(self.dragging_idx, new_start, new_end):
                seg['start'] = new_start
                seg['end'] = new_end
                self.update()
                self._show_tip_at(event.pos(), f"{self._format_minutes(new_start)} - {self._format_minutes(new_end)}")
                self.status_text = f"调整中: {self._format_minutes(new_start)} - {self._format_minutes(new_end)}"
            else:
                self.status_text = "⚠️ 重叠，调整无效"
                QToolTip.showText(event.globalPos(), "与现有时段重叠", self)
        else:
            pos = event.pos()
            idx, _ = self._hit_test_boundary(pos)
            if idx != -1:
                self.setCursor(Qt.SizeHorCursor)
                seg = self.segments[idx]
                QToolTip.showText(event.globalPos(), f"拖拽调整: {self._format_minutes(seg['start'])} - {self._format_minutes(seg['end'])}", self)
                self.status_text = f"悬停时段: {self._format_minutes(seg['start'])} - {self._format_minutes(seg['end'])}"
            else:
                self.setCursor(Qt.ArrowCursor)
                QToolTip.hideText()
                self.status_text = "就绪"
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent):
        if event.button() == Qt.LeftButton and self.dragging_idx != -1:
            self.dragging_idx = -1
            self.drag_type = None
            self.setCursor(Qt.ArrowCursor)
            QToolTip.hideText()
            self.update()
            self.status_text = "调整完成"
            self.segmentsChanged.emit()
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent):
        pos = event.pos()
        if self.margin_left <= pos.x() <= self.margin_left + self.total_width:
            if self.track_y <= pos.y() <= self.track_y + self.track_height:
                mins = (pos.x() - self.margin_left) / self.total_width * 1440
                mins = round(mins / 5) * 5
                mins = max(0, min(1440, mins))
                self._add_segment_dialog(mins)
        super().mouseDoubleClickEvent(event)

    def _show_context_menu(self, pos):
        menu = QMenu(self)
        add_action = menu.addAction("➕ 添加时段")
        seg_idx, _ = self._hit_test_boundary(pos)
        if seg_idx != -1:
            del_action = menu.addAction("🗑 删除当前时段")
        else:
            del_action = None
        menu.addSeparator()
        clear_action = menu.addAction("⚠️ 清空全部")

        action = menu.exec_(self.mapToGlobal(pos))
        if action == add_action:
            mins = (pos.x() - self.margin_left) / self.total_width * 1440
            mins = round(mins / 5) * 5
            mins = max(0, min(1440, mins))
            self._add_segment_dialog(mins)
        elif del_action and action == del_action:
            if seg_idx != -1:
                seg = self.segments[seg_idx]
                reply = QMessageBox.question(self, "确认删除",
                                             f"确定要删除时段 {self._format_minutes(seg['start'])} - {self._format_minutes(seg['end'])} 吗？",
                                             QMessageBox.Yes | QMessageBox.No)
                if reply == QMessageBox.Yes:
                    self.segments.pop(seg_idx)
                    self.update()
                    self.segmentsChanged.emit()
        elif action == clear_action:
            if self.segments:
                reply = QMessageBox.question(self, "确认清空",
                                             "确定要清空所有时段吗？此操作不可撤销！",
                                             QMessageBox.Yes | QMessageBox.No)
                if reply == QMessageBox.Yes:
                    self.clear_all()

    def _hit_test_boundary(self, pos: QPoint) -> Tuple[int, Optional[str]]:
        for i, seg in enumerate(self.segments):
            x1 = self.margin_left + (seg['start'] / 1440) * self.total_width
            x2 = self.margin_left + (seg['end'] / 1440) * self.total_width
            if abs(pos.x() - x1) < 8 and self.track_y <= pos.y() <= self.track_y + self.track_height:
                return i, 'left'
            if abs(pos.x() - x2) < 8 and self.track_y <= pos.y() <= self.track_y + self.track_height:
                return i, 'right'
        if self.margin_left <= pos.x() <= self.margin_left + self.total_width:
            if self.track_y <= pos.y() <= self.track_y + self.track_height:
                return -1, None
        return -1, None

    def _would_overlap(self, idx: int, new_start: int, new_end: int) -> bool:
        for i, seg in enumerate(self.segments):
            if i == idx:
                continue
            if max(seg['start'], new_start) < min(seg['end'], new_end):
                return True
        return False

    def _format_minutes(self, mins: int) -> str:
        h = mins // 60
        m = mins % 60
        return f"{h:02d}:{m:02d}"

    def _show_tip_at(self, pos: QPoint, text: str):
        global_pos = self.mapToGlobal(pos)
        QToolTip.showText(global_pos + QPoint(10, -20), text, self)

    def _add_segment_dialog(self, default_start_min: int):
        try:
            dialog = QDialog(self)
            dialog.setWindowTitle("添加关机时段")
            dialog.setMinimumSize(460, 260)
            dialog.setStyleSheet("""
                QDialog { background-color: #f5f7fa; }
                QLabel { font-size: 16px; color: #2c3e50; }
                QTimeEdit {
                    font-size: 18px; padding: 8px; border: 1px solid #bcc3cd;
                    border-radius: 8px; min-height: 42px; background: white;
                }
                QPushButton {
                    font-size: 16px; padding: 10px 22px; border-radius: 8px;
                    background: #4a90d9; color: white; border: none;
                }
                QPushButton:hover { background: #357abd; }
            """)
            layout = QFormLayout(dialog)
            layout.setSpacing(16)
            layout.setContentsMargins(24, 22, 24, 22)

            start_edit = QTimeEdit()
            start_edit.setDisplayFormat("HH:mm")
            start_edit.setTime(QTime(default_start_min // 60, default_start_min % 60))
            start_edit.setWrapping(False)
            start_edit.setKeyboardTracking(True)

            end_edit = QTimeEdit()
            end_edit.setDisplayFormat("HH:mm")
            default_end_min = min(1440, default_start_min + 60)
            end_edit.setTime(QTime(default_end_min // 60, default_end_min % 60))
            end_edit.setWrapping(False)
            end_edit.setKeyboardTracking(True)

            layout.addRow("关机开始：", start_edit)
            layout.addRow("关机结束：", end_edit)
            note = QLabel("到开始时间会弹窗提醒，可立即关机、推迟或取消。")
            note.setWordWrap(True)
            note.setStyleSheet("color:#7f8c8d;font-size:12px;")
            layout.addRow(note)

            buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
            buttons.accepted.connect(dialog.accept)
            buttons.rejected.connect(dialog.reject)
            layout.addRow(buttons)

            if dialog.exec_() == QDialog.Accepted:
                start = start_edit.time().hour() * 60 + start_edit.time().minute()
                end = end_edit.time().hour() * 60 + end_edit.time().minute()
                if start >= end:
                    QMessageBox.warning(self, "错误", "结束时间必须大于开始时间")
                    return
                if self._would_overlap(-1, start, end):
                    QMessageBox.warning(self, "冲突", "该时段与已有时段重叠，请调整时间范围")
                    return
                self._add_segment_merge({'start': start, 'end': end, 'state': 1})
                self.segmentsChanged.emit()
                logger.info(f"添加关机时段：{self._format_minutes(start)} - {self._format_minutes(end)}")
        except Exception as e:
            logger.error(f"添加时段对话框失败: {e}", exc_info=True)

    def _add_segment_merge(self, new_seg: Dict):
        new_seg["state"] = 1  # 7.8 起只允许关机时段
        self.segments.append(new_seg)
        self.segments.sort(key=lambda x: x['start'])
        merged = []
        for seg in self.segments:
            if not merged:
                merged.append(seg)
            else:
                last = merged[-1]
                if seg['state'] == last['state'] and seg['start'] <= last['end']:
                    last['end'] = max(last['end'], seg['end'])
                else:
                    merged.append(seg)
        self.segments = merged
        self.update()
        self.status_text = f"已添加时段: {self._format_minutes(new_seg['start'])} - {self._format_minutes(new_seg['end'])}"

    def add_segment(self, start: int, end: int, state: int = 1):
        if self._would_overlap(-1, start, end):
            return False
        self._add_segment_merge({'start': start, 'end': end, 'state': 1})
        self.segmentsChanged.emit()
        return True

    def clear_all(self):
        self.segments = []
        self.update()
        self.status_text = "已清空所有时段"
        self.segmentsChanged.emit()
        logger.info("清空所有时段")


class PowerScheduleWindow(QDialog, BaseWindow):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.logger = logger
        self.setModal(False)
        self.setWindowFlags(Qt.Window | Qt.FramelessWindowHint)

        self.config_mgr = ConfigManager()
        self.load_config()

        self.setWindowTitle("自动关机设置")
        screen = QDesktopWidget().availableGeometry()
        win_width = int(screen.width() * 0.56)
        win_height = int(screen.height() * 0.70)
        win_width = max(820, win_width)
        win_height = max(620, win_height)
        self.resize(win_width, win_height)
        self.setMinimumSize(760, 560)

        self._init_ui()
        self._load_to_ui()
        self.init_window_drag(self.title_bar)
        self.time_widget.segmentsChanged.connect(self._refresh_list)
        logger.info("电源调度设置窗口已打开")

    def _init_ui(self):
        self.title_bar = self.setup_custom_title_bar("⚙ 自动关机设置", show_minimize=True)
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.addWidget(self.title_bar)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.NoFrame)
        content = QWidget()
        content_layout = QVBoxLayout(content)
        content_layout.setSpacing(20)
        content_layout.setContentsMargins(20, 20, 20, 20)

        title_label = QLabel("⏰ 自动关机调度")
        title_label.setStyleSheet("font-size: 20px; font-weight: bold; color: #2c3e50;")
        content_layout.addWidget(title_label)

        hint_label = QLabel(
            "只配置关机时间：到了时段先弹窗询问，可选择立即关机 / 推迟 / 取消。\n"
            "自动开机已移除（一体机底层限制太多，且容易失败）。"
        )
        hint_label.setWordWrap(True)
        hint_label.setStyleSheet("color: #7f8c8d; font-size: 12px;")
        content_layout.addWidget(hint_label)

        top_row = QHBoxLayout()
        self.enable_check = QCheckBox("启用自动关机")
        self.enable_check.setStyleSheet("font-size: 16px;")
        top_row.addWidget(self.enable_check)
        top_row.addStretch()
        content_layout.addLayout(top_row)

        self.time_widget = TimeLineWidget()
        content_layout.addWidget(self.time_widget)

        self.status_label = QLabel("就绪")
        self.status_label.setStyleSheet("color: #7f8c8d; font-size: 12px; padding: 4px;")
        self.status_label.setAlignment(Qt.AlignCenter)
        content_layout.addWidget(self.status_label)

        btn_row = QHBoxLayout()
        self.btn_add = QPushButton("➕ 添加关机时段")
        self.btn_add.setMinimumHeight(46)
        self.btn_add.clicked.connect(self._add_segment_via_dialog)
        self.btn_delete = QPushButton("🗑 删除选中时段")
        self.btn_delete.setMinimumHeight(46)
        self.btn_delete.clicked.connect(self._delete_selected)
        self.btn_clear = QPushButton("⚠️ 清空全部")
        self.btn_clear.setMinimumHeight(46)
        self.btn_clear.clicked.connect(self._clear_all)
        for b in (self.btn_add, self.btn_delete, self.btn_clear):
            b.setStyleSheet(
                "QPushButton{background:#4A90D9;color:white;border:none;border-radius:8px;"
                "padding:10px 18px;font-size:15px;font-weight:bold;}"
                "QPushButton:hover{background:#357ABD;}"
            )
        btn_row.addWidget(self.btn_add)
        btn_row.addWidget(self.btn_delete)
        btn_row.addWidget(self.btn_clear)
        btn_row.addStretch()
        content_layout.addLayout(btn_row)

        list_label = QLabel("当前关机时段（双击或右键删除）：")
        list_label.setStyleSheet("font-weight: bold; font-size: 14px;")
        content_layout.addWidget(list_label)
        self.list_widget = QListWidget()
        self.list_widget.setMinimumHeight(160)
        self.list_widget.setStyleSheet("QListWidget{font-size:15px;}")
        self.list_widget.setContextMenuPolicy(Qt.CustomContextMenu)
        self.list_widget.customContextMenuRequested.connect(self._show_context_menu)
        self.list_widget.itemDoubleClicked.connect(self._delete_item)
        content_layout.addWidget(self.list_widget)

        bottom_row = QHBoxLayout()
        self.save_btn = QPushButton("保存")
        self.save_btn.setMinimumHeight(46)
        self.save_btn.setStyleSheet(
            "background-color:#27ae60;color:white;border:none;border-radius:8px;"
            "padding:10px 30px;font-size:15px;font-weight:bold;"
        )
        self.save_btn.clicked.connect(self._save_and_close)
        self.cancel_btn = QPushButton("取消")
        self.cancel_btn.setMinimumHeight(46)
        self.cancel_btn.setStyleSheet(
            "background-color:#95A5A6;color:white;border:none;border-radius:8px;"
            "padding:10px 24px;font-size:15px;"
        )
        self.cancel_btn.clicked.connect(self.close)
        bottom_row.addStretch()
        bottom_row.addWidget(self.save_btn)
        bottom_row.addWidget(self.cancel_btn)
        content_layout.addLayout(bottom_row)

        scroll.setWidget(content)
        try:
            QScroller.grabGesture(scroll.viewport(), QScroller.LeftMouseButtonGesture)
            QScroller.grabGesture(scroll.viewport(), QScroller.TouchGesture)
        except Exception:
            pass
        main_layout.addWidget(scroll)

        self.timer = QTimer(self)
        self.timer.timeout.connect(self._update_status)
        self.timer.start(200)

    def _update_status(self):
        if hasattr(self, 'time_widget'):
            self.status_label.setText(self.time_widget.status_text)

    def load_config(self):
        self.config = self.config_mgr.get("power_schedule", {})
        if not self.config:
            self.config = {
                "enabled": False,
                "wake_method": 0,
                "segments": []
            }

    def _load_to_ui(self):
        self.enable_check.setChecked(self.config.get("enabled", False))
        # 兼容旧配置：以前还有"开机"时段（state=0），7.8 起只保留关机时段
        segments = [
            s for s in (self.config.get("segments", []) or [])
            if int(s.get("state", 1)) == 1
        ]
        self.time_widget.set_segments(segments)
        self._refresh_list()

    def _refresh_list(self):
        self.list_widget.clear()
        for idx, seg in enumerate(self.time_widget.get_segments()):
            start_h = seg['start'] // 60
            start_m = seg['start'] % 60
            end_h = seg['end'] // 60
            end_m = seg['end'] % 60
            text = f"{start_h:02d}:{start_m:02d} - {end_h:02d}:{end_m:02d}  关机"
            item = QListWidgetItem(text)
            item.setData(Qt.UserRole, idx)
            self.list_widget.addItem(item)
        self.list_widget.clearSelection()

    def _add_segment_via_dialog(self):
        self.time_widget._add_segment_dialog(8*60)

    def _delete_selected(self):
        current_row = self.list_widget.currentRow()
        if current_row < 0:
            QMessageBox.information(self, "提示", "请先在列表中选中要删除的时段")
            return
        self._delete_item(self.list_widget.item(current_row))

    def _delete_item(self, item):
        idx = item.data(Qt.UserRole)
        if idx is not None:
            segments = self.time_widget.get_segments()
            if 0 <= idx < len(segments):
                seg = segments[idx]
                reply = QMessageBox.question(self, "确认删除",
                                             f"确定要删除时段 {self._format_segment(seg)} 吗？",
                                             QMessageBox.Yes | QMessageBox.No)
                if reply == QMessageBox.Yes:
                    segments.pop(idx)
                    self.time_widget.set_segments(segments)
                    logger.info(f"删除时段：{self._format_segment(seg)}")

    def _format_segment(self, seg):
        start_h = seg['start'] // 60
        start_m = seg['start'] % 60
        end_h = seg['end'] // 60
        end_m = seg['end'] % 60
        return f"{start_h:02d}:{start_m:02d} - {end_h:02d}:{end_m:02d} 关机"

    def _show_context_menu(self, pos):
        item = self.list_widget.itemAt(pos)
        if item:
            menu = QMenu(self)
            delete_action = menu.addAction("删除")
            delete_action.triggered.connect(lambda: self._delete_item(item))
            menu.exec_(self.list_widget.mapToGlobal(pos))

    def _clear_all(self):
        if not self.time_widget.get_segments():
            return
        reply = QMessageBox.question(self, "确认清空",
                                     "确定要清空所有时段吗？此操作不可撤销！",
                                     QMessageBox.Yes | QMessageBox.No)
        if reply == QMessageBox.Yes:
            self.time_widget.clear_all()

    # ========== 【7.5 修改】保存配置后立即生效 ==========
    def _save_and_close(self):
        try:
            segments = self.time_widget.get_segments()
            config_data = {
                "enabled": self.enable_check.isChecked(),
                "wake_method": 0,
                "segments": segments
            }
            self.config_mgr.update({"power_schedule": config_data})

            # 【7.5 新增】立即通知调度器重新加载配置
            from core.power_scheduler import PowerScheduler
            scheduler = PowerScheduler()
            scheduler.reload_config()

            logger.info(f"电源调度配置已保存：{len(segments)} 个时段，启用={config_data['enabled']}")
            QMessageBox.information(self, "成功",
                "自动关机设置已保存！\n"
                "调度器已立即加载新配置。")
            self.close()
        except Exception as e:
            logger.error(f"保存电源调度配置失败: {e}", exc_info=True)
            QMessageBox.critical(self, "错误", f"保存失败：{e}")


if __name__ == "__main__":
    app = QApplication(sys.argv)
    win = PowerScheduleWindow()
    win.show()
    sys.exit(app.exec_())