"""
core/config_manager.py - 配置管理核心模块
负责统一读写 config.json，单例模式。
新增：主题偏好管理（含字体粗细）、显示星期覆盖、壁纸配置、应用版本管理
增加日志记录
"""
import os
import json
from datetime import datetime
from typing import Dict, Any, Optional
from utils.file_utils import FileUtils
from utils.logger import get_logger


# GitHub 自动更新的默认配置。
# 注意：enabled 默认 True —— 这是"部署到教室后自己会更新"的前提；
# 早期没有仓库时检查会 404，只记日志，不影响使用。
DEFAULT_GITHUB_UPDATE = {
    "enabled": True,
    "repo": "",                  # 空 = 用 version.GITHUB_REPO
    "interval_hours": 0.5,       # 7.8：6 小时 → 30 分钟（用户要求）
    "jitter_minutes": 5,
    "segments": 12,              # 并发分段数；学校出口有限，别太大
    "mode": "download_only",     # download_only | install_now
    "skipped_version": "",
    "last_check_at": "",
    "last_error": "",
    "pending_version": "",
    "auto_time_sync": True,
    "time_sync_task_installed": False,
}


class ConfigManager:
    """配置管理器（单例）"""
    _instance = None
    _config: Dict[str, Any] = {}
    _config_path: str = ""

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    def __init__(self):
        if hasattr(self, '_initialized') and self._initialized:
            return
        self._initialized = True
        self.logger = get_logger(__name__)

        file_utils = FileUtils()
        self._config_path = file_utils.get_config_path()
        self._load_or_create_config()

    def _load_or_create_config(self):
        if os.path.exists(self._config_path):
            try:
                with open(self._config_path, 'r', encoding='utf-8') as f:
                    self._config = json.load(f)
                # 确保必要字段存在
                if "version" not in self._config:
                    self._config["version"] = 1
                if "power_schedule" not in self._config:
                    self._config["power_schedule"] = {"enabled": False, "wake_method": 0, "segments": []}
                if "window_mode" not in self._config:
                    self._config["window_mode"] = "vertical"
                if "theme_preferences" not in self._config:
                    self._config["theme_preferences"] = {"font_weight": "medium"}
                if "font_weight" not in self._config["theme_preferences"]:
                    self._config["theme_preferences"]["font_weight"] = "medium"
                if "display_week_override" not in self._config:
                    self._config["display_week_override"] = 0
                if "display_week_override_date" not in self._config:
                    self._config["display_week_override_date"] = ""
                if "daily_course_changes" not in self._config:
                    self._config["daily_course_changes"] = {"date": "", "changes": []}
                if "weekly_course_changes" not in self._config:
                    self._config["weekly_course_changes"] = {"week_key": "", "changes": []}
                if "topbar" not in self._config or not isinstance(self._config.get("topbar"), dict):
                    from config import DEFAULT_TOPBAR_CONFIG
                    self._config["topbar"] = dict(DEFAULT_TOPBAR_CONFIG)
                else:
                    from config import DEFAULT_TOPBAR_CONFIG
                    for _k, _v in DEFAULT_TOPBAR_CONFIG.items():
                        self._config["topbar"].setdefault(_k, _v)
                if "evening_prompt_disabled" not in self._config:
                    self._config["evening_prompt_disabled"] = False
                if "wallpaper" not in self._config:
                    self._config["wallpaper"] = {
                        "mode": "random",
                        "current_style": "",
                        "last_date": "",
                        "used_indices": [],
                        "text_only": False
                    }
                # 【新增】应用版本号
                if "app_version" not in self._config:
                    self._config["app_version"] = "0.0.0"
                # 【7.6】GitHub 自动更新配置（旧配置缺字段时补齐）
                if "github_update" not in self._config or not isinstance(self._config.get("github_update"), dict):
                    self._config["github_update"] = dict(DEFAULT_GITHUB_UPDATE)
                else:
                    for _k, _v in DEFAULT_GITHUB_UPDATE.items():
                        self._config["github_update"].setdefault(_k, _v)
                # 7.8：老配置里的 6 小时迁移到 30 分钟（只迁移一次，之后尊重用户手动值）
                _gu = self._config.get("github_update", {})
                if not _gu.get("interval_migrated_78"):
                    try:
                        if float(_gu.get("interval_hours") or 0) >= 6:
                            _gu["interval_hours"] = 0.5
                            _gu["jitter_minutes"] = 5
                    except (TypeError, ValueError):
                        _gu["interval_hours"] = 0.5
                    _gu["interval_migrated_78"] = True

                self.logger.info(f"配置文件加载成功：{self._config_path}")
                return
            except (json.JSONDecodeError, Exception) as e:
                self.logger.error(f"配置文件损坏，将重新创建: {e}", exc_info=True)

        self._config = self._get_default_config()
        self._migrate_old_data()
        self._save_config()
        self.logger.info("创建新的默认配置文件")

    def _get_default_config(self) -> Dict[str, Any]:
        return {
            "version": 1,
            "window_mode": "vertical",
            "display_week_override": 0,
            "display_week_override_date": "",
            "daily_course_changes": {"date": "", "changes": []},
            "weekly_course_changes": {"week_key": "", "changes": []},
            "evening_prompt_disabled": False,
            "topbar": {
                "height_percent": 5.5,
                "scale": 1.0,
                "opacity": 0.90,
                "hover_opacity": 0.72,
                "click_through": False,
                "auto_evening_switch": True,
                "homework_font_size": 28,
                "homework_scroll_speed": 70,
                "homework_text_color": "#FFFFFF",
            },
            "window_geometry": {"width": 0, "height": 0, "x": 0, "y": 0, "word_size": 45},
            "screensaver_config": {
                "enabled": True,
                "idle_timeout_seconds": 300,
                "display_mode": "fullscreen",
                "show_gaokao_zhongkao": True,
                "show_custom_countdowns": True,
                "zhongkao_date": "2028-06-15",
                "gaokao_date": "2028-06-07"
            },
            "last_schedule": "",
            "power_schedule": {"enabled": False, "wake_method": 0, "segments": []},
            "theme_preferences": {"font_weight": "medium"},
            "wallpaper": {
                "mode": "random",
                "current_style": "",
                "last_date": "",
                "used_indices": [],
                "text_only": False
            },
            "wallpaper_enabled": True,
            "original_wallpaper": "",
            "class_name": "",
            "manual_admin": {
                "is_set": False,
                "admin_id": "",
                "admin_ip": "",
                "set_time": "",
                "config_version": 0
            },
            # 【新增】应用版本号
            "app_version": "0.0.0",
            # 【7.6】GitHub 自动更新
            "github_update": dict(DEFAULT_GITHUB_UPDATE)
        }

    def _migrate_old_data(self):
        file_utils = FileUtils()
        data_dir = file_utils.get_data_path()

        old_window_path = os.path.join(data_dir, "data_for_auto", "data.json")
        if os.path.exists(old_window_path):
            try:
                with open(old_window_path, 'r', encoding='utf-8') as f:
                    old_data = json.load(f)
                if isinstance(old_data, list) and len(old_data) >= 5:
                    self._config["window_geometry"] = {
                        "width": old_data[0],
                        "height": old_data[1],
                        "x": old_data[2],
                        "y": old_data[3],
                        "word_size": old_data[4]
                    }
                    self.logger.info("已迁移旧窗口配置到 config.json")
            except Exception as e:
                self.logger.error(f"迁移窗口配置失败: {e}", exc_info=True)

        old_last_path = file_utils.get_last_schedule_path()
        if os.path.exists(old_last_path):
            try:
                with open(old_last_path, 'r', encoding='utf-8') as f:
                    old_data = json.load(f)
                if isinstance(old_data, dict) and "last_schedule_path" in old_data:
                    self._config["last_schedule"] = old_data["last_schedule_path"]
                    self.logger.info("已迁移最后课表路径到 config.json")
            except Exception as e:
                self.logger.error(f"迁移 last_schedule_path 失败: {e}", exc_info=True)

    def get_config(self) -> Dict[str, Any]:
        return self._config.copy()

    def get(self, key: str, default: Any = None) -> Any:
        keys = key.split('.')
        value = self._config
        for k in keys:
            if isinstance(value, dict) and k in value:
                value = value[k]
            else:
                return default
        return value

    def update(self, updates: Dict[str, Any]) -> bool:
        try:
            def deep_update(d, u):
                for k, v in u.items():
                    if isinstance(v, dict) and k in d and isinstance(d[k], dict):
                        deep_update(d[k], v)
                    else:
                        d[k] = v
            deep_update(self._config, updates)
            self._config["version"] = 1
            self._save_config()
            return True
        except Exception as e:
            self.logger.error(f"更新配置失败: {e}", exc_info=True)
            return False

    def _save_config(self):
        try:
            os.makedirs(os.path.dirname(self._config_path), exist_ok=True)
            with open(self._config_path, 'w', encoding='utf-8') as f:
                json.dump(self._config, f, ensure_ascii=False, indent=4)
        except Exception as e:
            self.logger.error(f"保存配置文件失败: {e}", exc_info=True)

    # ================= 主题偏好 =================
    def get_theme_preferences(self) -> Dict[str, Any]:
        return self.get("theme_preferences", {"font_weight": "medium"})

    def set_theme_preferences(self, prefs: Dict[str, Any]) -> bool:
        return self.update({"theme_preferences": prefs})

    # ================= 字体粗细快捷方法 =================
    def get_font_weight(self) -> str:
        prefs = self.get_theme_preferences()
        return prefs.get("font_weight", "medium")

    def set_font_weight(self, weight: str) -> bool:
        if weight not in ("light", "medium", "bold"):
            return False
        prefs = self.get_theme_preferences()
        prefs["font_weight"] = weight
        return self.set_theme_preferences(prefs)

    # ================= 显示星期覆盖 =================
    def get_display_week_override(self) -> tuple:
        week = self.get("display_week_override", 0)
        date_str = self.get("display_week_override_date", "")
        if week == 0:
            return 0, False
        if not date_str:
            return week, False
        try:
            saved_date = datetime.strptime(date_str, "%Y-%m-%d").date()
            today = datetime.now().date()
            if saved_date == today:
                return week, True
            else:
                self.clear_display_week_override()
                return 0, False
        except ValueError:
            self.clear_display_week_override()
            return 0, False

    def set_display_week_override(self, week: int) -> bool:
        if week < 0 or week > 7:
            return False
        if week == 0:
            return self.clear_display_week_override()
        today = datetime.now().strftime("%Y-%m-%d")
        return self.update({
            "display_week_override": week,
            "display_week_override_date": today
        })

    def clear_display_week_override(self) -> bool:
        return self.update({
            "display_week_override": 0,
            "display_week_override_date": ""
        })

    # ================= 当日换课覆盖（"仅更换当天"） =================
    # 与课表文件里的 class_dir 基线物理隔离：只存"今天"的改动，
    # 日期一变就自动作废，永远不会污染用户的课表 JSON。

    def get_daily_changes(self) -> list:
        """返回今天的换课覆盖列表；日期不是今天就自动清空并返回空列表。"""
        try:
            data = self.get("daily_course_changes", {})
            if not isinstance(data, dict):
                return []
            today = datetime.now().strftime("%Y-%m-%d")
            if data.get("date") != today:
                if data.get("changes"):
                    self.clear_daily_changes()
                return []
            changes = data.get("changes", [])
            return changes if isinstance(changes, list) else []
        except Exception as e:
            self.logger.error(f"读取当日换课覆盖失败: {e}", exc_info=True)
            return []

    def add_daily_change(self, weekday: int, old_name: str, new_name: str,
                         is_even_week: bool, index: int = None) -> bool:
        """追加一条"仅当天"的换课记录（当天内重启仍然有效）。

        index 是班级列表里的绝对下标（0=早读）。7.8 起优先按位置改，
        同名课程（一天两节语文）不会再把第一节改掉。
        """
        try:
            changes = self.get_daily_changes()
            item = {
                "weekday": int(weekday),
                "old": old_name,
                "new": new_name,
                "even": bool(is_even_week)
            }
            if index is not None:
                item["index"] = int(index)
            changes.append(item)
            today = datetime.now().strftime("%Y-%m-%d")
            return self.update({
                "daily_course_changes": {"date": today, "changes": changes}
            })
        except Exception as e:
            self.logger.error(f"写入当日换课覆盖失败: {e}", exc_info=True)
            return False

    def clear_daily_changes(self) -> bool:
        return self.update({"daily_course_changes": {"date": "", "changes": []}})

    # ================= 本周换课覆盖（"本周调课"） =================
    # 与"仅当天"分开：日期（周）变了才作废，适合"周三数学和周五英语换一下，
    # 只持续本周"的场景。课表文件本身不动。
    @staticmethod
    def current_week_key(dt: datetime = None) -> str:
        dt = dt or datetime.now()
        iso = dt.isocalendar()
        return f"{iso[0]}-W{iso[1]:02d}"

    def get_weekly_changes(self, week_key: str = None) -> list:
        try:
            data = self.get("weekly_course_changes", {})
            if not isinstance(data, dict):
                return []
            key = week_key or self.current_week_key()
            if data.get("week_key") != key:
                if data.get("changes"):
                    self.clear_weekly_changes()
                return []
            changes = data.get("changes", [])
            return changes if isinstance(changes, list) else []
        except Exception as e:
            self.logger.error(f"读取本周换课覆盖失败: {e}", exc_info=True)
            return []

    def add_weekly_change(self, weekday: int, old_name: str, new_name: str,
                          is_even_week: bool, index: int = None,
                          week_key: str = None) -> bool:
        try:
            key = week_key or self.current_week_key()
            changes = self.get_weekly_changes(key)
            item = {
                "weekday": int(weekday),
                "old": old_name,
                "new": new_name,
                "even": bool(is_even_week),
            }
            if index is not None:
                item["index"] = int(index)
            changes.append(item)
            return self.update({
                "weekly_course_changes": {"week_key": key, "changes": changes}
            })
        except Exception as e:
            self.logger.error(f"写入本周换课覆盖失败: {e}", exc_info=True)
            return False

    def clear_weekly_changes(self) -> bool:
        return self.update({"weekly_course_changes": {"week_key": "", "changes": []}})

    def clear_weekly_changes_if_needed(self) -> bool:
        """跨周时清空；返回是否真的清空了。"""
        try:
            data = self.get("weekly_course_changes", {})
            if not isinstance(data, dict) or not data.get("changes"):
                return False
            if data.get("week_key") == self.current_week_key():
                return False
            self.clear_weekly_changes()
            return True
        except Exception:
            return False

    # ================= 横条窗口外观 =================
    def get_topbar_config(self) -> Dict[str, Any]:
        from config import DEFAULT_TOPBAR_CONFIG
        cfg = self.get("topbar", {})
        merged = dict(DEFAULT_TOPBAR_CONFIG)
        if isinstance(cfg, dict):
            merged.update(cfg)
        return merged

    def set_topbar_config(self, **updates) -> bool:
        if not updates:
            return True
        return self.update({"topbar": updates})

    # ================= 壁纸配置 =================
    def get_wallpaper_config(self) -> Dict[str, Any]:
        config = self.get("wallpaper", {})
        if "mode" not in config:
            config["mode"] = "random"
        if "current_style" not in config:
            config["current_style"] = ""
        if "last_date" not in config:
            config["last_date"] = ""
        if "used_indices" not in config:
            config["used_indices"] = []
        if "text_only" not in config:
            config["text_only"] = False
        return config

    def set_wallpaper_mode(self, mode: str) -> bool:
        current_config = self.get_wallpaper_config()
        current_config["mode"] = mode
        if mode != "random":
            current_config["current_style"] = mode
            current_config["last_date"] = ""
            current_config["used_indices"] = []
        return self.update({"wallpaper": current_config})

    def update_wallpaper_state(self, style: str, used_indices: list, last_date: str) -> bool:
        current_config = self.get_wallpaper_config()
        current_config["current_style"] = style
        current_config["used_indices"] = used_indices
        current_config["last_date"] = last_date
        return self.update({"wallpaper": current_config})

    # ================= 壁纸开关 =================
    def is_wallpaper_enabled(self) -> bool:
        return self.get("wallpaper_enabled", True)

    def set_wallpaper_enabled(self, enabled: bool) -> bool:
        return self.update({"wallpaper_enabled": enabled})

    # ================= 原始壁纸 =================
    def get_original_wallpaper(self) -> str:
        return self.get("original_wallpaper", "")

    def set_original_wallpaper(self, path: str) -> bool:
        return self.update({"original_wallpaper": path})

    # ================= 班级名称 =================
    def get_class_name(self) -> str:
        return self.get("class_name", "")

    def set_class_name(self, name: str) -> bool:
        return self.update({"class_name": name})

    # ================= 壁纸文字渲染模式 =================
    def is_wallpaper_text_only(self) -> bool:
        config = self.get_wallpaper_config()
        return config.get("text_only", False)

    def set_wallpaper_text_only(self, enabled: bool) -> bool:
        config = self.get_wallpaper_config()
        config["text_only"] = enabled
        return self.update({"wallpaper": config})

    # ================= 原有快捷方法 =================
    def get_window_geometry(self):
        return self.get("window_geometry", {})

    def set_window_geometry(self, width, height, x, y, word_size):
        return self.update({
            "window_geometry": {"width": width, "height": height, "x": x, "y": y, "word_size": word_size}
        })

    def get_screensaver_config(self):
        return self.get("screensaver_config", {})

    def set_screensaver_config(self, config: Dict):
        return self.update({"screensaver_config": config})

    def get_last_schedule(self):
        return self.get("last_schedule", "")

    def set_last_schedule(self, path: str):
        return self.update({"last_schedule": path})

    def get_power_schedule(self) -> Dict[str, Any]:
        return self.get("power_schedule", {"enabled": False, "wake_method": 0, "segments": []})

    def set_power_schedule(self, config: Dict[str, Any]) -> bool:
        if "enabled" not in config:
            config["enabled"] = False
        if "wake_method" not in config:
            config["wake_method"] = 0
        if "segments" not in config:
            config["segments"] = []
        return self.update({"power_schedule": config})

    def get_window_mode(self) -> str:
        return self.get("window_mode", "vertical")

    def set_window_mode(self, mode: str) -> bool:
        if mode not in ("vertical", "topbar"):
            return False
        return self.update({"window_mode": mode})

    # ================= 手动管理员配置 =================
    def get_manual_admin(self) -> dict:
        """获取手动设置的管理员信息"""
        return self.get("manual_admin", {})

    def set_manual_admin(self, admin_id: str, admin_ip: str) -> bool:
        """设置手动管理员（同时 config_version += 1）"""
        current = self.get_manual_admin()
        new_version = current.get("config_version", 0) + 1
        return self.update({
            "manual_admin": {
                "is_set": True,
                "admin_id": admin_id,
                "admin_ip": admin_ip,
                "set_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "config_version": new_version
            }
        })

    def clear_manual_admin(self) -> bool:
        """清除手动管理员设置（同时 config_version += 1）"""
        current = self.get_manual_admin()
        new_version = current.get("config_version", 0) + 1
        return self.update({
            "manual_admin": {
                "is_set": False,
                "admin_id": "",
                "admin_ip": "",
                "set_time": "",
                "config_version": new_version
            }
        })

    def get_config_version(self) -> int:
        """获取当前配置版本号"""
        return self.get("manual_admin", {}).get("config_version", 0)

    # ================= 【新增】应用版本管理 =================
    def get_app_version(self) -> str:
        """获取当前程序版本号"""
        return self.get("app_version", "0.0.0")

    def set_app_version(self, version: str) -> bool:
        """设置当前程序版本号"""
        if not version or not version.strip():
            return False
        return self.update({"app_version": version.strip()})

    # ================= 【7.6】GitHub 自动更新 =================
    def get_github_update(self) -> Dict[str, Any]:
        """返回补齐默认值后的 GitHub 更新配置（不会写盘）。"""
        cfg = self.get("github_update", {})
        merged = dict(DEFAULT_GITHUB_UPDATE)
        if isinstance(cfg, dict):
            merged.update(cfg)
        return merged

    def set_github_update(self, **updates) -> bool:
        """局部更新 GitHub 更新配置（只覆盖传入的键）。"""
        if not updates:
            return True
        return self.update({"github_update": updates})