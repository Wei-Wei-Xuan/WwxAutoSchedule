"""
core/wallpaper_engine.py - 壁纸渲染与轮换引擎
支持：原有风格、自定义、保持壁纸但渲染文字
增加日志记录
"""
import os
import random
import glob
import shutil
from datetime import datetime
from typing import Dict, List, Optional

from PyQt5.QtGui import (
    QFontDatabase, QPixmap, QPainter, QColor, QPen, QBrush,
    QFont
)
from PyQt5.QtCore import QRectF, Qt

from core.config_manager import ConfigManager
from utils.file_utils import get_resource_path, get_data_path
from hardware.system_utils import set_wallpaper, get_current_wallpaper_path
from utils.logger import get_logger

logger = get_logger(__name__)

# 内置壁纸的统一设计高度。style.json 里的 size / glow_width / border_width
# 都是按这个高度调的；其它分辨率的图片按高度等比换算，保证文字占比一致。
BASE_IMAGE_HEIGHT = 1600.0


def compute_font_point_size(base_size: int, line_count: int, image_height: int) -> int:
    """把 style.json 的设计字号换算到当前背景图的实际高度。"""
    size = base_size
    if line_count > 1:
        size = max(120, base_size - (line_count - 1) * 40)
    scale = max(0.2, float(image_height) / BASE_IMAGE_HEIGHT)
    return max(12, int(round(size * scale)))



