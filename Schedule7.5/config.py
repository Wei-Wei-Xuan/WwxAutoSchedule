"""
全局配置、常量、默认数据模型
注意：禁止在此处定义任何可变的 global 状态。
"""
from dataclasses import dataclass
from typing import List, Dict, Any, Tuple

# ================= 基础常量 =================
RECOVERY_DELAY_MINUTES = 1  # 下课多少分钟后窗口恢复显示

# ================= 默认放学时间配置（分钟数） =================
DEFAULT_LUNCH_START = 12 * 60 + 50   # 12:50
DEFAULT_LUNCH_END = 13 * 60 + 40     # 13:40
DEFAULT_SCHOOL_OVER = 17 * 60 + 30   # 17:30

# ================= 晚自习默认时间（7.8 新增） =================
# 与 course_time_configs 分开存：白天课程按 class_dir 的"上午/下午"位置映射，
# 晚自习没有课程名映射，只用于显示当前/下一节晚自习和作业窗口。
DEFAULT_EVENING_STUDY_CONFIGS = (
    ("晚自习1", "button_evening_1", "18:50:00", "19:50:00"),
    ("晚自习2", "button_evening_2", "20:00:00", "21:00:00"),
    ("晚自习3", "button_evening_3", "21:00:00", "21:50:00"),
)

# ================= 横条窗口默认外观（7.8 新增，8.0 扩展） =================
DEFAULT_TOPBAR_CONFIG = {
    "height_percent": 5.5,   # 屏幕高度的百分比
    "scale": 1.0,            # 按钮/字体整体缩放
    "opacity": 0.90,         # 静止时不透明度
    "hover_opacity": 0.72,   # 鼠标移上去时降低不透明度（学 ClassIsland）
    "click_through": False,  # 鼠标穿透（开启后横条不可点击，用托盘图标恢复）
    # 8.0：晚自习横条
    "auto_evening_switch": True,  # 晚自习时段自动切换成横版主窗口
    "homework_font_size": 28,     # 作业字幕字号（pt）
    "homework_scroll_speed": 70,  # 作业字幕滚动速度（像素/秒），0=不滚动
    "homework_text_color": "#FFFFFF",  # 作业字幕颜色
}

# ================= 默认数据配置 =================
DEFAULT_COURSE_NAMES: Tuple[str, ...] = (
    "语文", "数学", "英语", "物理", "化学", "生物",
    "历史", "政治", "地理", "音乐", "美术", "体育",
    "信息", "班会", "自习", "阅读", "心理", "社团"
)

DEFAULT_SCREENSAVER_CONFIG: Dict[str, Any] = {
    "enabled": True,
    "idle_timeout_seconds": 300,
    "display_mode": "fullscreen",
    "show_gaokao_zhongkao": True,
    "show_custom_countdowns": True,
    "zhongkao_date": "2028-06-15",
    "gaokao_date": "2028-06-07"
}

# ================= 数据模型 =================
@dataclass
class CourseTimeConfig:
    """课程时间配置数据类"""
    course_name: str
    button_attr: str
    flash_time: str   # 课前闪烁/最小化时间 (hide_time)
    start_time: str   # 课程开始时间
    end_time: str     # 课程结束时间
    recover_time: str = None  # 课后恢复显示时间 (show_time)

    def __post_init__(self):
        """自动计算下课后的恢复显示时间 (recover_time)"""
        if self.end_time and RECOVERY_DELAY_MINUTES > 0:
            try:
                h, m, s = map(int, self.end_time.split(":"))
                total_minutes = h * 60 + m + RECOVERY_DELAY_MINUTES
                new_h = total_minutes // 60
                new_m = total_minutes % 60
                self.recover_time = f"{new_h:02d}:{new_m:02d}:{s:02d}"
            except ValueError:
                self.recover_time = None

# ================= 默认课程时间配置 =================
COURSE_TIME_CONFIGS: Tuple[CourseTimeConfig, ...] = (
    CourseTimeConfig("早读", "button_zaodu", "07:25:00", "07:25:00", "07:50:00"),
    CourseTimeConfig("第1节课", "button_1", "07:55:00", "07:55:00", "08:40:00"),
    CourseTimeConfig("第2节课", "button_2", "08:55:00", "08:50:00", "09:35:00"),
    CourseTimeConfig("第3节课", "button_3", "09:45:00", "09:45:00", "10:30:00"),
    CourseTimeConfig("第4节课", "button_4", "10:40:00", "10:40:00", "11:25:00"),
    CourseTimeConfig("第5节课", "button_5", "11:40:00", "11:30:00", "12:15:00"),
    CourseTimeConfig("第6节课", "button_6", "14:00:00", "14:00:00", "14:45:00"),
    CourseTimeConfig("第7节课", "button_7", "14:55:00", "14:55:00", "15:40:00"),
    CourseTimeConfig("第8节课", "button_8", "15:50:00", "15:50:00", "16:35:00"),
)