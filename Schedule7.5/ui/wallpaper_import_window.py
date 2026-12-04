"""
ui/wallpaper_import_window.py - 壁纸管理窗口

用户可以：
  * 把图片/整个文件夹拖进窗口
  * 一次选择多张图片，或选择文件夹批量导入
  * 查看已导入的壁纸、单张删除、打开保存目录
  * 保存并立即应用为「自定义壁纸」轮播模式

导入时由 core/wallpaper_manager.py 自动按当前屏幕分辨率裁切/缩放并转 JPEG，
所以用户不需要关心原图尺寸。
"""
import os
from typing import List

from PyQt5.QtCore import Qt, QSize, pyqtSignal
from PyQt5.QtGui import QIcon, QImageReader, QPixmap
from PyQt5.QtWidgets import (
    QAbstractItemView, QApplication, QComboBox, QDialog, QFileDialog, QFrame,
    QGroupBox, QHBoxLayout, QLabel, QListView, QListWidget, QListWidgetItem,
    QMessageBox, QProgressDialog, QPushButton, QRadioButton, QVBoxLayout,
)

from core.config_manager import ConfigManager
from core.wallpaper_engine import WallpaperEngine
from core.wallpaper_manager import WallpaperManager, get_style_dir, get_target_size
from ui.base_window import BaseWindow
from ui import window_registry
from utils.logger import get_logger

logger = get_logger(__name__)

THUMB_W, THUMB_H = 160, 90


