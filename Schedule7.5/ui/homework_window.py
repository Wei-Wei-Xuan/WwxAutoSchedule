"""
ui/homework_window.py - 晚自习 / 当日作业窗口（7.8 新增）

功能：
  * 顶部横向显示次日课程
  * 下方显示当日作业，按科目分组，可添加/编辑/删除
  * 常用语（各学科通用）保存在 %APPDATA%\\WwxAutoSchedule\\homework.json
  * 主窗口点击"已过课程"时直接定位到该科目的作业编辑

窗口是独立、非模态、非置顶的普通工具窗口。
"""
import os
from datetime import date, datetime

from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtGui import QFont, QTextCursor
from PyQt5.QtWidgets import (
    QAbstractItemView, QApplication, QComboBox, QDialog, QFrame,
    QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QMessageBox, QPushButton, QScrollArea,
    QSizePolicy, QTextEdit, QVBoxLayout, QWidget,
)

from core.config_manager import ConfigManager
from core.homework_store import HomeworkStore
from core.schedule_manager import ScheduleManager
from ui.base_window import BaseWindow
from ui import window_registry
from utils.logger import get_logger

logger = get_logger(__name__)

WEEKDAYS = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]


def _courses_for_date(schedule_data, target_date: date):
    """返回某天的课程列表（去掉 上午/下午/空），按课表顺序。"""
    weekday = target_date.isocalendar()[2]
    is_even = ScheduleManager.calc_is_even_week(schedule_data, target_date)
    key = "class_dir_even" if is_even else "class_dir"
    day_list = (schedule_data.get(key) or {}).get(str(weekday)) or []
    if not day_list and is_even:
        day_list = (schedule_data.get("class_dir") or {}).get(str(weekday)) or []
    return [c for c in day_list if c and c not in ("上午", "下午")]


def _today_courses(schedule_data):
    return _courses_for_date(schedule_data, date.today())