class WallpaperEngine:
    """壁纸引擎单例，管理风格选择和轮换"""

    _instance = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._initialized = False
        return cls._instance

    def __init__(self):
        if self._initialized:
            return
        self._initialized = True

        self.config_mgr = ConfigManager()
        self.cache_dir = get_data_path("wallpaper_cache")
        os.makedirs(self.cache_dir, exist_ok=True)

        self.font_family = self._load_font()
        self.styles_config = self._load_all_styles()

        self._load_state()

        self.original_wallpaper = self.config_mgr.get_original_wallpaper()
        self.wallpaper_enabled = self.config_mgr.is_wallpaper_enabled()
        self.text_only = self.config_mgr.is_wallpaper_text_only()

        logger.info(f"壁纸引擎初始化完成，发现 {len(self.styles_config)} 种风格")
        logger.info(f"文字渲染模式: {'开启' if self.text_only else '关闭'}")

    def _load_font(self) -> str:
        font_path = get_resource_path("myfont.ttf")
        if os.path.exists(font_path):
            font_id = QFontDatabase.addApplicationFont(font_path)
            if font_id != -1:
                families = QFontDatabase.applicationFontFamilies(font_id)
                if families:
                    logger.info(f"加载瘦金体: {families[0]}")
                    return families[0]
        logger.warning("瘦金体未加载，使用 SimSun")
        return "SimSun"

    def _load_all_styles(self) -> Dict[str, Dict]:
        """
        同时扫描两处风格目录：
          1. %APPDATA%\\WwxAutoSchedule\\wallpaper_styles   （用户导入，优先）
          2. Resource\\wallpaper_styles                     （程序内置）
        同名风格以用户目录为准——这样用户可以把内置风格整个替换掉。
        """
        base_dirs = [
            get_data_path("wallpaper_styles", see_and_create=False),
            get_resource_path("Resource/wallpaper_styles"),
        ]

        result: Dict[str, Dict] = {}
        for base_dir in base_dirs:
            if not base_dir or not os.path.isdir(base_dir):
                continue
            for style_name in sorted(os.listdir(base_dir)):
                if style_name in result:
                    continue
                style_path = os.path.join(base_dir, style_name)
                if not os.path.isdir(style_path):
                    continue
                json_path = os.path.join(style_path, "style.json")
                if not os.path.exists(json_path):
                    logger.warning(f"风格 {style_name} 缺少 style.json，跳过")
                    continue
                try:
                    import json
                    with open(json_path, 'r', encoding='utf-8') as f:
                        config = json.load(f)
                    required = ["text_color", "glow_color", "glow_width", "border_color", "border_width", "size", "weight"]
                    if not all(k in config for k in required):
                        logger.warning(f"风格 {style_name} 的 style.json 缺少必要字段，跳过")
                        continue
                    images = [
                        f for f in os.listdir(style_path)
                        if f.lower().endswith(('.jpg', '.jpeg', '.png', '.bmp', '.webp'))
                    ]
                    if not images:
                        logger.warning(f"风格 {style_name} 没有图片文件，跳过")
                        continue
                    images.sort()
                    config["image_files"] = images
                    config["path"] = style_path
                    result[style_name] = config
                    logger.info(f"加载风格: {style_name}（{base_dir}），共 {len(images)} 张图片")
                except Exception as e:
                    logger.error(f"加载风格 {style_name} 失败: {e}", exc_info=True)
        return result

    def _load_state(self):
        config = self.config_mgr.get_wallpaper_config()
        self.mode = config.get("mode", "random")
        self.current_style = config.get("current_style", "")
        self.last_date = config.get("last_date", "")
        self.used_indices = config.get("used_indices", [])

    def _save_state(self):
        self.config_mgr.update_wallpaper_state(
            self.current_style,
            self.used_indices,
            self.last_date
        )

    def refresh_styles(self):
        """重新扫描 AppData + Resource 的风格目录（导入/删除后调用）。"""
        self.styles_config = self._load_all_styles()
        return self.styles_config

    def _get_available_styles(self) -> List[str]:
        return list(self.styles_config.keys())

    def _choose_style_for_today(self) -> str:
        styles = self._get_available_styles()
        if not styles:
            return ""
        if self.mode == "random":
            return random.choice(styles)
        if self.mode in self.styles_config:
            return self.mode
        # custom 被用户删空、或旧风格被删掉：回退到内置随机，而不是卡住不换壁纸
        return random.choice(styles)

    def _initialize_day(self):
        today = datetime.now().date().isoformat()
        # 当前风格失效（最常见：用户把自定义壁纸全删了）时，即使今天已经初始化过
        # 也要重新选一个可用风格；否则 get_next_wallpaper 永远返回 False，程序看起来像卡死。
        if self.current_style not in self.styles_config:
            self.last_date = ""
            self.used_indices = []
        if self.last_date != today:
            self.last_date = today
            self.used_indices = []
            chosen = self._choose_style_for_today()
            if not chosen:
                logger.warning("没有可用的壁纸风格")
                return False
            # custom 被删空 / 指定风格被删：把 mode 一并改回 random，
            # 否则界面会一直显示"自定义壁纸"，用户以为没生效。
            if self.mode == "custom" and "custom" not in self.styles_config:
                self.mode = "random"
                try:
                    self.config_mgr.set_wallpaper_mode("random")
                except Exception:
                    pass
            self.current_style = chosen
            self._save_state()
            logger.info(f"今日壁纸风格: {chosen}，共 {len(self.styles_config[chosen]['image_files'])} 张")
            return True
        return True

    def _clear_cache(self):
        for f in glob.glob(os.path.join(self.cache_dir, "*.png")):
            try:
                os.remove(f)
            except Exception:
                pass

    def _get_style_config(self) -> Optional[Dict]:
        if not self.styles_config:
            return None

        if self.text_only:
            if self.original_wallpaper and os.path.exists(self.original_wallpaper):
                bg_path = os.path.join(self.cache_dir, "original_bg.jpg")
                try:
                    shutil.copy2(self.original_wallpaper, bg_path)
                    return {
                        "path": self.cache_dir,
                        "image_files": ["original_bg.jpg"],
                        "text_color": "#FFFFFF",
                        "glow_color": "#00F5FF",
                        "glow_width": 20,
                        "border_color": "#FFFFFF",
                        "border_width": 2,
                        "size": 280,
                        "weight": "bold",
                        "_is_text_only": True
                    }
                except Exception as e:
                    logger.error(f"复制原始壁纸失败: {e}", exc_info=True)
            else:
                current_bg = get_current_wallpaper_path()
                if current_bg and os.path.exists(current_bg):
                    bg_path = os.path.join(self.cache_dir, "original_bg.jpg")
                    try:
                        shutil.copy2(current_bg, bg_path)
                        return {
                            "path": self.cache_dir,
                            "image_files": ["original_bg.jpg"],
                            "text_color": "#FFFFFF",
                            "glow_color": "#00F5FF",
                            "glow_width": 20,
                            "border_color": "#FFFFFF",
                            "border_width": 2,
                            "size": 280,
                            "weight": "bold",
                            "_is_text_only": True
                        }
                    except Exception as e:
                        logger.error(f"复制当前壁纸失败: {e}", exc_info=True)
            self.text_only = False
            self.config_mgr.set_wallpaper_text_only(False)

        if self.current_style not in self.styles_config:
            logger.warning(f"当前风格 {self.current_style} 不存在，回退随机")
            chosen = self._choose_style_for_today()
            if not chosen:
                return None
            self.current_style = chosen
            self.last_date = datetime.now().date().isoformat()
            self.used_indices = []
            if self.mode == "custom":
                self.mode = "random"
                try:
                    self.config_mgr.set_wallpaper_mode("random")
                except Exception:
                    pass
            self._save_state()
            logger.info(f"壁纸已自动回退到可用风格：{chosen}")
        return self.styles_config.get(self.current_style)

    def get_next_wallpaper(self, course_name: str) -> bool:
        logger.debug(f"壁纸模式: enabled={self.wallpaper_enabled}, text_only={self.text_only}, mode={self.mode}")
        logger.debug(f"引擎被调用，文字：{course_name}")

        self.wallpaper_enabled = self.config_mgr.is_wallpaper_enabled()
        if not self.wallpaper_enabled:
            if self.original_wallpaper and os.path.exists(self.original_wallpaper):
                set_wallpaper(self.original_wallpaper)
                logger.info("壁纸功能已关闭，恢复原始壁纸")
            return True

        self.text_only = self.config_mgr.is_wallpaper_text_only()

        if not self._initialize_day():
            logger.warning("没有可用的壁纸风格，尝试恢复原始壁纸")
            if self.original_wallpaper and os.path.exists(self.original_wallpaper):
                return set_wallpaper(self.original_wallpaper)
            return False

        style_config = self._get_style_config()
        if style_config is None:
            logger.warning("没有可用的壁纸风格，尝试恢复原始壁纸")
            if self.original_wallpaper and os.path.exists(self.original_wallpaper):
                return set_wallpaper(self.original_wallpaper)
            return False

        if style_config.get("_is_text_only", False):
            bg_path = os.path.join(style_config["path"], style_config["image_files"][0])
            safe_course_name = course_name.replace('\n', ' ').replace('\r', '')
            illegal_chars = r'<>:"/\|?*'
            for ch in illegal_chars:
                safe_course_name = safe_course_name.replace(ch, '')
            if len(safe_course_name) > 100:
                safe_course_name = safe_course_name[:100]
            output_path = os.path.join(self.cache_dir, f"text_only_{safe_course_name}.png")
            self._clear_cache()
            success = self._render_text_on_image(bg_path, course_name, style_config, output_path)
            if success:
                return set_wallpaper(output_path)
            return False

        image_files = style_config["image_files"]
        total = len(image_files)
        available = [i for i in range(total) if i not in self.used_indices]
        if not available:
            self.used_indices = []
            available = list(range(total))
            logger.info("所有壁纸已使用，重置索引")

        next_idx = available[0]
        self.used_indices.append(next_idx)
        self._save_state()

        bg_filename = image_files[next_idx]
        bg_path = os.path.join(style_config["path"], bg_filename)

        safe_course_name = course_name.replace('\n', ' ').replace('\r', '')
        illegal_chars = r'<>:"/\|?*'
        for ch in illegal_chars:
            safe_course_name = safe_course_name.replace(ch, '')
        if len(safe_course_name) > 100:
            safe_course_name = safe_course_name[:100]

        output_path = os.path.join(
            self.cache_dir,
            f"{self.current_style}_{next_idx}_{safe_course_name}.png"
        )

        self._clear_cache()
        success = self._render_text_on_image(bg_path, course_name, style_config, output_path)
        if not success:
            return False

        return set_wallpaper(output_path)

    def _render_text_on_image(self, bg_path: str, text: str, style: Dict, out_path: str) -> bool:
        try:
            bg = QPixmap(bg_path)
            if bg.isNull():
                logger.error(f"无法加载背景图: {bg_path}")
                return False

            painter = QPainter(bg)
            painter.setRenderHint(QPainter.Antialiasing)
            painter.setRenderHint(QPainter.TextAntialiasing)

            lines = text.split('\n')
            line_count = len(lines)

            # 按背景图高度等比换算字号/发光/描边：不管壁纸是 720p 还是 4K，
            # 文字占画面的比例都与 1600 高设计稿一致。
            ui_scale = max(0.2, float(bg.height()) / BASE_IMAGE_HEIGHT)
            base_size = style.get("size", 280)
            size = compute_font_point_size(base_size, line_count, bg.height())

            weight_map = {"light": QFont.Thin, "medium": QFont.Normal, "bold": QFont.Black}
            weight = weight_map.get(style.get("weight", "bold"), QFont.Black)
            font = QFont(self.font_family, size, weight)
            painter.setFont(font)

            metrics = painter.fontMetrics()
            line_height = metrics.height()
            total_text_height = line_height * line_count

            line_rects = []
            for line in lines:
                line_rects.append(metrics.boundingRect(line))

            start_y = (bg.height() - total_text_height) / 2 + metrics.ascent()

            glow_color = style.get("glow_color")
            glow_width = style.get("glow_width", 0) or 0
            if glow_width > 0:
                glow_width = max(1.0, glow_width * ui_scale)

            for idx, line in enumerate(lines):
                rect = line_rects[idx]
                x = (bg.width() - rect.width()) / 2
                y = start_y + idx * line_height

                if glow_color and glow_width > 0:
                    glow_qcolor = QColor(glow_color)
                    for i in range(1, 6):
                        alpha = max(20, 100 - i * 16)
                        glow_qcolor.setAlpha(alpha)
                        painter.setPen(QPen(glow_qcolor, max(0.5, glow_width - i * 2),
                                            Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
                        offset = i * 3 * ui_scale
                        painter.drawText(
                            QRectF(x + offset, y - metrics.ascent() + offset, rect.width(), rect.height()),
                            Qt.AlignLeft | Qt.AlignTop,
                            line
                        )

                text_color = QColor(style.get("text_color", "#FFFFFF"))
                painter.setPen(QPen(text_color, 1))
                painter.setBrush(QBrush(text_color))
                painter.drawText(
                    QRectF(x, y - metrics.ascent(), rect.width(), rect.height()),
                    Qt.AlignLeft | Qt.AlignTop,
                    line
                )

                border_color = style.get("border_color")
                border_width = style.get("border_width", 0) or 0
                if border_width > 0 and border_color:
                    border_width = max(1.0, border_width * ui_scale)
                    painter.setPen(QPen(QColor(border_color), border_width))
                    painter.setBrush(Qt.NoBrush)
                    painter.drawText(
                        QRectF(x, y - metrics.ascent(), rect.width(), rect.height()),
                        Qt.AlignLeft | Qt.AlignTop,
                        line
                    )

            painter.end()
            bg.save(out_path, "PNG")
            return True
        except Exception as e:
            logger.error(f"渲染壁纸失败: {e}", exc_info=True)
            return False

    def get_current_style_name(self) -> str:
        return self.current_style

    def get_style_preview(self, style_name: str) -> Optional[QPixmap]:
        if style_name not in self.styles_config:
            return None
        config = self.styles_config[style_name]
        if not config["image_files"]:
            return None
        first_img = os.path.join(config["path"], config["image_files"][0])
        if not os.path.exists(first_img):
            return None
        pix = QPixmap(first_img)
        if pix.isNull():
            return None
        return pix.scaled(200, 112, Qt.KeepAspectRatio, Qt.SmoothTransformation)

    def get_all_style_names(self) -> List[str]:
        return list(self.styles_config.keys())

    def get_style_info(self, style_name: str) -> Dict:
        if style_name not in self.styles_config:
            return {}
        config = self.styles_config[style_name]
        return {
            "name": style_name,
            "image_count": len(config["image_files"]),
            "used_count": len(self.used_indices) if self.current_style == style_name else 0
        }