class DropArea(QFrame):
    """虚线拖放区：接受图片/文件夹，点击等同"选择图片"。"""

    files_dropped = pyqtSignal(list)
    clicked = pyqtSignal()

    NORMAL_STYLE = """
        QFrame#drop_area {
            border: 2px dashed #95a5a6;
            border-radius: 10px;
            background: rgba(127, 140, 141, 0.08);
        }
        QFrame#drop_area QLabel { border: none; background: transparent; }
    """
    ACTIVE_STYLE = """
        QFrame#drop_area {
            border: 2px dashed #3498db;
            border-radius: 10px;
            background: rgba(52, 152, 219, 0.14);
        }
        QFrame#drop_area QLabel { border: none; background: transparent; }
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("drop_area")
        self.setAcceptDrops(True)
        self.setStyleSheet(self.NORMAL_STYLE)
        self.setMinimumHeight(96)
        self.setMaximumHeight(120)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(4)

        self.title_label = QLabel("把图片或文件夹拖到这里")
        self.title_label.setAlignment(Qt.AlignCenter)
        self.title_label.setStyleSheet("font-size: 16px; font-weight: bold;")

        self.hint_label = QLabel("支持 JPG / PNG / BMP / WEBP，可一次拖入多张；点击此处也可选择图片")
        self.hint_label.setAlignment(Qt.AlignCenter)
        self.hint_label.setStyleSheet("font-size: 12px; color: #888;")

        layout.addWidget(self.title_label)
        layout.addWidget(self.hint_label)

    def _set_active(self, active: bool):
        self.setStyleSheet(self.ACTIVE_STYLE if active else self.NORMAL_STYLE)

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
            self._set_active(True)
        else:
            event.ignore()

    def dragLeaveEvent(self, event):
        self._set_active(False)
        super().dragLeaveEvent(event)

    def dropEvent(self, event):
        self._set_active(False)
        paths = [
            url.toLocalFile()
            for url in event.mimeData().urls()
            if url.isLocalFile()
        ]
        if paths:
            event.acceptProposedAction()
            self.files_dropped.emit(paths)
        else:
            event.ignore()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.clicked.emit()
        super().mouseReleaseEvent(event)


def _thumbnail(path: str) -> QIcon:
    """用 QImageReader 直接解码成缩略图尺寸，避免把 4K 原图整张读进内存。"""
    try:
        reader = QImageReader(path)
        try:
            reader.setAutoTransform(True)
        except Exception:
            pass
        size = reader.size()
        if size.isValid():
            scaled = size.scaled(THUMB_W, THUMB_H, Qt.KeepAspectRatioByExpanding)
            reader.setScaledSize(scaled)
        image = reader.read()
        if image.isNull():
            return QIcon()
        if image.width() > THUMB_W or image.height() > THUMB_H:
            x = max(0, (image.width() - THUMB_W) // 2)
            y = max(0, (image.height() - THUMB_H) // 2)
            image = image.copy(x, y, THUMB_W, THUMB_H)
        return QIcon(QPixmap.fromImage(image))
    except Exception as e:
        logger.warning(f"生成缩略图失败 [{path}]：{e}")
        return QIcon()


class WallpaperImportWindow(QDialog, BaseWindow):
    """壁纸管理（独立、非模态）"""

    def __init__(self, main_window=None, parent=None):
        # 忽略 parent：必须是独立顶层窗口，才不会被设置窗口/主窗口绑住
        super().__init__(None)
        self.main_window = main_window
        self.manager = WallpaperManager()

        self.setModal(False)
        # 7.8：只有主窗口置顶，壁纸管理允许被遮挡
        self.setWindowFlags(Qt.Window | Qt.FramelessWindowHint)
        self.setWindowTitle("壁纸管理")

        screen = QApplication.primaryScreen()
        avail = screen.availableGeometry() if screen else None
        if avail is not None:
            width = max(760, min(1100, avail.width() - 40))
            height = max(520, min(780, avail.height() - 30))
        else:
            width, height = 1000, 680
        self.setFixedSize(width, height)

        self._init_ui()
        self._refresh_list()
        self._refresh_mode_state()
        logger.info("壁纸管理窗口已打开")

    # ================= UI =================
    def _init_ui(self):
        bg = self.theme_manager.get_background_color()
        fg = self.theme_manager.get_text_color()
        self.setStyleSheet(f"""
            QDialog {{ background-color: {bg}; }}
            QLabel {{ color: {fg}; font-family: SimSun; }}
        """)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self.title_bar = self.setup_custom_title_bar(
            "🖼️ 壁纸管理", show_minimize=False, show_close=True
        )
        root.addWidget(self.title_bar)

        body = QVBoxLayout()
        body.setContentsMargins(18, 12, 18, 14)
        body.setSpacing(10)
        root.addLayout(body)

        intro = QLabel(
            "壁纸模式、内置风格、自定义壁纸都在这里管理。"
            "导入的图片会自动按当前屏幕分辨率裁切、缩放并转存到程序数据目录。"
        )
        intro.setWordWrap(True)
        intro.setStyleSheet("font-size: 12px; color: #777;")
        body.addWidget(intro)

        # ---- 7.8：从"外观设置"迁移过来的壁纸模式 ----
        mode_group = QGroupBox("壁纸模式")
        mode_group.setStyleSheet("QGroupBox{font-weight:bold;}")
        mode_layout = QHBoxLayout(mode_group)
        mode_layout.setSpacing(12)
        self.mode_off = QRadioButton("① 关闭（恢复原壁纸）")
        self.mode_text = QRadioButton("② 原壁纸 + 文字")
        self.mode_random = QRadioButton("③ 内置风格随机")
        self.mode_custom = QRadioButton("④ 我的壁纸")
        for rb in (self.mode_off, self.mode_text,
                   self.mode_random, self.mode_custom):
            mode_layout.addWidget(rb)
        mode_layout.addStretch()
        self.apply_mode_btn = QPushButton("应用模式")
        self.apply_mode_btn.setStyleSheet(
            "QPushButton{background:#27AE60;color:white;border:none;border-radius:6px;"
            "padding:8px 16px;font-weight:bold;}"
            "QPushButton:hover{background:#1E8449;}"
        )
        self.apply_mode_btn.clicked.connect(self._apply_mode)
        mode_layout.addWidget(self.apply_mode_btn)
        body.addWidget(mode_group)

        # ---- 7.8：内置风格入口（以前只能选 custom，内置风格像被"删光"了） ----
        builtin_row = QHBoxLayout()
        builtin_row.addWidget(QLabel("内置风格："))
        self.builtin_combo = QComboBox()
        self.builtin_combo.setMinimumWidth(220)
        builtin_row.addWidget(self.builtin_combo)
        self.use_builtin_btn = QPushButton("使用该风格")
        self.use_builtin_btn.clicked.connect(self._use_builtin_style)
        builtin_row.addWidget(self.use_builtin_btn)
        self.random_builtin_btn = QPushButton("随机内置风格")
        self.random_builtin_btn.clicked.connect(self._use_random_builtin)
        builtin_row.addWidget(self.random_builtin_btn)
        builtin_row.addStretch()
        body.addLayout(builtin_row)

        self.drop_area = DropArea()
        self.drop_area.files_dropped.connect(self._import_paths)
        self.drop_area.clicked.connect(self._choose_files)
        body.addWidget(self.drop_area)

        toolbar = QHBoxLayout()
        toolbar.setSpacing(8)

        self.add_files_btn = QPushButton("📄 选择图片")
        self.add_files_btn.clicked.connect(self._choose_files)
        toolbar.addWidget(self.add_files_btn)

        self.add_folder_btn = QPushButton("📁 选择文件夹")
        self.add_folder_btn.clicked.connect(self._choose_folder)
        toolbar.addWidget(self.add_folder_btn)

        self.open_folder_btn = QPushButton("📂 打开保存目录")
        self.open_folder_btn.clicked.connect(self._open_folder)
        toolbar.addWidget(self.open_folder_btn)

        toolbar.addStretch()

        self.delete_btn = QPushButton("🗑 删除选中")
        self.delete_btn.clicked.connect(self._delete_selected)
        toolbar.addWidget(self.delete_btn)
        body.addLayout(toolbar)

        self.list_widget = QListWidget()
        self.list_widget.setViewMode(QListView.IconMode)
        self.list_widget.setIconSize(QSize(THUMB_W, THUMB_H))
        self.list_widget.setGridSize(QSize(THUMB_W + 24, THUMB_H + 52))
        self.list_widget.setResizeMode(QListView.Adjust)
        self.list_widget.setMovement(QListView.Static)
        self.list_widget.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.list_widget.setWordWrap(True)
        self.list_widget.setSpacing(6)
        self.list_widget.setStyleSheet("""
            QListWidget {
                border: 1px solid #ccc;
                border-radius: 8px;
                background: rgba(255, 255, 255, 0.55);
                outline: none;
                padding: 6px;
            }
            QListWidget::item {
                border-radius: 6px;
                padding: 4px;
                color: #333;
            }
            QListWidget::item:selected {
                background: #3498db;
                color: white;
            }
        """)
        body.addWidget(self.list_widget, stretch=1)

        info_row = QHBoxLayout()
        target_w, target_h = get_target_size()
        self.target_label = QLabel(
            f"屏幕 {target_w}×{target_h}｜导入时自动裁切、缩放到该分辨率（多余边缘居中裁掉）"
        )
        self.target_label.setStyleSheet("font-size: 12px; color: #777;")
        info_row.addWidget(self.target_label)
        info_row.addStretch()
        self.count_label = QLabel("")
        self.count_label.setStyleSheet("font-size: 12px; color: #777;")
        info_row.addWidget(self.count_label)
        body.addLayout(info_row)

        bottom = QHBoxLayout()
        bottom.setSpacing(10)

        self.status_label = QLabel("")
        self.status_label.setWordWrap(True)
        self.status_label.setStyleSheet("font-size: 13px; color: #27ae60;")
        bottom.addWidget(self.status_label, stretch=1)

        self.apply_btn = QPushButton("✅ 保存并应用")
        self.apply_btn.setFixedHeight(42)
        self.apply_btn.setStyleSheet("""
            QPushButton {
                background-color: #27ae60; color: white; border: none;
                border-radius: 6px; font-size: 15px; font-weight: bold;
                padding: 0 22px;
            }
            QPushButton:hover { background-color: #219150; }
            QPushButton:disabled { background-color: #7f8c8d; }
        """)
        self.apply_btn.clicked.connect(self._apply)
        bottom.addWidget(self.apply_btn)

        self.close_btn = QPushButton("关闭")
        self.close_btn.setFixedHeight(42)
        self.close_btn.setStyleSheet("""
            QPushButton {
                background-color: #7f8c8d; color: white; border: none;
                border-radius: 6px; font-size: 14px; padding: 0 18px;
            }
            QPushButton:hover { background-color: #616a6b; }
        """)
        self.close_btn.clicked.connect(self.close)
        bottom.addWidget(self.close_btn)

        body.addLayout(bottom)

        self.init_window_drag(self.title_bar)

        self._local_btn_style = """
            QPushButton {
                background-color: #34495e; color: #ecf0f1; border: none;
                border-radius: 6px; font-size: 13px; height: 34px; padding: 0 14px;
            }
            QPushButton:hover { background-color: #4a6178; }
            QPushButton:pressed { background-color: #2c3e50; }
            QPushButton:disabled { background-color: #95a5a6; }
        """
        for btn in (self.add_files_btn, self.add_folder_btn,
                    self.open_folder_btn, self.delete_btn):
            btn.setStyleSheet(self._local_btn_style)
        self.delete_btn.setStyleSheet("""
            QPushButton {
                background-color: #c0392b; color: white; border: none;
                border-radius: 6px; font-size: 13px; height: 34px; padding: 0 14px;
            }
            QPushButton:hover { background-color: #a93226; }
        """)

    # ================= 列表 =================
    def _refresh_list(self):
        if not hasattr(self, 'list_widget'):
            return
        self.list_widget.clear()
        try:
            entries = self.manager.list_wallpapers()
        except Exception as e:
            logger.error(f"刷新壁纸列表失败：{e}", exc_info=True)
            entries = []

        for index, entry in enumerate(entries, start=1):
            path = entry.get("path") or os.path.join(get_style_dir(), entry.get("file", ""))
            stored = entry.get("stored_size") or [0, 0]
            original = entry.get("original_size") or [0, 0]
            name = entry.get("original_name") or entry.get("file", "")
            item = QListWidgetItem(
                _thumbnail(path),
                f"{index:02d}  {name}\n{stored[0]}×{stored[1]}",
            )
            item.setData(Qt.UserRole, entry.get("file", ""))
            item.setToolTip(
                f"文件：{entry.get('file', '')}\n"
                f"原名：{name}\n"
                f"原图：{original[0]}×{original[1]}\n"
                f"已存：{stored[0]}×{stored[1]}\n"
                f"导入时间：{entry.get('imported_at') or '未知'}"
            )
            self.list_widget.addItem(item)

        count = len(entries)
        self.count_label.setText(f"已存 {count} 张")
        self.apply_btn.setEnabled(count > 0)
        self.delete_btn.setEnabled(count > 0)
        if count == 0:
            self.status_label.setText("还没有壁纸，先拖几张图片进来吧。")

    def _refresh_mode_state(self):
        try:
            engine = WallpaperEngine()
            engine.refresh_styles()
            cfg = engine.config_mgr.get_wallpaper_config()
            enabled = engine.config_mgr.is_wallpaper_enabled()
            text_only = engine.config_mgr.is_wallpaper_text_only()
            mode = cfg.get("mode", "random")

            if not enabled:
                self.mode_off.setChecked(True)
            elif text_only:
                self.mode_text.setChecked(True)
            elif mode == "custom":
                self.mode_custom.setChecked(True)
            else:
                self.mode_random.setChecked(True)

            self.builtin_combo.clear()
            for name in engine.get_all_style_names():
                if name == "custom":
                    continue
                info = engine.get_style_info(name)
                self.builtin_combo.addItem(
                    f"{name}（{info.get('image_count', 0)} 张）", name
                )
            if self.builtin_combo.count() == 0:
                self.builtin_combo.addItem("（未找到内置风格）", "")
            else:
                current = cfg.get("current_style", "")
                idx = self.builtin_combo.findData(current)
                if idx >= 0:
                    self.builtin_combo.setCurrentIndex(idx)
        except Exception as e:
            logger.error(f"刷新壁纸模式失败：{e}", exc_info=True)

    def _current_text(self):
        try:
            if self.main_window is not None:
                return self.main_window._get_wallpaper_text()
        except Exception:
            pass
        return getattr(self.main_window, "class_name", "课表") if self.main_window else "课表"

    def _apply_and_refresh(self, mode, enabled=True, text_only=False, style=None):
        engine = WallpaperEngine()
        engine.refresh_styles()
        mgr = engine.config_mgr
        mgr.set_wallpaper_enabled(enabled)
        mgr.set_wallpaper_text_only(text_only)
        mgr.set_wallpaper_mode(mode)
        engine.mode = mode
        engine.text_only = text_only
        engine.wallpaper_enabled = enabled
        engine.last_date = ""
        engine.used_indices = []
        if style:
            engine.current_style = style
        engine._save_state()
        ok = engine.get_next_wallpaper(self._current_text())
        if self.main_window is not None:
            try:
                self.main_window.last_wallpaper_text = self._current_text()
            except Exception:
                pass
        return ok

    def _apply_mode(self):
        try:
            if self.mode_custom.isChecked() and not self.manager.has_wallpapers():
                QMessageBox.information(
                    self, "还没有自定义壁纸",
                    "④ 我的壁纸需要先导入至少一张图片。\n"
                    "如果原来的自定义壁纸被删空了，程序会自动回退到内置风格。"
                )
                return
            if self.mode_off.isChecked():
                ok = self._apply_and_refresh("random", enabled=False)
                desc = "关闭（恢复原壁纸）"
            elif self.mode_text.isChecked():
                ok = self._apply_and_refresh("random", enabled=True, text_only=True)
                desc = "原壁纸 + 文字"
            elif self.mode_custom.isChecked():
                self.manager.ensure_style_json()
                ok = self._apply_and_refresh("custom", enabled=True, text_only=False,
                                             style="custom")
                desc = "我的壁纸"
            else:
                ok = self._apply_and_refresh("random", enabled=True, text_only=False)
                desc = "内置风格随机"
            self._refresh_mode_state()
            self.status_label.setText(
                f"✅ 已应用：{desc}" if ok else f"⚠️ 配置已保存，但壁纸刷新失败"
            )
        except Exception as e:
            logger.error(f"应用壁纸模式失败：{e}", exc_info=True)
            QMessageBox.critical(self, "应用失败", f"应用壁纸模式失败：{e}")

    def _use_builtin_style(self):
        try:
            style = self.builtin_combo.currentData()
            if not style:
                QMessageBox.information(self, "没有内置风格", "没有找到可用的内置壁纸风格。")
                return
            self._apply_and_refresh("random", enabled=True, text_only=False, style=style)
            self._refresh_mode_state()
            self.status_label.setText(f"✅ 已切换到内置风格：{style}")
        except Exception as e:
            logger.error(f"应用内置风格失败：{e}", exc_info=True)
            QMessageBox.critical(self, "应用失败", f"应用内置风格失败：{e}")

    def _use_random_builtin(self):
        try:
            self._apply_and_refresh("random", enabled=True, text_only=False)
            self._refresh_mode_state()
            self.status_label.setText("✅ 已切换到内置风格随机")
        except Exception as e:
            logger.error(f"随机内置风格失败：{e}", exc_info=True)
            QMessageBox.critical(self, "应用失败", f"随机内置风格失败：{e}")

    def showEvent(self, event):
        super().showEvent(event)
        self._refresh_list()
        self._refresh_mode_state()

    # ================= 选择/导入 =================
    def _start_dir(self) -> str:
        for candidate in ("~/Pictures", "~/Desktop"):
            path = os.path.expanduser(candidate)
            if os.path.isdir(path):
                return path
        return os.path.expanduser("~")

    def _choose_files(self):
        files, _ = QFileDialog.getOpenFileNames(
            self,
            "选择壁纸图片",
            self._start_dir(),
            "图片文件 (*.jpg *.jpeg *.png *.bmp *.webp)",
        )
        if files:
            self._import_paths(files)

    def _choose_folder(self):
        folder = QFileDialog.getExistingDirectory(
            self, "选择壁纸文件夹", self._start_dir()
        )
        if folder:
            self.status_label.setText("正在扫描文件夹…")
            QApplication.processEvents()
            self._import_paths([folder])

    def _open_folder(self):
        try:
            os.startfile(get_style_dir())
        except Exception as e:
            logger.error(f"打开壁纸目录失败：{e}", exc_info=True)
            QMessageBox.warning(self, "无法打开", f"无法打开保存目录：{e}")

    def _import_paths(self, paths: List[str]):
        if not paths:
            return

        self.status_label.setText("正在读取图片…")
        QApplication.processEvents()

        # 先展开文件列表，好给进度条一个准确的总数
        from core.wallpaper_manager import collect_image_files
        images, ignored = collect_image_files(paths)
        if not images:
            self.status_label.setText("没有找到支持的图片。")
            QMessageBox.information(
                self, "没有可导入的图片",
                "选中的位置里没有找到 JPG / PNG / BMP / WEBP 图片"
                + (f"（忽略了 {ignored} 个非图片文件）" if ignored else "。")
            )
            return

        total = len(images)
        progress = QProgressDialog(
            f"正在处理 0/{total}…", "取消", 0, total, self
        )
        progress.setWindowTitle("导入壁纸")
        progress.setWindowModality(Qt.WindowModal)
        progress.setMinimumDuration(0)
        progress.setAutoClose(False)
        progress.setAutoReset(False)
        progress.show()

        def on_progress(done, count, filename):
            if progress.wasCanceled():
                return False
            progress.setLabelText(
                f"正在处理 {done + 1}/{count}：{filename}\n"
                "自动裁切 + 缩放 + 转 JPEG"
            )
            progress.setValue(done)
            QApplication.processEvents()
            return True

        try:
            summary = self.manager.import_files(images, on_progress=on_progress)
        except Exception as e:
            logger.error(f"导入壁纸失败：{e}", exc_info=True)
            progress.close()
            QMessageBox.critical(self, "导入失败", f"导入失败：{e}")
            return
        finally:
            progress.close()

        self._refresh_list()

        parts = [f"已导入 {len(summary['imported'])} 张"]
        if summary.get("duplicates"):
            parts.append(f"跳过重复 {len(summary['duplicates'])} 张")
        if ignored:
            parts.append(f"忽略非图片 {ignored} 个")
        if summary.get("failed"):
            parts.append(f"失败 {len(summary['failed'])} 张（详见日志）")
        if summary.get("canceled"):
            parts.append("已取消剩余项")
        message = "，".join(parts) + "。"
        if summary["imported"]:
            message += " 点击「保存并应用」后生效。"
        self.status_label.setText(message)

        if summary.get("failed"):
            first = summary["failed"][0]
            QMessageBox.warning(
                self, "部分图片导入失败",
                f"{len(summary['failed'])} 张图片处理失败。\n\n"
                f"第一张：{os.path.basename(first[0])}\n原因：{first[1]}"
            )

    # ================= 删除 =================
    def _selected_files(self) -> List[str]:
        return [
            item.data(Qt.UserRole)
            for item in self.list_widget.selectedItems()
            if item.data(Qt.UserRole)
        ]

    def _delete_selected(self):
        files = self._selected_files()
        if not files:
            QMessageBox.information(self, "提示", "请先在列表里选中要删除的壁纸。")
            return
        answer = QMessageBox.question(
            self, "确认删除",
            f"确定删除选中的 {len(files)} 张壁纸？\n\n"
            "只删除程序数据目录里的副本，不会动你的原图。",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if answer != QMessageBox.Yes:
            return
        removed = self.manager.delete_wallpapers(files)
        self._refresh_list()
        self.status_label.setText(f"已删除 {removed} 张。")

        # 7.8：删空自定义壁纸后自动回退到内置风格，避免"壁纸卡住不换"
        if not self.manager.has_wallpapers():
            try:
                engine = WallpaperEngine()
                engine.refresh_styles()
                cfg = engine.config_mgr.get_wallpaper_config()
                if cfg.get("mode") == "custom" or cfg.get("current_style") == "custom":
                    self._apply_and_refresh("random", enabled=True, text_only=False)
                    self._refresh_mode_state()
                    self.status_label.setText(
                        f"已删除 {removed} 张；自定义壁纸已清空，已自动回退到内置风格随机。"
                    )
            except Exception as e:
                logger.error(f"自定义壁纸删空后回退失败：{e}", exc_info=True)

    # ================= 应用 =================
    def _apply(self):
        try:
            if not self.manager.has_wallpapers():
                QMessageBox.information(self, "还没有壁纸", "请先导入至少一张壁纸。")
                return

            self.manager.ensure_style_json()
            config_mgr = ConfigManager()
            config_mgr.set_wallpaper_enabled(True)
            config_mgr.set_wallpaper_text_only(False)
            config_mgr.set_wallpaper_mode("custom")

            engine = WallpaperEngine()
            engine.styles_config = engine._load_all_styles()
            if "custom" not in engine.styles_config:
                QMessageBox.warning(
                    self, "应用失败",
                    "壁纸样式没有加载成功，请检查保存目录里的 style.json 是否被改坏。"
                )
                return

            engine.mode = "custom"
            engine.current_style = "custom"
            engine.text_only = False
            engine.wallpaper_enabled = True
            engine.last_date = ""
            engine.used_indices = []
            engine._save_state()
            engine._initialize_day()

            text = "课表"
            if self.main_window is not None:
                try:
                    text = self.main_window._get_wallpaper_text()
                except Exception as e:
                    logger.warning(f"获取当前课表文字失败，回退班级名：{e}")
                    text = getattr(self.main_window, "class_name", "课表")

            ok = engine.get_next_wallpaper(text)
            if self.main_window is not None:
                try:
                    self.main_window.last_wallpaper_text = text
                except Exception:
                    pass

            if ok:
                self.status_label.setText("✅ 已应用：自定义壁纸轮播模式已开启。")
                logger.info("壁纸管理：已应用自定义壁纸轮播")
            else:
                self.status_label.setText("⚠️ 配置已保存，但当前没有成功刷新桌面壁纸。")
                QMessageBox.warning(
                    self, "应用未完全成功",
                    "配置已保存，但设置桌面壁纸失败。\n"
                    "请查看 %APPDATA%\\WwxAutoSchedule\\logs\\app.log 了解原因。"
                )
        except Exception as e:
            logger.error(f"应用壁纸失败：{e}", exc_info=True)
            QMessageBox.critical(self, "应用失败", f"应用壁纸失败：{e}")


def open_wallpaper_window(main_window=None, owner=None):
    """打开（或复用）壁纸管理窗口。"""
    return window_registry.open_tool_window(
        "wallpaper",
        lambda: WallpaperImportWindow(main_window),
        owner=owner or main_window,
        offset=26,
    )