class HomeworkEditDialog(QDialog):
    """添加/编辑某个科目的作业；支持常用语与 _ 占位符。"""

    def __init__(self, store: HomeworkStore, subject: str, subjects: list,
                 existing_text: str = "", parent=None):
        super().__init__(parent)
        self.store = store
        self.setWindowTitle("配置作业")
        self.setModal(True)
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Dialog)
        self.setMinimumSize(620, 520)
        self.setStyleSheet("""
            QDialog { background: #F5F7FA; border-radius: 10px; }
            QLabel { color: #2C3E50; font-size: 14px; }
            QComboBox, QLineEdit, QTextEdit {
                background: white; border: 1px solid #BCC3CD; border-radius: 6px;
                padding: 8px; font-size: 15px;
            }
            QTextEdit { min-height: 130px; }
            QPushButton {
                background: #4A90D9; color: white; border: none; border-radius: 6px;
                padding: 10px 18px; font-size: 14px; font-weight: bold;
            }
            QPushButton:hover { background: #357ABD; }
            QPushButton#secondary { background: #E8EDF2; color: #2C3E50; }
            QPushButton#secondary:hover { background: #D5DDE5; }
        """)

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)

        title = QLabel("📝 配置作业")
        title.setStyleSheet("font-size: 20px; font-weight: bold; color: #2C3E50;")
        root.addWidget(title)

        row = QHBoxLayout()
        row.addWidget(QLabel("科目："))
        self.subject_combo = QComboBox()
        self.subject_combo.setEditable(True)
        merged = list(dict.fromkeys([s for s in subjects if s] + [subject]))
        self.subject_combo.addItems(merged)
        if subject:
            self.subject_combo.setCurrentText(subject)
        self.subject_combo.setMinimumHeight(40)
        row.addWidget(self.subject_combo, stretch=1)
        root.addLayout(row)

        root.addWidget(QLabel("作业内容："))
        self.text_edit = QTextEdit()
        self.text_edit.setPlainText(existing_text or "")
        self.text_edit.setPlaceholderText("例如：小本 16 页 / 练习册 P32-35 / 背诵课文")
        root.addWidget(self.text_edit, stretch=1)

        phrase_label = QLabel("常用语（点击插入；带 _ 的会先问你填什么）：")
        phrase_label.setStyleSheet("color: #7F8C8D; font-size: 12px;")
        root.addWidget(phrase_label)

        self.phrase_scroll = QScrollArea()
        self.phrase_scroll.setWidgetResizable(True)
        self.phrase_scroll.setFixedHeight(92)
        self.phrase_scroll.setFrameShape(QScrollArea.NoFrame)
        self.phrase_box = QWidget()
        self.phrase_layout = QHBoxLayout(self.phrase_box)
        self.phrase_layout.setContentsMargins(0, 0, 0, 0)
        self.phrase_layout.setSpacing(6)
        self.phrase_scroll.setWidget(self.phrase_box)
        root.addWidget(self.phrase_scroll)
        self._refresh_phrases()

        bottom = QHBoxLayout()
        self.save_phrase_btn = QPushButton("💾 保存为常用语")
        self.save_phrase_btn.setObjectName("secondary")
        self.save_phrase_btn.clicked.connect(self._save_phrase)
        bottom.addWidget(self.save_phrase_btn)
        bottom.addStretch()
        cancel_btn = QPushButton("取消")
        cancel_btn.setObjectName("secondary")
        cancel_btn.clicked.connect(self.reject)
        bottom.addWidget(cancel_btn)
        ok_btn = QPushButton("✅ 保存")
        ok_btn.clicked.connect(self._accept)
        bottom.addWidget(ok_btn)
        root.addLayout(bottom)

    def _refresh_phrases(self):
        while self.phrase_layout.count():
            item = self.phrase_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        phrases = self.store.get_phrases()
        if not phrases:
            hint = QLabel("还没有常用语。先写一条作业，再点「保存为常用语」。")
            hint.setStyleSheet("color: #95A5A6; font-size: 12px;")
            self.phrase_layout.addWidget(hint)
        else:
            for phrase in phrases:
                btn = QPushButton(phrase)
                btn.setToolTip("点击插入到作业内容")
                btn.setStyleSheet(
                    "QPushButton{background:#EAF3FB;color:#2C3E50;border:1px solid #B9D7F0;"
                    "border-radius:14px;padding:6px 12px;font-size:13px;}"
                    "QPushButton:hover{background:#D6E9F8;}"
                )
                btn.clicked.connect(lambda checked=False, p=phrase: self._insert_phrase(p))
                self.phrase_layout.addWidget(btn)
        self.phrase_layout.addStretch()

    def _insert_phrase(self, phrase: str):
        text = phrase
        if self.store.has_placeholder(phrase):
            value, ok = QInputDialog.getText(
                self, "填写常用语", f"请填写「{phrase}」中 _ 的内容：", QLineEdit.Normal, ""
            )
            if not ok:
                return
            text = self.store.fill_placeholder(phrase, value.strip())
        current = self.text_edit.toPlainText().strip()
        if current:
            self.text_edit.setPlainText(current + "\n" + text)
        else:
            self.text_edit.setPlainText(text)
        self.text_edit.moveCursor(QTextCursor.End)

    def _save_phrase(self):
        text = self.text_edit.toPlainText().strip()
        if not text:
            QMessageBox.information(self, "提示", "先写一条作业内容，再保存为常用语。")
            return
        self.store.add_phrase(text, smart_number=True)
        self._refresh_phrases()
        QMessageBox.information(self, "已保存", "已保存为常用语（数字会替换成 _ 占位符）。")

    def _accept(self):
        subject = self.subject_combo.currentText().strip()
        text = self.text_edit.toPlainText().strip()
        if not subject or not text:
            QMessageBox.warning(self, "提示", "科目和作业内容都要填写。")
            return
        self.subject = subject
        self.text = text
        self.accept()

    def result_data(self):
        return getattr(self, "subject", ""), getattr(self, "text", "")


