"""
core/wallpaper_manager.py - 用户壁纸库（导入 / 裁切 / 分辨率归一 / 清单）

设计要点
1. 用户壁纸保存在 **AppData**：%APPDATA%\\WwxAutoSchedule\\wallpaper_styles\\custom\\
   不写安装目录：安装目录在 Program Files 下可能只读，而且全量更新会整目录替换，
   写在里面用户辛苦导入的壁纸会丢。
2. 导入时按 **当前屏幕物理分辨率** 等比放大/缩小并居中裁切，统一转成 JPEG，
   这样每台机器上的文字占比一致，不要求用户自己去凑分辨率。
3. 目录结构与 core/wallpaper_engine.py 完全一致（style.json + bg_XXX.jpg），
   引擎无需额外配置即可识别；wallpapers.json 只是本模块的清单，引擎会忽略。
4. 文件名 bg_001 / bg_002 … 决定轮播顺序，删除后不重排，保持稳定。
"""
import hashlib
import os
import re
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional, Tuple

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QImage, QImageReader

from utils.file_utils import get_data_path, safe_read_json, safe_write_json
from utils.logger import get_logger

logger = get_logger(__name__)

IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".bmp", ".webp")
STYLE_NAME = "custom"
MAX_IMAGES = 500
MIN_TARGET = (1280, 720)
MAX_TARGET = (3840, 2160)

DEFAULT_STYLE: Dict[str, Any] = {
    "text_color": "#FFFFFF",
    "glow_color": "#00F5FF",
    "glow_width": 20,
    "border_color": "#FFFFFF",
    "border_width": 2,
    "size": 400,
    "weight": "bold",
}

ProgressCallback = Callable[[int, int, str], bool]


# ================= 路径 =================

def get_style_dir() -> str:
    """用户壁纸目录（AppData，可写、更新不丢）。"""
    path = get_data_path(os.path.join("wallpaper_styles", STYLE_NAME))
    os.makedirs(path, exist_ok=True)
    return path


def get_manifest_path() -> str:
    return os.path.join(get_style_dir(), "wallpapers.json")


def get_style_json_path() -> str:
    return os.path.join(get_style_dir(), "style.json")


# ================= 屏幕分辨率 =================

def get_target_size() -> Tuple[int, int]:
    """
    当前主屏的物理分辨率，并限制在 [1280x720, 3840x2160] 区间内。
    带 DPI 缩放时 QScreen.size() 是逻辑尺寸，需要乘 devicePixelRatio。
    """
    width, height = 1920, 1080
    try:
        from PyQt5.QtWidgets import QApplication
        app = QApplication.instance()
        screen = app.primaryScreen() if app is not None else None
        if screen is not None:
            dpr = float(screen.devicePixelRatio() or 1.0)
            size = screen.size()
            width = int(round(size.width() * dpr))
            height = int(round(size.height() * dpr))
    except Exception as e:
        logger.warning(f"获取屏幕分辨率失败，回退 1920x1080：{e}")

    if width <= 0 or height <= 0:
        width, height = 1920, 1080

    scale = min(1.0, MAX_TARGET[0] / width, MAX_TARGET[1] / height)
    width, height = int(width * scale), int(height * scale)

    if width < MIN_TARGET[0] or height < MIN_TARGET[1]:
        scale = max(MIN_TARGET[0] / width, MIN_TARGET[1] / height)
        width, height = int(width * scale), int(height * scale)

    width -= width % 2
    height -= height % 2
    return max(2, width), max(2, height)


# ================= 文件收集 =================

def is_image_file(path: str) -> bool:
    return os.path.isfile(path) and os.path.splitext(path)[1].lower() in IMAGE_EXTS


def collect_image_files(paths: List[str]) -> Tuple[List[str], int]:
    """
    把拖入/选中的文件与文件夹展开成图片路径列表。
    返回 (图片路径, 被忽略的非图片文件数)。文件夹递归，最多 MAX_IMAGES 张。
    """
    images: List[str] = []
    ignored = 0
    seen = set()

    def add_file(path: str):
        nonlocal ignored
        normalized = os.path.normcase(os.path.abspath(path))
        if normalized in seen:
            return
        seen.add(normalized)
        if is_image_file(path):
            if len(images) < MAX_IMAGES:
                images.append(os.path.abspath(path))
        else:
            ignored += 1

    for raw in paths:
        if not raw:
            continue
        path = os.path.abspath(raw)
        if os.path.isdir(path):
            for root, dirs, files in os.walk(path):
                dirs[:] = [d for d in dirs if not d.startswith(".")]
                for name in sorted(files):
                    if name.startswith("."):
                        continue
                    add_file(os.path.join(root, name))
                    if len(images) >= MAX_IMAGES:
                        break
                if len(images) >= MAX_IMAGES:
                    break
        elif os.path.isfile(path):
            add_file(path)
        else:
            ignored += 1

    return images, ignored


