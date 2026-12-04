"""
ui/theme_manager.py
UI 层样式中枢（支持蛇形方向渐变）
包含 16 套高对比度浅色双色渐变主题 + 支持用户自定义主题和偏好管理
已删除：雨后天空、薄荷冰茶、晴空万里、薄雾灰蓝
背景色调至柔和可见程度
已过课程使用 normal_hover 颜色（同色系加深）
新增：自定义字体管理（瘦金体）+ 字体粗细（细/中/粗）
"""
import random
from typing import Dict, List, Tuple, Any
from PyQt5.QtCore import QObject, pyqtSignal
from PyQt5.QtGui import QFont

from core.config_manager import ConfigManager


class ThemeManager(QObject):
    _instance = None
    theme_changed = pyqtSignal()

    def __new__(cls, *args, **kwargs):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._initialized = False
        return cls._instance

    @classmethod
    def get_instance(cls):
        """返回单例实例（兼容旧代码调用）"""
        return cls()

    def __init__(self):
        if self._initialized:
            return
        super().__init__()
        self._initialized = True

        self.directions = {
            "tl_br": (0, 0, 1, 1),
            "tr_bl": (1, 0, 0, 1),
        }

        # ---------- 内置 16 套主题 ----------
        self._builtin_themes: List[Dict] = [
            # 1. 草莓奶昔
            {
                "name": "草莓奶昔",
                "normal_start": "#FF8A80", "normal_end": "#FFAB91",
                "normal_hover": "#FFAB91", "normal_pressed": "#E8837A",
                "active1_start": "#55EFC4", "active1_end": "#81ECEC",
                "active1_hover": "#81ECEC", "active1_pressed": "#4DD4B0",
                "active2_start": "#FFB7B7", "active2_end": "#FFDAC1",
                "active2_hover": "#FFDAC1", "active2_pressed": "#E8A0A0",
                "secondary": "#FFDAC1", "secondary_hover": "#FFCFB0", "secondary_pressed": "#E8BFA0",
                "background": "#FDF2EF",
                "text": "#4A3028"
            },
            # 2. 落日余晖
            {
                "name": "落日余晖",
                "normal_start": "#FFAB91", "normal_end": "#FFD180",
                "normal_hover": "#FFD180", "normal_pressed": "#E89978",
                "active1_start": "#A0C4FF", "active1_end": "#BDB2FF",
                "active1_hover": "#BDB2FF", "active1_pressed": "#8AA8E0",
                "active2_start": "#55EFC4", "active2_end": "#81ECEC",
                "active2_hover": "#81ECEC", "active2_pressed": "#4DD4B0",
                "secondary": "#D5E0E8", "secondary_hover": "#C0D0DB", "secondary_pressed": "#ABC0CE",
                "background": "#FEF9E7",
                "text": "#4A3728"
            },
            # 3. 梦幻紫罗兰
            {
                "name": "梦幻紫罗兰",
                "normal_start": "#D5A6FF", "normal_end": "#FFC3E0",
                "normal_hover": "#FFC3E0", "normal_pressed": "#C490E8",
                "active1_start": "#A8E6CF", "active1_end": "#D4F0F0",
                "active1_hover": "#D4F0F0", "active1_pressed": "#90CCB8",
                "active2_start": "#FFD180", "active2_end": "#FFAB91",
                "active2_hover": "#FFAB91", "active2_pressed": "#E89978",
                "secondary": "#F2E0D0", "secondary_hover": "#E6D0C0", "secondary_pressed": "#DAC0B0",
                "background": "#F4ECF7",
                "text": "#3F3352"
            },
            # 4. 极光之舞
            {
                "name": "极光之舞",
                "normal_start": "#8DE4E8", "normal_end": "#C9B1FF",
                "normal_hover": "#C9B1FF", "normal_pressed": "#78C8CC",
                "active1_start": "#FFD180", "active1_end": "#FFAB91",
                "active1_hover": "#FFAB91", "active1_pressed": "#E89978",
                "active2_start": "#A8E6CF", "active2_end": "#D4F0F0",
                "active2_hover": "#D4F0F0", "active2_pressed": "#90CCB8",
                "secondary": "#E8DCC8", "secondary_hover": "#DCCEBA", "secondary_pressed": "#D0C0AC",
                "background": "#E8F8F5",
                "text": "#384A50"
            },
            # 5. 抹茶拿铁
            {
                "name": "抹茶拿铁",
                "normal_start": "#B8E6B8", "normal_end": "#E8E0C8",
                "normal_hover": "#E8E0C8", "normal_pressed": "#A0CCA0",
                "active1_start": "#FFB7A5", "active1_end": "#FFD8C8",
                "active1_hover": "#FFD8C8", "active1_pressed": "#E8A08A",
                "active2_start": "#A0C4FF", "active2_end": "#BDB2FF",
                "active2_hover": "#BDB2FF", "active2_pressed": "#8AA8E0",
                "secondary": "#D5D0C0", "secondary_hover": "#C9C4B0", "secondary_pressed": "#BDB8A0",
                "background": "#EAFAF1",
                "text": "#3A4530"
            },
            # 6. 海洋泡沫
            {
                "name": "海洋泡沫",
                "normal_start": "#A1E8D6", "normal_end": "#A1C4FD",
                "normal_hover": "#A1C4FD", "normal_pressed": "#88CCB8",
                "active1_start": "#F7A1C4", "active1_end": "#D8B4E2",
                "active1_hover": "#D8B4E2", "active1_pressed": "#E088AA",
                "active2_start": "#FFD180", "active2_end": "#FFAB91",
                "active2_hover": "#FFAB91", "active2_pressed": "#E89978",
                "secondary": "#D5DCE0", "secondary_hover": "#C0C8D0", "secondary_pressed": "#ABB4C0",
                "background": "#EBF5FB",
                "text": "#2D424F"
            },
            # 7. 蜜桃乌龙
            {
                "name": "蜜桃乌龙",
                "normal_start": "#FFB7A5", "normal_end": "#FFD8C8",
                "normal_hover": "#FFD8C8", "normal_pressed": "#E8A08A",
                "active1_start": "#A8E6CF", "active1_end": "#D4F0F0",
                "active1_hover": "#D4F0F0", "active1_pressed": "#88CCB8",
                "active2_start": "#55EFC4", "active2_end": "#81ECEC",
                "active2_hover": "#81ECEC", "active2_pressed": "#4DD4B0",
                "secondary": "#F0E0D0", "secondary_hover": "#E4D0C0", "secondary_pressed": "#D8C0B0",
                "background": "#FDEDEC",
                "text": "#4A3432"
            },
            # 8. 柠檬汽水
            {
                "name": "柠檬汽水",
                "normal_start": "#FFF5B2", "normal_end": "#FFDAC1",
                "normal_hover": "#FFDAC1", "normal_pressed": "#E8D89A",
                "active1_start": "#A0C4FF", "active1_end": "#BDB2FF",
                "active1_hover": "#BDB2FF", "active1_pressed": "#88AAE0",
                "active2_start": "#FFB7B7", "active2_end": "#FFDAC1",
                "active2_hover": "#FFDAC1", "active2_pressed": "#E8A0A0",
                "secondary": "#C8D8E8", "secondary_hover": "#B0C4D8", "secondary_pressed": "#98B0C8",
                "background": "#FEF9E7",
                "text": "#4A4028"
            },
            # 9. 玫瑰花园
            {
                "name": "玫瑰花园",
                "normal_start": "#F7A1C4", "normal_end": "#D8B4E2",
                "normal_hover": "#D8B4E2", "normal_pressed": "#E088AA",
                "active1_start": "#A1E8D6", "active1_end": "#A1C4FD",
                "active1_hover": "#A1C4FD", "active1_pressed": "#88CCB8",
                "active2_start": "#FFD180", "active2_end": "#FFAB91",
                "active2_hover": "#FFAB91", "active2_pressed": "#E89978",
                "secondary": "#E8D8E0", "secondary_hover": "#DCC8D0", "secondary_pressed": "#D0B8C0",
                "background": "#FDEDEC",
                "text": "#4A3848"
            },
            # 10. 冰川蓝
            {
                "name": "冰川蓝",
                "normal_start": "#A2D2FF", "normal_end": "#BDB2FF",
                "normal_hover": "#BDB2FF", "normal_pressed": "#88B8E8",
                "active1_start": "#FFD180", "active1_end": "#FFB7B7",
                "active1_hover": "#FFB7B7", "active1_pressed": "#E89978",
                "active2_start": "#A8E6CF", "active2_end": "#D4F0F0",
                "active2_hover": "#D4F0F0", "active2_pressed": "#90CCB8",
                "secondary": "#D5D0D0", "secondary_hover": "#C9C4C4", "secondary_pressed": "#BDB8B8",
                "background": "#D6EAF8",
                "text": "#384850"
            },
            # 11. 樱花物语
            {
                "name": "樱花物语",
                "normal_start": "#FFB7C5", "normal_end": "#FFC8D6",
                "normal_hover": "#FFC8D6", "normal_pressed": "#E8A0B2",
                "active1_start": "#B5EAD7", "active1_end": "#C7E9C0",
                "active1_hover": "#C7E9C0", "active1_pressed": "#9CD4B8",
                "active2_start": "#FFDAC1", "active2_end": "#FFB7B7",
                "active2_hover": "#FFB7B7", "active2_pressed": "#E8A0A0",
                "secondary": "#FFD9E6", "secondary_hover": "#F2C4D4", "secondary_pressed": "#E6B0C2",
                "background": "#FDEDEC",
                "text": "#4A3840"
            },
            # 12. 绿野仙踪
            {
                "name": "绿野仙踪",
                "normal_start": "#A8D5BA", "normal_end": "#C1E1C1",
                "normal_hover": "#C1E1C1", "normal_pressed": "#88BFA0",
                "active1_start": "#FADBD8", "active1_end": "#F5CBA7",
                "active1_hover": "#F5CBA7", "active1_pressed": "#E8B890",
                "active2_start": "#D6EAF8", "active2_end": "#A9CCE3",
                "active2_hover": "#A9CCE3", "active2_pressed": "#88B5D0",
                "secondary": "#D5F5E3", "secondary_hover": "#B8E0C8", "secondary_pressed": "#9CCAB0",
                "background": "#D5F5E3",
                "text": "#2C4A3A"
            },
            # 13. 紫丁香
            {
                "name": "紫丁香",
                "normal_start": "#D7BDE2", "normal_end": "#E8DAEF",
                "normal_hover": "#E8DAEF", "normal_pressed": "#C4A8D0",
                "active1_start": "#FADBD8", "active1_end": "#F5CBA7",
                "active1_hover": "#F5CBA7", "active1_pressed": "#E8B890",
                "active2_start": "#A9DFBF", "active2_end": "#7DCEA0",
                "active2_hover": "#7DCEA0", "active2_pressed": "#60B888",
                "secondary": "#EBDEF0", "secondary_hover": "#D8C8E0", "secondary_pressed": "#C5B2D0",
                "background": "#EBDEF0",
                "text": "#3C2E4A"
            },
            # 14. 杏仁奶
            {
                "name": "杏仁奶",
                "normal_start": "#FAD7A0", "normal_end": "#F8C471",
                "normal_hover": "#F8C471", "normal_pressed": "#E0B060",
                "active1_start": "#A9DFBF", "active1_end": "#7DCEA0",
                "active1_hover": "#7DCEA0", "active1_pressed": "#60B888",
                "active2_start": "#AED6F1", "active2_end": "#85C1E9",
                "active2_hover": "#85C1E9", "active2_pressed": "#68AAD4",
                "secondary": "#FDEBD0", "secondary_hover": "#F5D8B8", "secondary_pressed": "#EDC4A0",
                "background": "#FDEBD0",
                "text": "#4A3E2C"
            },
            # 15. 薄荷苏打
            {
                "name": "薄荷苏打",
                "normal_start": "#A3E4D7", "normal_end": "#76D7C4",
                "normal_hover": "#76D7C4", "normal_pressed": "#58C0AC",
                "active1_start": "#FADBD8", "active1_end": "#F5CBA7",
                "active1_hover": "#F5CBA7", "active1_pressed": "#E8B890",
                "active2_start": "#D6EAF8", "active2_end": "#A9CCE3",
                "active2_hover": "#A9CCE3", "active2_pressed": "#88B5D0",
                "secondary": "#D1F2EB", "secondary_hover": "#B8E0D4", "secondary_pressed": "#A0CEBD",
                "background": "#D1F2EB",
                "text": "#2C4A44"
            },
            # 16. 蜜桃粉
            {
                "name": "蜜桃粉",
                "normal_start": "#F5B7B1", "normal_end": "#F1948A",
                "normal_hover": "#F1948A", "normal_pressed": "#D97A70",
                "active1_start": "#A9DFBF", "active1_end": "#7DCEA0",
                "active1_hover": "#7DCEA0", "active1_pressed": "#60B888",
                "active2_start": "#AED6F1", "active2_end": "#85C1E9",
                "active2_hover": "#85C1E9", "active2_pressed": "#68AAD4",
                "secondary": "#FADBD8", "secondary_hover": "#F0C4C0", "secondary_pressed": "#E6ADA8",
                "background": "#FADBD8",
                "text": "#4A302E"
            },
            # ===== 7.8 新增 10 套浅色调（放在内置末尾，旧偏好做偏移迁移） =====
            # 17. 云朵蓝
            {
                "name": "云朵蓝",
                "normal_start": "#BBD8F5", "normal_end": "#D6E7FA",
                "normal_hover": "#D6E7FA", "normal_pressed": "#9FC4E8",
                "active1_start": "#BFE3D0", "active1_end": "#D9F0E4",
                "active1_hover": "#D9F0E4", "active1_pressed": "#A0D0B8",
                "active2_start": "#F6D6C7", "active2_end": "#FBE7DD",
                "active2_hover": "#FBE7DD", "active2_pressed": "#E8BFA8",
                "secondary": "#E4EDF7", "secondary_hover": "#D5E2F0", "secondary_pressed": "#C6D7E8",
                "background": "#F4F8FD", "text": "#2C3E50"
            },
            # 18. 海盐青
            {
                "name": "海盐青",
                "normal_start": "#A8E0D4", "normal_end": "#C9EFE7",
                "normal_hover": "#C9EFE7", "normal_pressed": "#8CCBBE",
                "active1_start": "#F6D6C7", "active1_end": "#FBE7DD",
                "active1_hover": "#FBE7DD", "active1_pressed": "#E8BFA8",
                "active2_start": "#D8C9ED", "active2_end": "#E9DFF6",
                "active2_hover": "#E9DFF6", "active2_pressed": "#C4B0DC",
                "secondary": "#DFF1EC", "secondary_hover": "#CFE6DF", "secondary_pressed": "#BFDAD2",
                "background": "#F2FAF8", "text": "#2D4A46"
            },
            # 19. 奶油杏
            {
                "name": "奶油杏",
                "normal_start": "#F3D2A8", "normal_end": "#F8E3C6",
                "normal_hover": "#F8E3C6", "normal_pressed": "#E0BC8C",
                "active1_start": "#C9E3C1", "active1_end": "#DFF0D9",
                "active1_hover": "#DFF0D9", "active1_pressed": "#B0D0A6",
                "active2_start": "#C6DDF0", "active2_end": "#DEEBF7",
                "active2_hover": "#DEEBF7", "active2_pressed": "#AAC6E0",
                "secondary": "#F4E8D8", "secondary_hover": "#EBDCC8", "secondary_pressed": "#E2D0B8",
                "background": "#FFF9F1", "text": "#4A3B2A"
            },
            # 20. 樱花粉
            {
                "name": "樱花粉",
                "normal_start": "#F6C7D2", "normal_end": "#FBDCE3",
                "normal_hover": "#FBDCE3", "normal_pressed": "#E8AEBE",
                "active1_start": "#CBE3F0", "active1_end": "#E0F0F8",
                "active1_hover": "#E0F0F8", "active1_pressed": "#B0D0E4",
                "active2_start": "#D8E8C8", "active2_end": "#E8F2DE",
                "active2_hover": "#E8F2DE", "active2_pressed": "#C0D6AC",
                "secondary": "#F7E3E8", "secondary_hover": "#F0D4DC", "secondary_pressed": "#E8C5D0",
                "background": "#FFF6F8", "text": "#4B3440"
            },
            # 21. 薄雾紫
            {
                "name": "薄雾紫",
                "normal_start": "#D8C9ED", "normal_end": "#E9DFF6",
                "normal_hover": "#E9DFF6", "normal_pressed": "#C4B0DC",
                "active1_start": "#C6E3D9", "active1_end": "#DFF1EA",
                "active1_hover": "#DFF1EA", "active1_pressed": "#A8D0C2",
                "active2_start": "#F3D8B8", "active2_end": "#FAE8D4",
                "active2_hover": "#FAE8D4", "active2_pressed": "#E0C098",
                "secondary": "#ECE5F6", "secondary_hover": "#E0D6EE", "secondary_pressed": "#D4C7E6",
                "background": "#F8F5FC", "text": "#3E3450"
            },
            # 22. 青提绿
            {
                "name": "青提绿",
                "normal_start": "#BFE0AE", "normal_end": "#D7EDCC",
                "normal_hover": "#D7EDCC", "normal_pressed": "#A4CC90",
                "active1_start": "#F3D8B8", "active1_end": "#FAE8D4",
                "active1_hover": "#FAE8D4", "active1_pressed": "#E0C098",
                "active2_start": "#C6DDF0", "active2_end": "#DEEBF7",
                "active2_hover": "#DEEBF7", "active2_pressed": "#AAC6E0",
                "secondary": "#E2F0DB", "secondary_hover": "#D4E6CA", "secondary_pressed": "#C6DCB9",
                "background": "#F5FBF3", "text": "#33452D"
            },
            # 23. 燕麦灰
            {
                "name": "燕麦灰",
                "normal_start": "#DED7CB", "normal_end": "#ECE7DE",
                "normal_hover": "#ECE7DE", "normal_pressed": "#C8BFB0",
                "active1_start": "#C9DCE8", "active1_end": "#E0EDF5",
                "active1_hover": "#E0EDF5", "active1_pressed": "#AAC6D8",
                "active2_start": "#E8D8C8", "active2_end": "#F2E7DC",
                "active2_hover": "#F2E7DC", "active2_pressed": "#D4BEA8",
                "secondary": "#EDE9E1", "secondary_hover": "#E2DDD2", "secondary_pressed": "#D7D1C3",
                "background": "#FAF9F6", "text": "#3E3A34"
            },
            # 24. 海风薄荷
            {
                "name": "海风薄荷",
                "normal_start": "#B9E6D8", "normal_end": "#D4F2E9",
                "normal_hover": "#D4F2E9", "normal_pressed": "#9CD2C2",
                "active1_start": "#F4D3D0", "active1_end": "#FBE5E3",
                "active1_hover": "#FBE5E3", "active1_pressed": "#E0B8B4",
                "active2_start": "#D8D0E6", "active2_end": "#E9E3F2",
                "active2_hover": "#E9E3F2", "active2_pressed": "#C4B8D8",
                "secondary": "#DDF2EC", "secondary_hover": "#CCE8E0", "secondary_pressed": "#BBDED4",
                "background": "#F3FBF9", "text": "#2F4742"
            },
            # 25. 香槟金
            {
                "name": "香槟金",
                "normal_start": "#E9D7B0", "normal_end": "#F3E7CD",
                "normal_hover": "#F3E7CD", "normal_pressed": "#D4BE90",
                "active1_start": "#C9DDD0", "active1_end": "#E0EEE5",
                "active1_hover": "#E0EEE5", "active1_pressed": "#AAC8B6",
                "active2_start": "#D8C9ED", "active2_end": "#E9DFF6",
                "active2_hover": "#E9DFF6", "active2_pressed": "#C4B0DC",
                "secondary": "#F1E9D8", "secondary_hover": "#E8DEC8", "secondary_pressed": "#DFD3B8",
                "background": "#FDFBF5", "text": "#4A4130"
            },
            # 26. 雾霾蓝
            {
                "name": "雾霾蓝",
                "normal_start": "#C3D2E3", "normal_end": "#DAE4EF",
                "normal_hover": "#DAE4EF", "normal_pressed": "#A8BCD2",
                "active1_start": "#D8D0E6", "active1_end": "#E9E3F2",
                "active1_hover": "#E9E3F2", "active1_pressed": "#C4B8D8",
                "active2_start": "#C9DDD0", "active2_end": "#E0EEE5",
                "active2_hover": "#E0EEE5", "active2_pressed": "#AAC8B6",
                "secondary": "#E3E9F0", "secondary_hover": "#D6DEE8", "secondary_pressed": "#C9D3E0",
                "background": "#F6F8FB", "text": "#34404F"
            }
        ]

        self._custom_themes: List[Dict] = []
        self._preferences: Dict[str, Any] = {}
        self._current_index = 0
        self._current = None
        self._all_themes: List[Dict] = []

        # 自定义字体族名（默认宋体）
        self._font_family = "SimSun"
        # 字体粗细：'light', 'medium', 'bold'
        self._font_weight = "bold"

        self._load_preferences()
        self._rebuild_all_themes()
        self._set_default_current()

    # ---------- 字体管理 ----------
    def set_custom_font_family(self, family: str):
        """设置自定义字体族名（瘦金体）"""
        self._font_family = family

    def set_font_weight(self, weight: str):
        """设置字体粗细：'light', 'medium', 'bold'"""
        if weight in ("light", "medium", "bold"):
            self._font_weight = weight
            # 保存到配置
            config_mgr = ConfigManager()
            config_mgr.set_font_weight(weight)

    def get_font_weight(self) -> str:
        """获取当前字体粗细设置"""
        return self._font_weight

    def _get_qfont_weight(self) -> int:
        """将字符串映射为 QFont 权重值，使用极端值确保差异明显"""
        mapping = {
            "light": QFont.Thin,      # 0
            "medium": QFont.Normal,   # 50
            "bold": QFont.Black       # 87
        }
        return mapping.get(self._font_weight, QFont.Normal)

    def get_font(self, size: int, weight: int = None) -> QFont:
        """
        返回自定义字体（瘦金体）
        :param size: 字体大小
        :param weight: 如果指定则使用该权重，否则使用配置的粗细
        """
        if weight is None:
            weight = self._get_qfont_weight()
        return QFont(self._font_family, size, weight)

    # ---------- 内部方法 ----------
    def _load_preferences(self):
        config_mgr = ConfigManager()
        self._preferences = config_mgr.get_theme_preferences()
        # 7.8：内置主题从 16 套扩到 26 套。旧配置里的数字 key 是按旧下标存的，
        # 需要整体后移 10 位，否则自定义主题的启用/权重会错位。
        if self._preferences.get("theme_schema", 1) < 2:
            legacy_builtin = 16
            extra = len(self._builtin_themes) - legacy_builtin
            shifted = {}
            for key, value in list(self._preferences.items()):
                if key in ("custom_themes", "font_weight", "theme_schema"):
                    shifted[key] = value
                elif key.isdigit() and int(key) >= legacy_builtin:
                    shifted[str(int(key) + extra)] = value
                else:
                    shifted[key] = value
            self._preferences = shifted
            self._preferences["theme_schema"] = 2
            config_mgr.set_theme_preferences(self._preferences)

        # 加载字体粗细
        self._font_weight = self._preferences.get("font_weight", "medium")
        self._custom_themes = self._preferences.get("custom_themes", [])
        valid_keys = [str(i) for i in range(len(self._builtin_themes) + len(self._custom_themes))]
        for key in list(self._preferences.keys()):
            if key not in valid_keys and key not in (
                "custom_themes", "font_weight", "theme_schema"
            ):
                del self._preferences[key]
        for idx, theme in enumerate(self._custom_themes):
            if "name" not in theme:
                theme["name"] = f"自定义 {idx+1}"

    def _save_preferences(self):
        config_mgr = ConfigManager()
        self._preferences["custom_themes"] = self._custom_themes
        self._preferences["font_weight"] = self._font_weight
        self._preferences.setdefault("theme_schema", 2)
        config_mgr.set_theme_preferences(self._preferences)

    def _rebuild_all_themes(self):
        self._all_themes = self._builtin_themes + self._custom_themes

    def _set_default_current(self):
        for i, theme in enumerate(self._all_themes):
            pref = self._preferences.get(str(i), {})
            if pref.get("enabled", True):
                self._current_index = i
                self._current = theme
                return
        if self._all_themes:
            self._current_index = 0
            self._current = self._all_themes[0]
            self._preferences["0"] = {"enabled": True, "weight": 1}
            self._save_preferences()

    def _rebuild_preferences_after_deletion(self):
        new_prefs = {"font_weight": self._font_weight,
                     "theme_schema": self._preferences.get("theme_schema", 2)}
        for i in range(len(self._builtin_themes)):
            key = str(i)
            if key in self._preferences:
                new_prefs[key] = self._preferences[key]
            else:
                new_prefs[key] = {"enabled": True, "weight": 1}
        for j in range(len(self._custom_themes)):
            new_key = str(len(self._builtin_themes) + j)
            new_prefs[new_key] = {"enabled": True, "weight": 1}
        self._preferences = new_prefs
        self._save_preferences()
        self._set_default_current()

    # ---------- 外部接口 ----------
    def get_all_themes(self) -> List[Dict]:
        return self._all_themes.copy()

    def get_theme_preference(self, index: int) -> Dict[str, Any]:
        pref = self._preferences.get(str(index), {})
        if "enabled" not in pref:
            pref["enabled"] = True
        if "weight" not in pref:
            pref["weight"] = 1
        return pref

    def set_theme_preference(self, index: int, enabled: bool, weight: int):
        if index < 0 or index >= len(self._all_themes):
            return
        key = str(index)
        self._preferences[key] = {"enabled": enabled, "weight": max(1, weight)}
        self._save_preferences()
        if index == self._current_index and not enabled:
            self._set_default_current()
            self.theme_changed.emit()

    def add_custom_theme(self, theme_data: Dict) -> int:
        if "name" not in theme_data:
            theme_data["name"] = f"自定义 {len(self._custom_themes)+1}"
        theme_data["is_custom"] = True
        self._custom_themes.append(theme_data)
        self._save_preferences()
        self._rebuild_all_themes()
        new_index = len(self._builtin_themes) + len(self._custom_themes) - 1
        self.set_theme_preference(new_index, True, 1)
        return new_index

    def delete_custom_theme(self, index: int):
        if index < len(self._builtin_themes):
            return
        custom_idx = index - len(self._builtin_themes)
        if 0 <= custom_idx < len(self._custom_themes):
            del self._custom_themes[custom_idx]
            self._save_preferences()
            self._preferences.pop(str(index), None)
            self._rebuild_all_themes()
            if self._current_index == index:
                self._set_default_current()
                self.theme_changed.emit()
            self._rebuild_preferences_after_deletion()

    def get_current_theme(self) -> Dict:
        return self._current

    # ================= settings.py 需要的方法 =================
    def get_background_color(self) -> str:
        return self._current['background']

    def get_text_color(self) -> str:
        return self._current['text']

    def get_primary_color(self) -> str:
        return self._current['normal_start']

    def get_primary_hover(self) -> str:
        return self._current['normal_hover']

    def get_primary_pressed(self) -> str:
        return self._current['normal_pressed']

    # ================= 其他 =================
    def set_current_theme_by_index(self, index: int):
        if 0 <= index < len(self._all_themes):
            self._current_index = index
            self._current = self._all_themes[index]
            self.theme_changed.emit()

    def randomize_theme(self) -> None:
        candidates = []
        weights = []
        for i, theme in enumerate(self._all_themes):
            pref = self.get_theme_preference(i)
            if pref["enabled"]:
                candidates.append(i)
                weights.append(pref["weight"])
        if not candidates:
            for i in range(len(self._all_themes)):
                self.set_theme_preference(i, True, 1)
            candidates = list(range(len(self._all_themes)))
            weights = [1] * len(candidates)

        total = sum(weights)
        r = random.randint(1, total)
        acc = 0
        chosen = candidates[-1]
        for idx, w in zip(candidates, weights):
            acc += w
            if r <= acc:
                chosen = idx
                break

        if chosen != self._current_index:
            self._current_index = chosen
            self._current = self._all_themes[chosen]
            self.theme_changed.emit()

    # ---------- QSS 样式生成 ----------
    def get_normal_btn_style(self, direction: Tuple[int, int, int, int] = (0, 0, 1, 1)) -> str:
        c = self._current
        x1, y1, x2, y2 = direction
        return f"""
            QPushButton {{
                background: qlineargradient(x1:{x1}, y1:{y1}, x2:{x2}, y2:{y2},
                                            stop:0 {c['normal_start']}, stop:1 {c['normal_end']});
                color: {c['text']};
                border: 1px solid rgba(255,255,255,0.25);
                border-radius: 5px;
            }}
            QPushButton:hover {{
                background: qlineargradient(x1:{x1}, y1:{y1}, x2:{x2}, y2:{y2},
                                            stop:0 {c['normal_hover']}, stop:1 {c['normal_start']});
            }}
            QPushButton:pressed {{
                background: {c['normal_pressed']};
                border: 1px solid rgba(0,0,0,0.05);
            }}
            QPushButton:disabled {{
                background: qlineargradient(x1:{x1}, y1:{y1}, x2:{x2}, y2:{y2},
                                            stop:0 {c['normal_hover']}, stop:1 {c['normal_hover']});
                color: {c['text']}99;
                border: 1px solid rgba(255,255,255,0.1);
            }}
        """

    def get_active_btn_style(self, direction: Tuple[int, int, int, int] = (0, 0, 1, 1), variant: int = 1) -> str:
        c = self._current
        x1, y1, x2, y2 = direction
        # 统一使用 active1 的颜色（variant 参数保留但不再区分）
        start, end, hover, pressed = c['active1_start'], c['active1_end'], c['active1_hover'], c['active1_pressed']
        return f"""
            QPushButton {{
                background: qlineargradient(x1:{x1}, y1:{y1}, x2:{x2}, y2:{y2},
                                            stop:0 {start}, stop:1 {end});
                color: {c['text']};
                border: 1px solid rgba(255,255,255,0.35);
                border-radius: 5px;
            }}
            QPushButton:hover {{
                background: qlineargradient(x1:{x1}, y1:{y1}, x2:{x2}, y2:{y2},
                                            stop:0 {hover}, stop:1 {start});
            }}
            QPushButton:pressed {{
                background: {pressed};
                border: 1px solid rgba(0,0,0,0.05);
            }}
            QPushButton:disabled {{
                background: qlineargradient(x1:{x1}, y1:{y1}, x2:{x2}, y2:{y2},
                                            stop:0 {c['normal_hover']}, stop:1 {c['normal_hover']});
                color: {c['text']};
                border: 1px solid rgba(0,0,0,0.05);
            }}
        """

    def get_background_style(self) -> str:
        return f"background-color: {self._current['background']};"

    def get_title_bar_style(self) -> str:
        c = self._current
        return f"""
            QWidget {{
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                                            stop:0 {c['secondary']}, stop:1 {c['secondary_hover']});
            }}
            QLabel {{
                color: {c['text']};
                background-color: rgba(255,255,255,0.2);
                border-radius: 3px;
                padding: 2px 6px;
            }}
        """

    def get_title_label_style(self) -> str:
        c = self._current
        return f"""
            QLabel {{
                color: {c['text']};
                background-color: rgba(255,255,255,0.2);
                border-radius: 3px;
                padding: 2px 6px;
            }}
        """

    def get_label_style(self) -> str:
        return f"color: {self._current['text']};"

    def get_close_btn_style(self) -> str:
        return """
            QPushButton {
                background-color: #E74C3C;
                color: white;
                border: none;
                border-radius: 3px;
            }
            QPushButton:hover {
                background-color: #C0392B;
            }
            QPushButton:pressed {
                background-color: #A93226;
            }
        """

    def get_am_pm_btn_style(self) -> str:
        c = self._current
        return f"""
            QPushButton {{
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                                            stop:0 {c['secondary']}, stop:1 {c['secondary_hover']});
                color: {c['text']};
                border: none;
                border-radius: 5px;
            }}
            QPushButton:hover {{
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                                            stop:0 {c['secondary_hover']}, stop:1 {c['secondary_pressed']});
            }}
            QPushButton:pressed {{
                background: {c['secondary_pressed']};
            }}
        """

    def get_am_pm_label_style(self) -> str:
        c = self._current
        return f"""
            QLabel {{
                background-color: {c['secondary_pressed']};
                color: {c['text']};
                border-radius: 3px;
                padding: 2px 8px;
            }}
        """

    def get_text_edit_style(self) -> str:
        return """
            QTextEdit {
                background-color: rgba(255,255,255,0.8);
                border: 1px solid #ccc;
                border-radius: 5px;
            }
        """

    def get_dark_dialog_stylesheet(self) -> str:
        return """
            QDialog {
                background-color: #1E1E2E;
            }
            QLabel, QCheckBox {
                color: #ddd;
            }
            QComboBox, QDateEdit, QSpinBox {
                color: #ddd;
                background-color: #2A2A3E;
                border: 1px solid #444;
                border-radius: 4px;
                padding: 4px;
            }
            QPushButton {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                                            stop:0 #4A4A7C, stop:1 #3A3A6C);
                color: white;
                border: none;
                border-radius: 6px;
            }
            QPushButton:hover {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                                            stop:0 #5A5A9C, stop:1 #4A4A7C);
            }
            QPushButton:pressed {
                background: #3A3A6C;
            }
        """

    # ================= 网络窗口固定样式（不跟随全局主题） =================
    def apply_admin_style(self, widget):
        """
        应用深色蓝紫色系固定样式到管理员窗口
        深色背景 + 蓝紫色强调 (#7B61FF)
        """
        style = """
        QDialog, QWidget {
            background-color: #1A1A2E;
        }
        QLabel {
            color: #E0E0E8;
            font-family: "Microsoft YaHei";
        }
        QListWidget {
            background-color: #252540;
            border: 1px solid #3D3D6B;
            border-radius: 6px;
            outline: none;
            color: #E0E0E8;
        }
        QListWidget::item {
            padding: 8px 10px;
            border-bottom: 1px solid #2D2D50;
            color: #E0E0E8;
        }
        QListWidget::item:selected {
            background-color: #7B61FF;
            color: white;
        }
        QListWidget::item:hover:!selected {
            background-color: #2D2D50;
        }
        QTextEdit {
            background-color: #252540;
            border: 1px solid #3D3D6B;
            border-radius: 6px;
            font-family: "Microsoft YaHei";
            font-size: 13px;
            color: #E0E0E8;
        }
        QTextEdit:focus {
            border-color: #7B61FF;
        }
        QTextEdit::placeholder {
            color: #8888AA;
        }
        QPushButton {
            background-color: #7B61FF;
            color: white;
            border: none;
            border-radius: 4px;
            padding: 6px 14px;
            font-family: "Microsoft YaHei";
            font-size: 13px;
        }
        QPushButton:hover {
            background-color: #6A4FD1;
        }
        QPushButton:pressed {
            background-color: #5A3FB8;
        }
        QPushButton:disabled {
            background-color: #3D3D6B;
            color: #8888AA;
        }
        QSplitter::handle {
            background-color: #3D3D6B;
            width: 2px;
        }
        QScrollBar:vertical {
            background-color: #1A1A2E;
            width: 10px;
            border-radius: 5px;
        }
        QScrollBar::handle:vertical {
            background-color: #3D3D6B;
            border-radius: 5px;
            min-height: 20px;
        }
        QScrollBar::handle:vertical:hover {
            background-color: #7B61FF;
        }
        QScrollBar:horizontal {
            background-color: #1A1A2E;
            height: 10px;
            border-radius: 5px;
        }
        QScrollBar::handle:horizontal {
            background-color: #3D3D6B;
            border-radius: 5px;
            min-width: 20px;
        }
        QScrollBar::handle:horizontal:hover {
            background-color: #7B61FF;
        }
        QMenu {
            background-color: #252540;
            border: 1px solid #3D3D6B;
            border-radius: 6px;
            padding: 4px;
            color: #E0E0E8;
        }
        QMenu::item {
            padding: 6px 20px;
            border-radius: 4px;
            color: #E0E0E8;
        }
        QMenu::item:selected {
            background-color: #7B61FF;
            color: white;
        }
        QMessageBox QPushButton {
            background-color: #7B61FF;
            color: white;
            border: none;
            border-radius: 4px;
            padding: 6px 20px;
            min-width: 60px;
        }
        QMessageBox QPushButton:hover {
            background-color: #6A4FD1;
        }
        QProgressDialog QPushButton {
            background-color: #7B61FF;
            color: white;
            border: none;
            border-radius: 4px;
            padding: 4px 14px;
        }
        QProgressDialog QPushButton:hover {
            background-color: #6A4FD1;
        }
        QProgressDialog QLabel {
            color: #E0E0E8;
        }
        QProgressDialog {
            background-color: #1A1A2E;
        }
        QFileDialog QPushButton {
            background-color: #7B61FF;
            color: white;
            border: none;
            border-radius: 4px;
            padding: 4px 14px;
        }
        QFileDialog QPushButton:hover {
            background-color: #6A4FD1;
        }
        QFileDialog QLabel {
            color: #E0E0E8;
        }
        QFileDialog {
            background-color: #1A1A2E;
        }
        QComboBox {
            background-color: #252540;
            border: 1px solid #3D3D6B;
            border-radius: 4px;
            padding: 4px;
            color: #E0E0E8;
        }
        QComboBox::drop-down {
            border: none;
        }
        """
        widget.setStyleSheet(style)

    def apply_feedback_style(self, widget):
        """
        应用青蓝色系固定样式到反馈窗口（#40A9FF）
        不跟随全局主题变化，独立配色
        """
        style = """
        QDialog, QWidget {
            background-color: #F0F8FF;
        }
        QLabel {
            color: #1A3A5C;
            font-family: "Microsoft YaHei";
        }
        QTextEdit {
            background-color: white;
            border: 1px solid #B8D8F0;
            border-radius: 6px;
            font-family: "Microsoft YaHei";
            font-size: 13px;
        }
        QTextEdit:focus {
            border-color: #40A9FF;
        }
        QPushButton {
            background-color: #40A9FF;
            color: white;
            border: none;
            border-radius: 4px;
            padding: 6px 14px;
            font-family: "Microsoft YaHei";
            font-size: 13px;
        }
        QPushButton:hover {
            background-color: #2D8FD9;
        }
        QPushButton:pressed {
            background-color: #1A7ABF;
        }
        QPushButton:disabled {
            background-color: #B0D0E8;
            color: #888;
        }
        QScrollBar:vertical {
            background-color: #E8F4FD;
            width: 10px;
            border-radius: 5px;
        }
        QScrollBar::handle:vertical {
            background-color: #B8D8F0;
            border-radius: 5px;
            min-height: 20px;
        }
        QScrollBar::handle:vertical:hover {
            background-color: #40A9FF;
        }
        QScrollBar:horizontal {
            background-color: #E8F4FD;
            height: 10px;
            border-radius: 5px;
        }
        QScrollBar::handle:horizontal {
            background-color: #B8D8F0;
            border-radius: 5px;
            min-width: 20px;
        }
        QScrollBar::handle:horizontal:hover {
            background-color: #40A9FF;
        }
        QMenu {
            background-color: white;
            border: 1px solid #B8D8F0;
            border-radius: 6px;
            padding: 4px;
        }
        QMenu::item {
            padding: 6px 20px;
            border-radius: 4px;
        }
        QMenu::item:selected {
            background-color: #40A9FF;
            color: white;
        }
        QMessageBox QPushButton {
            background-color: #40A9FF;
            color: white;
            border: none;
            border-radius: 4px;
            padding: 6px 20px;
            min-width: 60px;
        }
        QMessageBox QPushButton:hover {
            background-color: #2D8FD9;
        }
        QProgressDialog QPushButton {
            background-color: #40A9FF;
            color: white;
            border: none;
            border-radius: 4px;
            padding: 4px 14px;
        }
        QProgressDialog QPushButton:hover {
            background-color: #2D8FD9;
        }
        """
        widget.setStyleSheet(style)