class HomeworkWindow(QDialog, BaseWindow):
    """晚自习窗口：次日课程 + 当日作业 + 常用语。"""

    def __init__(self, main_window=None, schedule_data=None, parent=None):
        super().__init__(None)
        self.main_window = main_window
        self.schedule_data = schedule_data or getattr(main_window, "schedule_data", {}) or {}
        self.store = HomeworkStore()
        self._focus_subject = None

        self.setModal(False)
        self.setWindowFlags(Qt.Window | Qt.FramelessWindowHint)
        self.setWindowTitle("晚自习 · 当日作业")

        screen = QApplication.primaryScreen()
        avail = screen.availableGeometry() if screen else None
        if avail is not None:
            w = max(900, min(1280, int(avail.width() * 0.72)))
            h = max(600, min(820, int(avail.height() * 0.78)))
        else:
            w, h = 1100, 700
        self.resize(w, h)

        self._init_ui()
        self._refresh_all()
        logger.info("晚自习/作业窗口已打开")

    # ================= UI =================
    def _init_ui(self):
        bg = self.theme_manager.get_background_color()
        fg = self.theme_manager.get_text_color()
        self.setStyleSheet(f"""
            QDialog {{ background-color: {bg}; }}
            QLabel {{ color: {fg}; font-family: SimSun; }}
            QPushButton {{ font-family: SimSun; }}
        """)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self.title_bar = self.setup_custom_title_bar("🌙 晚自习 · 当日作业", show_minimize=False)
        root.addWidget(self.title_bar)

        body = QVBoxLayout()
        body.setContentsMargins(18, 12, 18, 14)
        body.setSpacing(10)
        root.addLayout(body)

        # ---- 顶部：日期 + 晚自习时间 + 次日课程 ----
        top_card = QFrame()
        top_card.setStyleSheet(
            "QFrame { background: rgba(255,255,255,0.72); border-radius: 10px; }"
        )
        top_layout = QVBoxLayout(top_card)
        top_layout.setContentsMargins(16, 12, 16, 12)
        top_layout.setSpacing(6)

        self.date_label = QLabel("")
        self.date_label.setStyleSheet("font-size: 18px; font-weight: bold;")
        top_layout.addWidget(self.date_label)

        self.evening_label = QLabel("")
        self.evening_label.setStyleSheet("font-size: 12px; color: #7F8C8D;")
        top_layout.addWidget(self.evening_label)

        self.tomorrow_label = QLabel("")
        self.tomorrow_label.setWordWrap(True)
        self.tomorrow_label.setStyleSheet("font-size: 15px; padding-top: 4px;")
        top_layout.addWidget(self.tomorrow_label)
        body.addWidget(top_card)

        # ---- 中间：作业列表 ----
        mid_row = QHBoxLayout()
        mid_row.setSpacing(12)

        left_card = QFrame()
        left_card.setStyleSheet(
            "QFrame { background: rgba(255,255,255,0.72); border-radius: 10px; }"
        )
        left_layout = QVBoxLayout(left_card)
        left_layout.setContentsMargins(14, 12, 14, 12)
        left_layout.setSpacing(8)

        header = QHBoxLayout()
        title = QLabel("📚 今日作业")
        title.setStyleSheet("font-size: 17px; font-weight: bold;")
        header.addWidget(title)
        header.addStretch()
        self.add_btn = QPushButton("➕ 添加作业")
        self.add_btn.setStyleSheet(
            "QPushButton{background:#27AE60;color:white;border:none;border-radius:8px;"
            "padding:10px 18px;font-size:15px;font-weight:bold;}"
            "QPushButton:hover{background:#1E8449;}"
        )
        self.add_btn.clicked.connect(lambda: self._open_editor(""))
        header.addWidget(self.add_btn)
        left_layout.addLayout(header)

        self.homework_scroll = QScrollArea()
        self.homework_scroll.setWidgetResizable(True)
        self.homework_scroll.setFrameShape(QScrollArea.NoFrame)
        self.homework_box = QWidget()
        self.homework_layout = QVBoxLayout(self.homework_box)
        self.homework_layout.setContentsMargins(0, 0, 0, 0)
        self.homework_layout.setSpacing(8)
        self.homework_scroll.setWidget(self.homework_box)
        left_layout.addWidget(self.homework_scroll, stretch=1)

        mid_row.addWidget(left_card, stretch=3)

        # ---- 右侧：常用语 ----
        right_card = QFrame()
        right_card.setStyleSheet(
            "QFrame { background: rgba(255,255,255,0.72); border-radius: 10px; }"
        )
        right_layout = QVBoxLayout(right_card)
        right_layout.setContentsMargins(14, 12, 14, 12)
        right_layout.setSpacing(8)

        phrase_title = QLabel("💬 常用语（各科通用）")
        phrase_title.setStyleSheet("font-size: 16px; font-weight: bold;")
        right_layout.addWidget(phrase_title)
        phrase_hint = QLabel("点击即添加到某科作业；带 _ 的会先让你填数字。")
        phrase_hint.setWordWrap(True)
        phrase_hint.setStyleSheet("font-size: 12px; color: #7F8C8D;")
        right_layout.addWidget(phrase_hint)

        self.phrase_list = QListWidget()
        self.phrase_list.setStyleSheet(
            "QListWidget{border:1px solid #DCE1E8;border-radius:8px;background:white;"
            "font-size:14px;padding:4px;}"
            "QListWidget::item{padding:9px 8px;border-bottom:1px solid #EEF2F6;}"
            "QListWidget::item:selected{background:#D6EAF8;color:#1A3A5C;}"
        )
        self.phrase_list.itemDoubleClicked.connect(self._use_phrase_item)
        right_layout.addWidget(self.phrase_list, stretch=1)

        phrase_buttons = QHBoxLayout()
        self.add_phrase_btn = QPushButton("➕ 新增常用语")
        self.add_phrase_btn.clicked.connect(self._add_phrase)
        phrase_buttons.addWidget(self.add_phrase_btn)
        self.del_phrase_btn = QPushButton("删除")
        self.del_phrase_btn.setStyleSheet(
            "QPushButton{background:#ECF0F1;color:#7F8C8D;border:none;border-radius:6px;"
            "padding:8px 12px;}"
        )
        self.del_phrase_btn.clicked.connect(self._delete_phrase)
        phrase_buttons.addWidget(self.del_phrase_btn)
        right_layout.addLayout(phrase_buttons)

        mid_row.addWidget(right_card, stretch=2)
        body.addLayout(mid_row, stretch=1)

        bottom = QHBoxLayout()
        self.status_label = QLabel("")
        self.status_label.setStyleSheet("font-size: 12px; color: #7F8C8D;")
        bottom.addWidget(self.status_label, stretch=1)
        close_btn = QPushButton("关闭")
        close_btn.clicked.connect(self.close)
        bottom.addWidget(close_btn)
        body.addLayout(bottom)

        self.init_window_drag(self.title_bar)

    # ================= 刷新 =================
    def _refresh_all(self):
        self._refresh_header()
        self._refresh_homework()
        self._refresh_phrases()

    def _refresh_header(self):
        today = date.today()
        weekday = today.isocalendar()[2]
        day_text = WEEKDAYS[weekday - 1] if 1 <= weekday <= 7 else ""
        self.date_label.setText(f"📅 {today.strftime('%Y-%m-%d')}  {day_text}")

        evening = self.schedule_data.get("evening_study_configs") or []
        if evening:
            parts = []
            for cfg in evening:
                parts.append(f"{cfg.get('course_name', '晚自习')} {cfg.get('start_time', '')[:5]}-{cfg.get('end_time', '')[:5]}")
            self.evening_label.setText("🌙 晚自习：" + " ｜ ".join(parts))
        else:
            self.evening_label.setText("🌙 尚未配置晚自习时间（设置 → 创建新的课表 可补充）")

        tomorrow = date.fromordinal(today.toordinal() + 1)
        t_weekday = tomorrow.isocalendar()[2]
        t_name = WEEKDAYS[t_weekday - 1] if 1 <= t_weekday <= 7 else ""
        courses = _courses_for_date(self.schedule_data, tomorrow)
        if t_weekday > 5:
            text = f"📖 明日（{t_name}）周末，没有课程"
        elif courses:
            text = f"📖 明日（{t_name}）课程：" + "  ·  ".join(courses)
        else:
            text = f"📖 明日（{t_name}）暂无课程"
        self.tomorrow_label.setText(text)

    def _refresh_homework(self):
        while self.homework_layout.count():
            item = self.homework_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        day = self.store.get_day()
        if not day:
            empty = QLabel("今天还没有登记作业。点右上角「添加作业」开始。")
            empty.setAlignment(Qt.AlignCenter)
            empty.setStyleSheet("color: #95A5A6; font-size: 15px; padding: 36px;")
            self.homework_layout.addWidget(empty)
            self.homework_layout.addStretch()
            return

        subjects = self._subject_order()
        ordered = [s for s in subjects if s in day] + [s for s in day if s not in subjects]
        for subject in ordered:
            self.homework_layout.addWidget(self._build_subject_row(subject, day[subject]))
        self.homework_layout.addStretch()

    def _subject_order(self):
        courses = _today_courses(self.schedule_data)
        return list(dict.fromkeys(courses))

    def _build_subject_row(self, subject: str, texts: list):
        row = QFrame()
        row.setStyleSheet(
            "QFrame{background:white;border:1px solid #E3E9EF;border-radius:8px;}"
        )
        layout = QVBoxLayout(row)
        layout.setContentsMargins(12, 8, 12, 8)
        layout.setSpacing(4)

        header = QHBoxLayout()
        name = QLabel(subject)
        name.setStyleSheet("font-size: 16px; font-weight: bold; color: #2C3E50;")
        header.addWidget(name)
        header.addStretch()
        edit_btn = QPushButton("编辑")
        edit_btn.setStyleSheet(
            "QPushButton{background:#EAF3FB;color:#2C3E50;border:none;border-radius:6px;"
            "padding:6px 12px;}"
        )
        edit_btn.clicked.connect(lambda checked=False, s=subject: self._open_editor(s))
        header.addWidget(edit_btn)
        layout.addLayout(header)

        for idx, text in enumerate(texts):
            line = QHBoxLayout()
            label = QLabel(f"• {text}")
            label.setWordWrap(True)
            label.setStyleSheet("font-size: 14px; color: #34495E;")
            line.addWidget(label, stretch=1)
            del_btn = QPushButton("×")
            del_btn.setFixedSize(26, 26)
            del_btn.setStyleSheet(
                "QPushButton{background:#FADBD8;color:#C0392B;border:none;border-radius:13px;"
                "font-weight:bold;}"
            )
            del_btn.clicked.connect(
                lambda checked=False, s=subject, i=idx: self._delete_item(s, i)
            )
            line.addWidget(del_btn)
            layout.addLayout(line)
        return row

    def _refresh_phrases(self):
        self.phrase_list.clear()
        phrases = self.store.get_phrases()
        if not phrases:
            item = QListWidgetItem("还没有常用语")
            item.setFlags(Qt.NoItemFlags)
            self.phrase_list.addItem(item)
            return
        for phrase in phrases:
            item = QListWidgetItem(phrase)
            item.setData(Qt.UserRole, phrase)
            self.phrase_list.addItem(item)

    # ================= 操作 =================
    def _open_editor(self, subject: str, existing_text: str = ""):
        subjects = self._subject_order()
        day = self.store.get_day()
        # 把已存在的科目也放进下拉框；编辑已有科目时把内容带进去
        subjects = list(dict.fromkeys(subjects + list(day.keys())))
        if not existing_text and subject in day:
            existing_text = "\n".join(day[subject])
        dialog = HomeworkEditDialog(self.store, subject, subjects, existing_text, self)
        if dialog.exec_() == QDialog.Accepted:
            subj, text = dialog.result_data()
            self.store.replace_subject(subj, [text])
            self._refresh_all()
            self.status_label.setText(f"已保存：{subj}")
            logger.info(f"作业已保存：{subj}")

    def _delete_item(self, subject: str, index: int):
        self.store.remove_item(subject, index)
        self._refresh_all()
        self.status_label.setText(f"已删除 {subject} 的一条作业")

    def _use_phrase_item(self, item):
        phrase = item.data(Qt.UserRole) if item else None
        if not phrase:
            return
        self._apply_phrase(phrase)

    def _apply_phrase(self, phrase: str):
        subjects = list(dict.fromkeys(self._subject_order() + list(self.store.get_day().keys())))
        if not subjects:
            subjects = ["作业"]
        subject, ok = QInputDialog.getItem(
            self, "添加到哪一科", "选择科目：", subjects, 0, True
        )
        if not ok or not subject:
            return
        text = phrase
        if self.store.has_placeholder(phrase):
            value, ok = QInputDialog.getText(
                self, "填写常用语", f"请填写「{phrase}」中 _ 的内容："
            )
            if not ok:
                return
            text = self.store.fill_placeholder(phrase, value.strip())
        self.store.add_item(subject.strip(), text)
        self._refresh_all()
        self.status_label.setText(f"已添加：{subject} · {text}")

    def _add_phrase(self):
        text, ok = QInputDialog.getMultiLineText(
            self, "新增常用语", "内容（数字可用 _ 代替，例如：小本 _ 页）：", ""
        )
        if ok and text.strip():
            self.store.add_phrase(text, smart_number=False)
            self._refresh_phrases()
            self.status_label.setText("常用语已新增")

    def _delete_phrase(self):
        item = self.phrase_list.currentItem()
        phrase = item.data(Qt.UserRole) if item else None
        if not phrase:
            return
        if QMessageBox.question(
            self, "删除常用语", f"确定删除「{phrase}」？",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        ) == QMessageBox.Yes:
            self.store.remove_phrase(phrase)
            self._refresh_phrases()

    def focus_subject(self, subject: str):
        """主窗口点击已过课程时调用：直接打开该科作业编辑。"""
        if not subject:
            return
        QTimer.singleShot(120, lambda: self._open_editor(subject))

    def showEvent(self, event):
        super().showEvent(event)
        try:
            self.store.reload()
            self._refresh_all()
        except Exception as e:
            logger.debug(f"作业窗口刷新失败：{e}")

    def closeEvent(self, event):
        event.accept()


def open_homework_window(main_window=None, focus_subject: str = "", owner=None):
    """打开（或复用）晚自习/作业窗口。"""
    schedule_data = getattr(main_window, "schedule_data", {}) if main_window else {}
    win = window_registry.open_tool_window(
        "homework",
        lambda: HomeworkWindow(main_window, schedule_data),
        owner=owner or main_window,
        offset=24,
    )
    if focus_subject and hasattr(win, "focus_subject"):
        win.focus_subject(focus_subject)
    return win