# ================= 清单 =================

def _load_manifest() -> List[Dict[str, Any]]:
    data = safe_read_json(get_manifest_path(), default={})
    if not isinstance(data, dict):
        return []
    items = data.get("items", [])
    if not isinstance(items, list):
        return []
    return [item for item in items if isinstance(item, dict) and item.get("file")]


def _save_manifest(items: List[Dict[str, Any]]) -> bool:
    payload = {
        "version": 1,
        "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "items": items,
    }
    return safe_write_json(get_manifest_path(), payload)


def _image_size(path: str) -> Tuple[int, int]:
    try:
        reader = QImageReader(path)
        size = reader.size()
        if size.isValid():
            return size.width(), size.height()
    except Exception:
        pass
    return 0, 0


def _file_sha1(path: str) -> str:
    digest = hashlib.sha1()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


# ================= 图片处理 =================

def _read_image(path: str) -> QImage:
    reader = QImageReader(path)
    try:
        reader.setAutoTransform(True)  # 按 EXIF 方向摆正手机照片
    except Exception:
        pass
    image = reader.read()
    if image.isNull():
        raise ValueError(reader.errorString() or "无法解码图片")
    return image


def _cover_crop(image: QImage, target_w: int, target_h: int) -> QImage:
    """等比缩放到铺满目标尺寸，再居中裁切。"""
    if image.width() == target_w and image.height() == target_h:
        result = image
    else:
        scaled = image.scaled(
            target_w, target_h, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation
        )
        x = max(0, (scaled.width() - target_w) // 2)
        y = max(0, (scaled.height() - target_h) // 2)
        result = scaled.copy(x, y, target_w, target_h)

    if result.hasAlphaChannel():
        # 壁纸不需要透明通道；铺一层黑底，避免转 JPEG 后透明区域变白/花
        canvas = QImage(target_w, target_h, QImage.Format_RGB32)
        canvas.fill(0xFF000000)
        from PyQt5.QtGui import QPainter
        painter = QPainter(canvas)
        painter.drawImage(0, 0, result)
        painter.end()
        return canvas
    if result.format() != QImage.Format_RGB32:
        result = result.convertToFormat(QImage.Format_RGB32)
    return result


# ================= 主类 =================

class WallpaperManager:
    """用户壁纸库的读写入口。无状态，可随用随建。"""

    def __init__(self):
        self.style_dir = get_style_dir()

    # ---------- 样式 ----------
    def ensure_style_json(self, style: Optional[Dict[str, Any]] = None) -> str:
        """style.json 不存在时写入默认值；已存在则不动（保留用户调好的文字样式）。"""
        path = get_style_json_path()
        if os.path.exists(path):
            return path
        config = dict(DEFAULT_STYLE)
        if style:
            config.update(style)
        safe_write_json(path, config)
        logger.info(f"已创建用户壁纸样式：{path}")
        return path

    # ---------- 查询 ----------
    def list_wallpapers(self) -> List[Dict[str, Any]]:
        """
        返回当前壁纸清单（按文件名排序 = 轮播顺序）。
        清单里没有的图片（用户手动拷进来的）会自动补登记。
        """
        try:
            names = sorted(
                f for f in os.listdir(self.style_dir)
                if f.lower().endswith(IMAGE_EXTS)
            )
        except Exception as e:
            logger.error(f"读取壁纸目录失败：{e}", exc_info=True)
            return []

        manifest = {item["file"]: item for item in _load_manifest()}
        items: List[Dict[str, Any]] = []
        changed = False
        for name in names:
            info = manifest.get(name)
            if info is None:
                width, height = _image_size(os.path.join(self.style_dir, name))
                info = {
                    "file": name,
                    "original_name": name,
                    "source_path": "",
                    "original_size": [width, height],
                    "stored_size": [width, height],
                    "sha1": "",
                    "imported_at": "",
                }
                changed = True
            info["path"] = os.path.join(self.style_dir, name)
            items.append(info)

        if changed or len(manifest) != len(items):
            _save_manifest(items)
        return items

    def has_wallpapers(self) -> bool:
        try:
            return any(
                f.lower().endswith(IMAGE_EXTS) for f in os.listdir(self.style_dir)
            )
        except Exception:
            return False

    # ---------- 导入 ----------
    def import_files(
        self,
        paths: List[str],
        on_progress: Optional[ProgressCallback] = None,
        style: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """
        导入图片：裁切 → 缩放 → 转 JPEG → 存到用户壁纸目录。
        on_progress(done, total, filename) 返回 False 可中止。
        """
        summary: Dict[str, Any] = {
            "imported": [],
            "duplicates": [],
            "failed": [],
            "ignored": 0,
            "canceled": False,
            "target_size": get_target_size(),
        }
        images, ignored = collect_image_files(paths)
        summary["ignored"] = ignored
        if not images:
            return summary

        target_w, target_h = summary["target_size"]
        self.ensure_style_json(style)

        manifest = self.list_wallpapers()
        known_hashes = {item.get("sha1") for item in manifest if item.get("sha1")}

        existing_indices = []
        for name in os.listdir(self.style_dir):
            match = re.match(r"bg_(\d+)\.(jpg|jpeg|png|bmp|webp)$", name, re.IGNORECASE)
            if match:
                existing_indices.append(int(match.group(1)))
        next_index = (max(existing_indices) + 1) if existing_indices else 1

        total = len(images)
        for index, src in enumerate(images):
            if on_progress is not None:
                try:
                    if not on_progress(index, total, os.path.basename(src)):
                        summary["canceled"] = True
                        break
                except Exception:
                    pass

            temp = None
            try:
                if os.path.normcase(os.path.dirname(os.path.abspath(src))) == \
                        os.path.normcase(os.path.abspath(self.style_dir)):
                    summary["duplicates"].append(src)
                    continue

                digest = _file_sha1(src)
                if digest in known_hashes:
                    summary["duplicates"].append(src)
                    continue

                if next_index > MAX_IMAGES:
                    summary["failed"].append((src, f"最多只支持 {MAX_IMAGES} 张"))
                    continue

                filename = f"bg_{next_index:03d}.jpg"
                dest = os.path.join(self.style_dir, filename)
                temp = os.path.join(self.style_dir, f".{filename}.part.jpg")

                image = _read_image(src)
                original_size = (image.width(), image.height())
                normalized = _cover_crop(image, target_w, target_h)
                if not normalized.save(temp, "JPEG", 92):
                    raise ValueError("保存 JPEG 失败")
                os.replace(temp, dest)

                item = {
                    "file": filename,
                    "original_name": os.path.basename(src),
                    "source_path": os.path.abspath(src),
                    "original_size": [original_size[0], original_size[1]],
                    "stored_size": [target_w, target_h],
                    "sha1": digest,
                    "imported_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                }
                manifest.append(item)
                known_hashes.add(digest)
                summary["imported"].append(filename)
                next_index += 1
            except Exception as e:
                logger.error(f"导入壁纸失败 [{src}]：{e}", exc_info=True)
                summary["failed"].append((src, str(e)))
                try:
                    if temp and os.path.exists(temp):
                        os.remove(temp)
                except Exception:
                    pass

        if summary["imported"]:
            # 只保留仍在磁盘上的条目
            manifest = [
                item for item in manifest
                if os.path.exists(os.path.join(self.style_dir, item.get("file", "")))
            ]
            _save_manifest(manifest)

        logger.info(
            f"壁纸导入结束：成功 {len(summary['imported'])}，"
            f"重复 {len(summary['duplicates'])}，失败 {len(summary['failed'])}，"
            f"目标 {target_w}x{target_h}"
        )
        return summary

    # ---------- 删除 ----------
    def delete_wallpapers(self, files: List[str]) -> int:
        """删除库内壁纸（只动 AppData 里的副本），返回实际删除数量。"""
        removed = 0
        style_root = os.path.abspath(self.style_dir)
        for name in files:
            safe_name = os.path.basename(name or "")
            path = os.path.abspath(os.path.join(style_root, safe_name))
            if not path.startswith(style_root + os.sep):
                continue
            if os.path.exists(path):
                try:
                    os.remove(path)
                    removed += 1
                except Exception as e:
                    logger.error(f"删除壁纸失败 [{path}]：{e}", exc_info=True)

        manifest = [
            item for item in _load_manifest()
            if os.path.exists(os.path.join(style_root, item.get("file", "")))
        ]
        _save_manifest(manifest)
        logger.info(f"已删除 {removed} 张用户壁纸")
        return removed
