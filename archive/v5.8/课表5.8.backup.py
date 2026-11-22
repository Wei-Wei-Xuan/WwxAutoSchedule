"""
课表5.8 — 智能交互与功能优化升级
在5.5版本基础上修复与优化
2026-6-15
"""


import sys
import os
import json
import subprocess
from subprocess import CalledProcessError
from dataclasses import dataclass
from typing import List
from PyQt5.QtWidgets import *
from PyQt5.QtCore import *
from PyQt5.QtGui import *
import random
from datetime import datetime, timedelta, time
import time
import ctypes
import webbrowser
import winreg
import requests
import threading
import re
import pyaudio
import numpy as np
from scipy.fftpack import fft
import joblib

# ================= 可配置参数 =================
RECOVERY_DELAY_MINUTES = 1  # 下课多少分钟后窗口出现
HaveUserUse = True

# ====================== 唤醒模型配置 ======================
MODEL_PATH = "kebiao_model.pkl"  # 改成你模型的真实路径
CHUNK = 1024
FORMAT = pyaudio.paInt16
CHANNELS = 1
RATE = 16000
RECORD_SECONDS = 1
# ==========================================================


# ==============================================

@dataclass
class CourseTimeConfig:
    """课程时间配置"""
    course_name: str
    button_attr: str
    flash_time: str
    start_time: str
    recover_time: str = None

    def __post_init__(self):
        if self.start_time and RECOVERY_DELAY_MINUTES > 0:
            h, m, s = map(int, self.start_time.split(":"))
            total_minutes = h * 60 + m + RECOVERY_DELAY_MINUTES
            new_h = total_minutes // 60
            new_m = total_minutes % 60
            self.recover_time = f"{new_h:02d}:{new_m:02d}:{s:02d}"

COURSE_TIME_CONFIGS: List[CourseTimeConfig] = [
    CourseTimeConfig("早读", "button_zaodu", "07:25:00", "07:50:00"),
    CourseTimeConfig("第1节课", "button_1", "07:55:00", "08:40:00"),
    CourseTimeConfig("第2节课", "button_2", "08:55:00", "09:35:00"),
    CourseTimeConfig("第3节课", "button_3", "09:45:00", "10:30:00"),
    CourseTimeConfig("第4节课", "button_4", "10:40:00", "11:25:00"),
    CourseTimeConfig("第5节课", "button_5", "11:40:00", "12:25:00"),
    CourseTimeConfig("第6节课", "button_6", "14:00:00", "14:45:00"),
    CourseTimeConfig("第7节课", "button_7", "14:55:00", "15:40:00"),
    CourseTimeConfig("第8节课", "button_8", "15:50:00", "16:35:00"),
]


class BaseWindow:
    def _get_resource_path(self, relative_path):
        """获取资源文件路径（支持打包后运行）"""
        if getattr(sys, 'frozen', False):
            base_path = sys._MEIPASS
        else:
            base_path = os.path.abspath(".")
        return os.path.join(base_path, relative_path)

    def _get_data_path(self, relative_path="", see_and_create=True):
        """
        获取 AppData 下的课表数据路径，自动创建文件夹
        路径：C:\\Users\\<用户名>\\AppData\\Roaming\\WwxAutoSchedule\\[relative_path]
        """
        global HaveUserUse

        if sys.platform == "win32":
            appdata_root = os.getenv("APPDATA")
        else:
            appdata_root = os.path.join(os.path.expanduser("~"), ".config")
        app_data_folder = "WwxAutoSchedule"
        base_data_path = os.path.join(appdata_root, app_data_folder)
        # 用于初次使用的引导
        if see_and_create:
            os.makedirs(base_data_path, exist_ok=True)
            if relative_path:
                return os.path.join(base_data_path, relative_path)
            else:
                return base_data_path
        else:
            if not os.path.exists(base_data_path):
                print("未创建 AppData 文件夹，将引导用户操作")
                HaveUserUse = False


    # ========== 加载课表JSON的方法 ==========
    def load_schedule_from_json(self, json_filename="schedule.json"):
        """
        从程序同目录的配置文件读取历史课表路径并加载，无效时引导用户创建/导入
        :param json_filename: 默认课表文件名
        :return: tuple (all_class_name_list, class_dir, class_timeTable, course_time_configs) 或 None
        """
        # 1. 修正配置文件路径：程序同目录下的 last_schedule_path.json
        data_dir_path = self._get_data_path()  # 修复：原 base_window 改为 self（当前实例）
        last_schedule_path = os.path.join(data_dir_path, "last_schedule_path.json")  # 修复：用 os.path.join 兼容跨平台
        last_schedule_config = last_schedule_path
        last_schedule_path = None  # 初始化历史路径为 None

        # 2. 检查配置文件是否存在及内容有效性
        if os.path.exists(last_schedule_config):
            # 处理空文件情况
            if os.path.getsize(last_schedule_config) == 0:
                print("last_schedule_path.json 为空，将引导用户操作")
            else:
                try:
                    with open(last_schedule_config, 'r', encoding='utf-8') as f:
                        config_data = json.load(f)
                    # 严格检查必要键是否存在
                    if "last_schedule_path" in config_data:
                        last_schedule_path = config_data["last_schedule_path"]
                        print(f"读取到历史课表路径：{last_schedule_path}")
                    else:
                        print("last_schedule_path.json 缺少必要字段，将引导用户操作")
                except json.JSONDecodeError:
                    print("last_schedule_path.json 格式错误，将引导用户操作")
                except Exception as e:
                    print(f"读取配置文件失败：{str(e)}，将引导用户操作")

        # 3. 验证历史路径并加载课表
        if last_schedule_path and os.path.exists(last_schedule_path):
            try:
                with open(last_schedule_path, 'r', encoding='utf-8') as f:
                    data = json.load(f)

                class_name = data.get('class_name', '初一2班')
                class_name = re.findall(r'\d+',class_name)[0]
                # 解包核心数据并验证
                all_class_name_list = data.get('all_class_name_list', [])
                class_dir = {int(week_str): courses for week_str, courses in data.get('class_dir', {}).items()}
                class_timeTable = data.get('class_timeTable', {})
                # 关键：提取 course_time_configs（包含 hide_time/show_time）
                course_time_configs = data.get('course_time_configs', [])  # 新增：读取课程时间配置
                # 新增：单双周支持
                semester_start = data.get('semester_start_monday', None)
                class_dir_even_raw = data.get('class_dir_even', {})
                class_dir_even = {int(k): v for k, v in class_dir_even_raw.items()} if class_dir_even_raw else {}
                # 新增：屏保配置
                screensaver_config = data.get('screensaver_config', dict(DEFAULT_SCREENSAVER_CONFIG))
                # 合并默认值（确保新字段存在）
                for key, val in DEFAULT_SCREENSAVER_CONFIG.items():
                    screensaver_config.setdefault(key, val)

                # 旧格式检测：缺少单双周字段时提示升级
                if semester_start is None and not class_dir_even_raw:
                    reply = QMessageBox.question(
                        None, "课表格式升级",
                        "检测到旧版课表格式，不含单双周功能。\n\n"
                        "是否现在升级为单双周格式？\n"
                        "- 选择「是」：将设置学期起始周一，您可后续录入双周课表\n"
                        "- 选择「否」：将使用现有课表作为单周课表，双周共用",
                        QMessageBox.Yes | QMessageBox.No
                    )
                    if reply == QMessageBox.Yes:
                        date_str, ok = QInputDialog.getText(
                            None, "设置学期起始日",
                            "请输入学期起始周一日期 (YYYY-MM-DD)：",
                            text=datetime.now().strftime("%Y-%m-%d")
                        )
                        if ok and date_str:
                            semester_start = date_str

                # 检查必要字段完整性（新增 course_time_configs 非空校验）
                if not all([all_class_name_list, class_dir, class_timeTable, course_time_configs]):
                    raise ValueError("课表文件缺少必要字段（all_class_name_list / class_dir / class_timeTable / course_time_configs）")
                #  返回 8 个变量：原 7 个 + screensaver_config
                return all_class_name_list, class_dir, class_timeTable, course_time_configs, class_name, semester_start, class_dir_even, screensaver_config
            except FileNotFoundError:
                print(f"历史课表文件不存在：{last_schedule_path}")
            except json.JSONDecodeError:
                print(f"历史课表文件格式错误：{last_schedule_path}")
            except ValueError as e:
                print(f"课表数据无效：{str(e)}")
            except Exception as e:
                print(f"加载课表失败：{str(e)}")

        # 4. 引导流程：配置无效时启动编辑窗口
        try:
            # 复用已有 QApplication 实例，避免重复创建
            app = QApplication.instance() or QApplication(sys.argv)
            # 导入放在此处避免循环引用
            from PyQt5.QtWidgets import QDialog
            window = ScheduleEditWindow(parent=self)
            window.exec_()  # 阻塞等待用户操作
            return None
        except Exception as e:
            print(f"引导窗口启动失败：{str(e)}")
            return None


    def get_weather(self, city="深圳"):
        result = None
        is_get_data = False

        # ========== 1. 生成随机 User-Agent（保留原有逻辑） ==========
        chrome_main_ver = random.randint(100, 125)
        ver1 = random.randint(0, 999)
        ver2 = random.randint(0, 999)
        ver3 = random.randint(0, 999)
        random_ua = f"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/{chrome_main_ver}.{ver1}.{ver2}.{ver3} Safari/537.36"

        headers = {
            "User-Agent": random_ua,
            "Accept": "application/json, text/plain, */*",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
            "Cache-Control": "no-cache",
            "Accept-Encoding": "gzip, deflate, br",
            "Connection": "keep-alive",
            "Sec-Fetch-Dest": "empty",
            "Sec-Fetch-Mode": "cors",
            "Sec-Fetch-Site": "cross-site",
            "Pragma": "no-cache"
        }


        # ========== 第二个源：Open-Meteo（兜底逻辑完全保留，仅增强容错） ==========
        if result is None:
            try:
                # 优化：短暂延迟，避免连续请求
                time.sleep(0.2)
                geo_url = f"https://geocoding-api.open-meteo.com/v1/search?name={requests.utils.quote(city)}&count=1&language=zh&format=json"
                geo_resp = requests.get(geo_url, headers=headers, timeout=5)
                geo_resp.raise_for_status()
                geo = geo_resp.json()

                if not geo.get("results"):
                    print(f"未找到 {city} 的地理信息")
                    # 优化：兜底返回值，避免None（不新增功能，仅保证不崩溃）
                    result = {
                        "今天": {"日期": "", "最高温": "", "最低温": "", "天气情况": "未获取到城市信息"},
                        "明天": {"日期": "", "最高温": "", "最低温": "", "天气情况": "未获取到城市信息"}
                    }
                    return result

                lat, lon = geo["results"][0]["latitude"], geo["results"][0]["longitude"]

                # 原有URL拼接逻辑保留
                weather_url = (
                    f"https://api.open-meteo.com/v1/forecast?latitude={lat}&longitude={lon}"
                    f"&daily=temperature_2m_max,temperature_2m_min,weathercode&timezone=Asia/Shanghai"
                )
                weather_resp = requests.get(weather_url, headers=headers, timeout=6)
                weather_resp.raise_for_status()
                data = weather_resp.json()

                daily = data.get("daily", {})
                daily_time = daily.get("time", [])
                if len(daily_time) >= 2:
                    # 原有weathercode映射保留
                    code_map = {
                        0: "晴", 1: "晴", 2: "多云", 3: "阴",
                        45: "雾", 48: "冻雾",
                        51: "小雨", 53: "小雨", 55: "小雨",
                        61: "中雨", 63: "中雨", 65: "大雨",
                        66: "冻雨", 67: "冻雨",
                        71: "小雪", 73: "中雪", 75: "大雪",
                        77: "雪粒", 80: "阵雨", 81: "中阵雨", 82: "大阵雨",
                        85: "阵雪", 86: "阵雪", 95: "雷阵雨",
                        96: "雷阵雨伴冰雹", 99: "雷阵雨伴冰雹"
                    }
                    today_code = daily.get("weathercode", [0])[0]
                    tomorrow_code = daily.get("weathercode", [0])[1]

                    # 原有结果组装逻辑保留
                    result = {
                        "今天": {
                            "日期": daily_time[0],
                            "最高温": f"{daily.get('temperature_2m_max', [0])[0]}℃",
                            "最低温": f"{daily.get('temperature_2m_min', [0])[0]}℃",
                            "天气情况": code_map.get(today_code, "未知")
                        },
                        "明天": {
                            "日期": daily_time[1],
                            "最高温": f"{daily.get('temperature_2m_max', [0])[1]}℃",
                            "最低温": f"{daily.get('temperature_2m_min', [0])[1]}℃",
                            "天气情况": code_map.get(tomorrow_code, "未知")
                        }
                    }
                    is_get_data = True
                else:
                    # 优化：数据不完整时兜底
                    result = {
                        "今天": {"日期": "", "最高温": "", "最低温": "", "天气情况": "数据不完整"},
                        "明天": {"日期": "", "最高温": "", "最低温": "", "天气情况": "数据不完整"}
                    }
            except requests.exceptions.RequestException as e:
                print(f"Open-Meteo 请求失败：{e}")
                # 优化：兜底返回值
                result = {
                    "今天": {"日期": "", "最高温": "", "最低温": "", "天气情况": "网络异常"},
                    "明天": {"日期": "", "最高温": "", "最低温": "", "天气情况": "网络异常"}
                }
            except (KeyError, IndexError, TypeError) as e:
                print(f"Open-Meteo 数据解析失败：{e}")
                result = {
                    "今天": {"日期": "", "最高温": "", "最低温": "", "天气情况": "解析异常"},
                    "明天": {"日期": "", "最高温": "", "最低温": "", "天气情况": "解析异常"}
                }
            except Exception as e:
                print(f"Open-Meteo 未知错误：{e}")
                result = {
                    "今天": {"日期": "", "最高温": "", "最低温": "", "天气情况": "未知错误"},
                    "明天": {"日期": "", "最高温": "", "最低温": "", "天气情况": "未知错误"}
                }

        # 最终兜底：避免返回None（不影响原有功能，仅保证健壮性）
        if result is None:
            result = {
                "今天": {"日期": "", "最高温": "", "最低温": "", "天气情况": "获取失败"},
                "明天": {"日期": "", "最高温": "", "最低温": "", "天气情况": "获取失败"}
            }

        return result, is_get_data




#########################################################################
#########################################################################
##########                      色彩样式
#########################################################################
#########################################################################

'''
    (("#F8BBD0", "#F48FB1", "#E91E63"), ("#FFF5E6", "#FFE0B2", "#FFCC80"), ("#E0F2F1", "#B2DFDB", "#80CBC4"), "#FCE4EC"),
    (("#F3E5F5", "#D1C4E9", "#B39DDB"), ("#FFE0B2", "#FFCC80", "#FFB74D"), ("#E0F2F1", "#80CBC4", "#4DB6AC"), "#F3E5F5"),
    (("#FFCCBC", "#FFAB91", "#FF8A65"), ("#F3E5F5", "#E1BEE7", "#CE93D8"), ("#E8F5E9", "#A5D6A7", "#66BB6A"), "#FFEBEE"),
    (("#FCE4EC", "#F8BBD0", "#F48FB1"), ("#FFF8E1", "#FFECB3", "#FFE082"), ("#E0F2F1", "#B2DFDB", "#80CBC4"), "#FFF9FA"),
    (("#FFCCBC", "#FF8A65", "#E64A19"), ("#F3E5F5", "#E1BEE7", "#9C27B0"), ("#E0F2F1", "#80CBC4", "#26A69A"), "#FFEBEE"),
    (("#FFE0B2", "#FFCC80", "#FFB74D"), ("#F8BBD0", "#F48FB1", "#E91E63"), ("#E0F7FA", "#80DEEA", "#4DD0E1"), "#FFF5E6"),
    (("#99CCFF", "#6699FF", "#3366FF"), ("#CC99FF", "#9966FF", "#6633FF"), ("#99E699", "#66CC66", "#339933"), "#E6E6E6"),




'''
def colour_style_random():
    global colour_style
    colour_style = [
    (("#7DAAC1", "#6A9BBF", "#588AA8"), ("#C8A570","#B58F5A","#A27944"), ("#90EE90", "#7CCD7C","#548B54"),"#EDB8AA"),
    (("#F8BBD0", "#F48FB1", "#E91E63"), ("#FFF5E6", "#FFE0B2", "#FFCC80"), ("#E0F2F1", "#B2DFDB", "#80CBC4"), "#FCE4EC"),
    (("#F3E5F5", "#D1C4E9", "#B39DDB"), ("#FFE0B2", "#FFCC80", "#FFB74D"), ("#E0F2F1", "#80CBC4", "#4DB6AC"), "#F3E5F5"),
    (("#FFCCBC", "#FFAB91", "#FF8A65"), ("#F3E5F5", "#E1BEE7", "#CE93D8"), ("#E8F5E9", "#A5D6A7", "#66BB6A"), "#FFEBEE"),
    (("#FCE4EC", "#F8BBD0", "#F48FB1"), ("#FFF8E1", "#FFECB3", "#FFE082"), ("#E0F2F1", "#B2DFDB", "#80CBC4"), "#FFF9FA"),
    (("#FFCCBC", "#FF8A65", "#E64A19"), ("#F3E5F5", "#E1BEE7", "#9C27B0"), ("#E0F2F1", "#80CBC4", "#26A69A"), "#FFEBEE"),
    (("#FFE0B2", "#FFCC80", "#FFB74D"), ("#F8BBD0", "#F48FB1", "#E91E63"), ("#E0F7FA", "#80DEEA", "#4DD0E1"), "#FFF5E6")
    ]

    i = random.randint(0, len(colour_style) - 1)
    print(f"随机出的背景序号：{i}")

    global style_normal_btn, style_normal_btn_hover, style_normal_btn_pressed, style_am_pm_set_btn, style_am_pm_set_btn_hover, style_am_pm_set_btn_pressed
    global style_change_btn, style_change_btn_hover, style_change_btn_pressed, style_background
    style_normal_btn = colour_style[i][0][0]
    style_normal_btn_hover = colour_style[i][0][1]
    style_normal_btn_pressed = colour_style[i][0][2]
    style_am_pm_set_btn = colour_style[i][1][0]
    style_am_pm_set_btn_hover = colour_style[i][1][1]
    style_am_pm_set_btn_pressed = colour_style[i][1][2]
    style_change_btn = colour_style[i][2][0]
    style_change_btn_hover = colour_style[i][2][1]
    style_change_btn_pressed = colour_style[i][2][2]
    style_background = colour_style[i][3]

    # 通用按钮样式（非渐变按钮）
    # 按钮颜色：蓝色
    global normal_btn_style, am_pm_set_btn_style, title_label_style
    normal_btn_style = f"""
                QPushButton {{
                    background-color: {style_normal_btn};
                    color: black;
                    border: none;
                    border-radius: 5px;
                }}
                QPushButton:hover {{
                    background-color: {style_normal_btn_hover};
                }}
                QPushButton:pressed {{
                    background-color: {style_normal_btn_pressed};
                }}
            """
            # 按钮颜色：棕色
    am_pm_set_btn_style = f"""
                QPushButton {{
                    background-color: {style_am_pm_set_btn};
                    color: black;
                    border: none;
                    border-radius: 5px;
                }}
                QPushButton:hover {{
                    background-color: {style_am_pm_set_btn_hover};
                }}
                QPushButton:pressed {{
                    background-color: {style_am_pm_set_btn_pressed};
                }}
            """
            # 按钮颜色：茶色
    title_label_style = f"""
                color: black;
                font-family: SimSun;
                font-size: 14px;
                background-color: {style_am_pm_set_btn_pressed};  /* 茶色背景 */
                border: none;
                border-radius: 5px;         /* 和按钮一样的圆角 */
                padding: 2px 5px;           /* 内边距，让文字不贴边 */
            """


    global FONT_MAIN, FONT_TITLE, FONT_SMALL, STYLE_NORMAL_BTN, STYLE_CLOSE_BTN, STYLE_AM_PM_LABEL, STYLE_BACKGROUND
    # 统一样式配置 （引导类）
    FONT_MAIN = QFont("SimSun", 12)
    FONT_TITLE = QFont("SimSun", 14, QFont.Bold)
    FONT_SMALL = QFont("SimSun", 10)

    STYLE_NORMAL_BTN = f"""
        QPushButton {{
            background-color: #7DAAC1;
            color: black;
            border: none;
            border-radius: 5px;
            padding: 6px 12px;
            font-family: SimSun;
            font-size: 12px;
            min-width: 80px;
            max-height: 30px;
        }}
        QPushButton:hover {{
            background-color: #6A9BBF;
        }}
        QPushButton:pressed {{
            background-color: #588AA8;
        }}
        QPushButton:disabled {{
            background-color: #CCCCCC;
            color: #666666;
        }}
    """

    STYLE_CLOSE_BTN = f"""
        QPushButton {{
            background-color: #C8A570;
            color: black;
            border: none;
            border-radius: 3px;
            padding: 2px 6px;
            font-family: SimSun;
            font-size: 10px;
            min-width: 25px;
            max-height: 20px;
        }}
        QPushButton:hover {{
            background-color: #B58F5A;
        }}
    """

    STYLE_AM_PM_LABEL = f"""
        QLabel {{
            background-color: #C8A570;
            color: black;
            border-radius: 3px;
            padding: 2px 8px;
            font-family: SimSun;
            font-size: 12px;
            font-weight: bold;
            max-width: 60px;
            max-height: 25px;
        }}
    """

    STYLE_BACKGROUND = f"""
        QDialog {{
            background-color: #EDB8AA;
        }}
        QLabel {{
            font-family: SimSun;
            font-size: 12px;
        }}
        QLineEdit {{
            font-family: SimSun;
            font-size: 12px;
            padding: 3px;
            border-radius: 3px;
            border: 1px solid #CCCCCC;
            max-height: 25px;
        }}
        QTextEdit {{
            font-family: SimSun;
            font-size: 11px;
            border-radius: 3px;
            border: 1px solid #CCCCCC;
        }}
    """

#########################################################################
#########################################################################
##########                   WakeupWorker 类
#########################################################################
#########################################################################
# 监听唤醒词的线程类

class WakeupWorker(QObject):
    triggered = pyqtSignal()

    def __init__(self, model, get_feature_func):
        super().__init__()
        self.model = model
        self.get_feature = get_feature_func
        self.is_running = False

        self.rate = RATE
        self.chunk = CHUNK
        self.window_seconds = RECORD_SECONDS
        self.buffer_size = int(RATE * self.window_seconds)
        self.audio_buffer = np.zeros(self.buffer_size, dtype=np.int16)

        # 防重复触发核心
        self.last_trigger_time = 0
        self.cooldown_seconds = 1.5  # 触发后冷却 1.5 秒

    def start_listen(self):
        if self.is_running:
            return
        self.is_running = True
        threading.Thread(target=self._stream_loop, daemon=True).start()

    def stop_listen(self):
        self.is_running = False

    def _stream_loop(self):
        import pyaudio
        import time
        p = pyaudio.PyAudio()
        stream = p.open(
            format=FORMAT,
            channels=CHANNELS,
            rate=RATE,
            input=True,
            frames_per_buffer=self.chunk
        )

        while self.is_running:
            try:
                data = stream.read(self.chunk)
                new_data = np.frombuffer(data, dtype=np.int16)
                self.audio_buffer = np.concatenate([self.audio_buffer[len(new_data):], new_data])

                feat = self.get_feature(self.audio_buffer)
                prob = self.model.predict_proba([feat])[0][1]

                # 只有概率 >0.8 并且不在冷却期才触发
                now = time.time()
                if prob > 0.85 and (now - self.last_trigger_time) > self.cooldown_seconds:
                    self.last_trigger_time = now
                    self.triggered.emit()

                print(f"🎤 流式监听中 | 课表概率：{prob:.2f}")

            except Exception:
                continue

        stream.stop_stream()
        stream.close()
        p.terminate()

#########################################################################
#########################################################################
##########                      TKRun 类
#########################################################################
#########################################################################



class TKRun(QMainWindow, BaseWindow):
    def __init__(self, class_timeTable=None, all_class_name_list=None, class_dir=None, course_time_configs=None, class_name=None, semester_start_monday=None, class_dir_even=None, screensaver_config=None):
        super().__init__()
        # ========== 优先使用 JSON 加载的数据，无则用默认值 ==========
        self.all_class_name_list = all_class_name_list if all_class_name_list else [
            "语文", "数学", "英语", "物理", "化学", "政治", "历史", "地理", "生物",
            "音乐", "阅读", "体育","美术", "自习", "社团"
        ]
        self.class_dir = class_dir if class_dir else {
            1: ["语文", "上午", "语文", "自习", "数学", "英语", "物理", "下午", "历史", "体育", "班会"],
            2: ["英语", "上午", "数学", "化学", "语文", "地理", "英语", "下午", "生物", "物理", "社团"],
            3: ["语文", "上午", "语文", "政治", "数学", "心理", "音乐", "下午", "物理", "英语", "体育"],
            4: ["英语", "上午", "化学", "数学", "数学", "英语", "语文", "下午", "地理", "美术", "阅读"],
            5: ["语文", "上午", "语文", "物理", "历史", "化学", "政治", "下午", "英语", "数学", "生物"]
        }
        self.class_timeTable = class_timeTable if class_timeTable else {
            "早读":["",""],# 早读起止时间
            "上午":["07:30:00", "07:55:00", "08:45:00"], # 上午课程各个的起止时间
            "下午":["13:59:00", "15:09:00", "16:09:00", "17:09:00", "18:09:00"] # 下午课程各个的起止时间
        }
        self.class_name = class_name

        # ========== 屏保配置 ==========
        self.screensaver_config = screensaver_config if screensaver_config else dict(DEFAULT_SCREENSAVER_CONFIG)

        # ========== 单双周支持 ==========
        self.semester_start_monday = semester_start_monday
        self.class_dir_even = class_dir_even if class_dir_even else {}


        # ========== 接收并使用 course_time_configs（核心修改） ==========
        global COURSE_TIME_CONFIGS
        # 优先使用 JSON 加载的配置，无则用默认值
        self.course_time_configs = course_time_configs if course_time_configs else self.class_timeTable.get("course_time_configs", [])
        print(f"加载到的课程时间配置：{self.course_time_configs}")  # 调试用，可删除
        if self.course_time_configs:
            # 替换默认的 COURSE_TIME_CONFIGS
            COURSE_TIME_CONFIGS = []
            for config in self.course_time_configs:
                course_config = CourseTimeConfig(
                    course_name=config["course_name"],
                    button_attr=config["button_attr"],
                    flash_time=config["hide_time"],  # JSON 的 hide_time → 闪烁最小化时间
                    start_time=config["start_time"]
                )
                course_config.recover_time = config["show_time"]  # JSON 的 show_time → 恢复显示时间
                COURSE_TIME_CONFIGS.append(course_config)

        self.week = datetime.now().isocalendar()[2]
        # 计算当前是单周还是双周
        self.is_even_week = self._calc_is_even_week()

        # 色彩样式
        self.colour_style = colour_style
        # 通用按钮样式（非渐变按钮）
        # 按钮颜色：蓝色
        self.normal_btn_style = normal_btn_style
        # 按钮颜色：棕色
        self.am_pm_set_btn_style = am_pm_set_btn_style
        # 按钮颜色：茶色
        self.title_label_style = title_label_style

        # 新增：监听窗口大小变化事件
        self.resizeEvent = self.on_window_resize  # 重写resizeEvent

        # 初始化时计算一次适配参数
        self.calc_adaptive_params()

        # 避免重复最大化的标识
        self.is_maximized = False  # 记录窗口是否最大化

        # 壁纸切换计数器，防止一秒切换一次
        self.wallpaper_counter = 0

        self._is_flashing = False
        self._is_school_over_ui = False

        self._init_module()

    def _calc_is_even_week(self):
        """根据学期起始日期判断当前是单周还是双周"""
        if not self.semester_start_monday:
            return False  # 未设置学期日期，默认使用单周课表
        try:
            start = datetime.strptime(self.semester_start_monday, "%Y-%m-%d").date()
            today = datetime.now().date()
            if today < start:
                return False  # 学期还没开始，使用单周课表
            days_diff = (today - start).days
            semester_week = (days_diff // 7) + 1
            return semester_week % 2 == 0
        except (ValueError, TypeError):
            return False

    def calc_adaptive_params(self):
        """根据当前窗口大小，计算自适应的按钮尺寸、文字大小"""
        # 1. 按钮尺寸：按窗口高度的比例计算（可自定义比例）
        self.button_height = int(self.height() * 0.08)  # 按钮高度=窗口高度8%
        self.button_width = int(self.button_height * 2.1)  # 按钮宽高比1.8:1（可调整）

        # 2. 文字大小：按按钮高度的比例计算（避免文字溢出）
        self.word_size = max(12, int(self.button_height * 0.5))  # 最小12号字，按钮高度45%

        # 3. 时间标签参数（新增：自适应时间标签）
        self.time_label_font_size = max(20, int(self.height() * 0.03))  # 字体=窗口高度6%，最小16号
        self.time_label_width = int(self.button_height * 2)
        self.time_label_height = int(self.height() * 0.06)  # 高度=窗口高度8%



    def on_window_resize(self, event):
            """窗口大小变化时，更新所有控件尺寸和文字"""
            # 1. 重新计算适配参数
            self.calc_adaptive_params()

            # 2. 更新时间标签（核心新增）
            if hasattr(self, 'time_label') and self.time_label:
                self.time_label.setFont(QFont("SimSun", self.time_label_font_size))
                self.time_label.setFixedSize(self.time_label_width, self.time_label_height)

            # 3. 更新所有课程按钮的尺寸和字体
            btn_names = ['button_zaodu', 'button_1', 'button_2', 'button_3',
                        'button_4', 'button_5', 'button_6', 'button_7', 'button_8']
            for name in btn_names:
                btn = getattr(self, name, None)
                if btn:
                    btn.setFixedSize(self.button_width, self.button_height)
                    btn.setFont(QFont("SimSun", self.word_size))

            # 4. 更新上午/下午按钮（小按钮单独适配）
            am_pm_btn_height = int(self.button_height * 0.5)
            am_pm_btn_width = self.button_width
            am_pm_font_size = max(12, int(self.word_size * 0.6))
            for name in ['button_am', 'button_pm']:
                btn = getattr(self, name, None)
                if btn:
                    btn.setFixedSize(am_pm_btn_width, am_pm_btn_height)
                    btn.setFont(QFont("SimSun", am_pm_font_size))

            # 5. 更新设置按钮
            set_btn_height = int(self.button_height * 0.6)
            set_btn_width = self.button_width
            set_btn_font_size = max(14, int(self.word_size * 0.5))
            if hasattr(self, 'button_set') and self.button_set:
                self.button_set.setFixedSize(set_btn_width, set_btn_height)
                self.button_set.setFont(QFont("SimSun", set_btn_font_size))

            # 执行原有resizeEvent逻辑（必须保留）
            super().resizeEvent(event)


    def _init_module(self):
        "初始化函数"
        self.setWindowTitle('Wwx 自动课表6.0')
        self.setWindowIcon(QIcon(self._get_resource_path(r'icon.ico')))
        self.setStyleSheet(f"background-color: {style_background};")
        self.setWindowOpacity(1.0)

        # # 加载模型
        # global MODEL_PATH
        # model = joblib.load(self._get_resource_path(MODEL_PATH))

        # # 创建后台监听
        # self.wakeup_worker = WakeupWorker(model, self.__get_feature_from_data)
        # self.wakeup_worker.triggered.connect(self.__toggle_window)
        # self.wakeup_worker.stop_listen()


        # 初始化放学的窗口
        self.end_class_win = None

        # 字体大小
        self.word_size = 45
        # 按钮宽度和高度
        self.button_width = 180
        self.button_height = 90

        # 隐藏系统标题栏并置顶
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)

        # 自定义标题栏
        self.title_bar = QWidget()
        self.title_bar.setFixedHeight(30)
        self.title_bar.setStyleSheet(f"background-color: {style_background};")
        # 标题栏用横向布局
        self.title_layout = QHBoxLayout(self.title_bar)
        self.title_layout.setContentsMargins(5, 0, 5, 0)
        self.title_layout.setSpacing(5)

        # 窗口标题标签
        self.title_label = QLabel("Wwx 自动课表6.0")
        self.title_label.setStyleSheet(self.title_label_style)
        self.title_layout.addWidget(self.title_label)

        # 把按钮推到右边
        self.title_layout.addStretch()

        # 最小化按钮
        self.min_btn = QPushButton("—")
        self.min_btn.setFixedSize(25, 25)
        self.min_btn.setStyleSheet(self.normal_btn_style)
        self.min_btn.clicked.connect(self.showMinimized)
        self.title_layout.addWidget(self.min_btn)

        # 关闭按钮
        self.close_btn = QPushButton("×")
        self.close_btn.setFixedSize(25, 25)
        self.close_btn.setStyleSheet(self.normal_btn_style)
        self.close_btn.clicked.connect(self.close)
        self.title_layout.addWidget(self.close_btn)

        # 主布局：垂直布局，包含标题栏 + 内容
        self.central_widget = QWidget()
        self.setCentralWidget(self.central_widget)
        self.main_vlayout = QVBoxLayout(self.central_widget)
        self.main_vlayout.setContentsMargins(0, 0, 0, 0)
        self.main_vlayout.setSpacing(0)

        # 添加标题栏
        self.main_vlayout.addWidget(self.title_bar)

        # 内容网格布局
        self.grid_layout = QGridLayout()
        self.grid_layout.setSpacing(1)
        self.main_vlayout.addLayout(self.grid_layout)

        self.drag_pos = None
        self.title_bar.mousePressEvent = self._on_title_bar_press
        self.title_bar.mouseMoveEvent = self._on_title_bar_move

        # 时间标签（已改为自适应初始化）
        self.time_label = QLabel("")
        self.time_label.setAlignment(Qt.AlignCenter)
        # 初始化时应用自适应参数
        self.time_label.setFont(QFont("SimSun", self.time_label_font_size))
        self.time_label.setFixedSize(self.time_label_width, self.time_label_height)
        self.grid_layout.addWidget(self.time_label, 0, 0)

        # --------------------------
        # 核心改动1：定义宽度比例k（可修改）
        # --------------------------
        self.k = 0.2  # 示例：宽度 = 0.2 * 高度，你可根据需要调整

        # --------------------------
        # 核心改动2：获取屏幕可用高度（总高度 - 任务栏高度）
        # --------------------------
        # 获取屏幕可用区域（自动排除任务栏）
        screen_rect = QDesktopWidget().availableGeometry()
        # 可用高度 = 总高度 - 任务栏高度（直接用这个作为窗口高度）
        window_height = screen_rect.height()
        # 宽度 = k * 高度（按比例计算）
        window_width = int(self.k * window_height)

        # 加载窗口位置
        try:
            print(self._get_data_path(r'data_for_auto\data.json'))
            with open(self._get_data_path(r'data_for_auto\data.json'), 'r') as f:
                data = json.load(f)
                if data:
                    self.word_size = data[4]
                    # 仅恢复位置，不固定尺寸（允许缩放）
                    self.move(data[2], data[3])
                    # 恢复尺寸但不固定，允许后续缩放
                    self.resize(data[0], data[1])
        except FileNotFoundError:
            screen_rect = QApplication.desktop().availableGeometry()
            x = screen_rect.width() - window_width  # 右侧对齐
            y = 0  # 顶部对齐
            self.setGeometry(x, y, window_width, window_height)


        # 初始化按钮和定时器
        self._make_button()
        self._make_shouzuoye()

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.update_time)
        self.timer.start(1000)



    def closeEvent(self, event):
        event.ignore()
        self.showMinimized()

    def _listen_once(self):
        """监听一次，判断是否触发课表"""
        try:
            # 录1秒
            stream = self.p.open(format=FORMAT, channels=CHANNELS, rate=RATE, input=True, frames_per_buffer=CHUNK)
            frames = []
            for _ in range(0, int(RATE / CHUNK * RECORD_SECONDS)):
                data = stream.read(CHUNK)
                frames.append(data)
            stream.stop_stream()
            stream.close()

            # 提取特征
            wav_data = np.frombuffer(b''.join(frames), dtype=np.int16)
            feat = self.__get_feature_from_data(wav_data)
            prob = self.model.predict_proba([feat])[0][1]

            # 触发阈值
            if prob > 0.80:
                print("检测到：课表！")
                self.__toggle_window()  # 显示/隐藏
            print(f"🎤 监听中 | 课表概率：{prob:.2f}")

        except Exception as e:
            pass

    def __toggle_window(self):
        # 显示 ↔ 隐藏 切换
        if self.isMinimized():
            self.showNormal()
        else:
            self.showMinimized()

    def __get_feature_from_data(self, wav_data):
        wav = np.array(wav_data, dtype=np.float32)
        wav = wav / (np.max(np.abs(wav)) + 1e-6)
        ft = np.abs(fft(wav))[:len(wav)//2]
        ft = ft[:1000]
        return ft / (np.max(ft) + 1e-6)


    def _set_button_size(self,but):
        """统一设置按钮大小"""
        but.setFixedSize(self.button_width, self.button_height)

    def _on_title_bar_press(self, event):
        """标题栏点击事件"""
        if event.button() == Qt.LeftButton:
            self.drag_pos = event.globalPos() - self.frameGeometry().topLeft()
            event.accept()
    def _on_title_bar_move(self, event):
        """标题栏拖动事件"""
        if event.buttons() == Qt.LeftButton and self.drag_pos is not None:
            self.move(event.globalPos() - self.drag_pos)
            event.accept()


    def _make_button(self):
        # ========== 优化1：提前处理周数，减少循环内判断 ==========
        if self.week in (6, 7):
            self.week, ok = QInputDialog.getInt(self, "不在周内", "请输入周几(乱输默认周一):")
            if not ok or self.week not in (1,2,3,4,5):
                self.week = 1  # 直接兜底，避免while循环

        # ========== 优化2：根据单双周选择活跃课表 ==========
        active_dir = self.class_dir_even if self.is_even_week else self.class_dir
        class_list = active_dir.get(self.week, [])
        # 回退：双周无数据时用单周
        if not class_list and self.is_even_week:
            class_list = self.class_dir.get(self.week, [])
        list_len = len(class_list)  # 缓存长度，避免多次调用len()

        # ========== 核心逻辑：拆分上午/下午课程（简化判断，减少嵌套） ==========
        am_sep = "上午"
        pm_sep = "下午"
        # 优化3：简化分隔符查找，一次判断+默认值，避免多次index调用
        am_idx = class_list.index(am_sep) if (list_len > 1 and am_sep in class_list) else 1
        pm_idx = class_list.index(pm_sep) if (list_len > am_idx+1 and pm_sep in class_list) else (am_idx + 6)

        # 提取上午/下午课程（简化切片逻辑，避免冗余判断）
        am_courses = class_list[am_idx+1 : pm_idx] if pm_idx > am_idx+1 else []
        pm_courses = class_list[pm_idx+1 :] if pm_idx < list_len-1 else []

        # 优化4：简化固定长度填充，用切片+补空，减少计算步骤
        am_courses_fixed = (am_courses + [""]*5)[:5]  # 最多5个，不足补空，超过截断
        pm_courses_fixed = (pm_courses + [""]*3)[:3]  # 最多3个，不足补空，超过截断

        # ========== 优化5：缓存固定样式/字体，避免重复创建 ==========
        normal_btn_font = QFont("SimSun", self.word_size)
        am_pm_btn_font = QFont("SimSun", 18)

        # ========== 优化6：封装按钮创建逻辑，减少重复代码 ==========
        def create_course_btn(text, style, font, click_func):
            btn = QPushButton(text)
            btn.setStyleSheet(style)
            btn.setFont(font)
            self._set_button_size(btn)
            btn.clicked.connect(lambda: click_func(btn))
            return btn

        # ========== 按钮创建（基于封装函数，减少冗余） ==========
        # 早读按钮
        self.button_zaodu = create_course_btn(
            class_list[0] if list_len > 0 else "",
            self.normal_btn_style,
            normal_btn_font,
            self._change_but_name
        )
        self.grid_layout.addWidget(self.button_zaodu, 1, 0)

        # 上午分隔按钮
        self.button_am = QPushButton(am_sep)
        self.button_am.setStyleSheet(self.am_pm_set_btn_style)
        self.button_am.setFont(am_pm_btn_font)
        self.button_am.clicked.connect(self.for_am)
        self.grid_layout.addWidget(self.button_am, 2, 0)

        # 上午课程按钮（1-5节）
        am_btn_rows = [3,4,5,6,7]  # 缓存行号，避免硬编码
        for i in range(5):
            btn = create_course_btn(
                am_courses_fixed[i],
                self.normal_btn_style,
                normal_btn_font,
                self._change_but_name
            )
            setattr(self, f"button_{i+1}", btn)
            self.grid_layout.addWidget(btn, am_btn_rows[i], 0)

        # 下午分隔按钮
        self.button_pm = QPushButton(pm_sep)
        self.button_pm.setStyleSheet(self.am_pm_set_btn_style)
        self.button_pm.setFont(am_pm_btn_font)
        self.button_pm.clicked.connect(self.for_pm)
        self.grid_layout.addWidget(self.button_pm, 8, 0)

        # 下午课程按钮（6-8节）
        pm_btn_rows = [9,10,11]  # 缓存行号
        for i in range(3):
            btn = create_course_btn(
                pm_courses_fixed[i],
                self.normal_btn_style,
                normal_btn_font,
                self._change_but_name
            )
            setattr(self, f"button_{i+6}", btn)
            self.grid_layout.addWidget(btn, pm_btn_rows[i], 0)


    def _change_but_name(self, button):
        old_text = button.text()
        change_name, ok = QInputDialog.getText(self, "改课了吗？", "请输入新的课程:")
        if not ok or change_name not in self.all_class_name_list:
            return

        # 确定按钮对应的周几（1-5）
        weekday = self.week  # 当前显示的周几

        # 弹出换课范围选择对话框
        msg_box = QMessageBox(self)
        msg_box.setWindowTitle("换课范围")
        msg_box.setText("请选择换课范围：")
        btn_today = msg_box.addButton("仅更换当天", QMessageBox.YesRole)
        btn_all = msg_box.addButton("更换所有周的同一天", QMessageBox.NoRole)
        msg_box.addButton("取消", QMessageBox.RejectRole)
        msg_box.exec_()

        clicked = msg_box.clickedButton()
        if clicked == btn_today:
            self._replace_course_scope(weekday, old_text, change_name, scope="today_only")
        elif clicked == btn_all:
            self._replace_course_scope(weekday, old_text, change_name, scope="all_weeks")
        else:
            return  # 取消

        button.setText(change_name)

    def _replace_course_scope(self, weekday, old_name, new_name, scope="today_only"):
        """
        按范围替换课程名并保存
        weekday: 1-5 (Mon-Fri)
        old_name: 按钮旧文本
        new_name: 新课程名
        scope: "today_only" 或 "all_weeks"
        """
        weekday_str = str(weekday)

        if scope == "today_only":
            # 只改当前周几的单周课表
            if weekday_str in str([k for k in self.class_dir.keys()]):
                self._replace_in_list(self.class_dir.get(weekday_str, []), old_name, new_name)

        elif scope == "all_weeks":
            # 同时改单周和双周的对应周几
            self._replace_in_list(self.class_dir.get(weekday_str, []), old_name, new_name)
            self._replace_in_list(self.class_dir_even.get(weekday_str, []), old_name, new_name)

        # 保存到 JSON 文件
        self._save_current_schedule()

    def _replace_in_list(self, day_list, old_name, new_name):
        """在列表中找到第一个匹配的旧课程名，替换为新名"""
        for i in range(len(day_list)):
            if day_list[i] == old_name:
                day_list[i] = new_name
                break  # 只替换第一次出现的

    def _save_current_schedule(self):
        """保存当前 class_dir 和 class_dir_even 回 JSON 文件"""
        try:
            data_dir_path = self._get_data_path()
            last_schedule_config = os.path.join(data_dir_path, "last_schedule_path.json")
            if not os.path.exists(last_schedule_config):
                return

            with open(last_schedule_config, 'r', encoding='utf-8') as f:
                config_data = json.load(f)

            schedule_path = config_data.get("last_schedule_path")
            if not schedule_path or not os.path.exists(schedule_path):
                return

            # 加载现有课表
            with open(schedule_path, 'r', encoding='utf-8') as f:
                data = json.load(f)

            # 更新 class_dir（int key → str）
            data["class_dir"] = {str(k): v for k, v in self.class_dir.items()}

            # 更新 class_dir_even
            if self.class_dir_even:
                data["class_dir_even"] = {str(k): v for k, v in self.class_dir_even.items()}

            # 写回文件
            with open(schedule_path, 'w', encoding='utf-8') as f:
                json.dump(data, f, ensure_ascii=False, indent=4)

            print(f"课表已保存: {schedule_path}")
        except Exception as e:
            print(f"保存课表失败: {e}")
            QMessageBox.warning(self, "警告", f"换课成功但保存失败: {e}")

    def for_am(self):
        QMessageBox.question(self, "上午？", "上午好！", QMessageBox.Ok | QMessageBox.Cancel)

    def for_pm(self):
        colour_style_random()
        self.refresh_all_styles()
        QMessageBox.question(self, "改变色彩啦！", "你看！", QMessageBox.Ok | QMessageBox.Cancel)

    def refresh_all_styles(self):
        """刷新所有控件样式，应用新随机颜色"""
        # 1.  更新全局样式变量对应的实例样式属性
        self.normal_btn_style = normal_btn_style
        self.am_pm_set_btn_style = am_pm_set_btn_style
        self.title_label_style = title_label_style

        # 2.  刷新窗口和标题栏背景
        self.setStyleSheet(f"background-color: {style_background};")
        self.title_bar.setStyleSheet(f"background-color: {style_background};")

        # 3.  刷新标题、最小化/关闭按钮
        self.title_label.setStyleSheet(self.title_label_style)
        self.min_btn.setStyleSheet(self.normal_btn_style)
        self.close_btn.setStyleSheet(self.normal_btn_style)

        # 4.  刷新课程按钮（区分启用/禁用状态）
        course_btn_names = ['button_zaodu', 'button_1', 'button_2', 'button_3',
                            'button_4', 'button_5', 'button_6', 'button_7', 'button_8']
        for name in course_btn_names:
            btn = getattr(self, name, None)
            if btn:
                if btn.isEnabled():
                    btn.setStyleSheet(self.normal_btn_style)
                else:
                    btn.setStyleSheet(self.green_btn_style)

        # 5.  刷新上午、下午、设置按钮
        self.button_am.setStyleSheet(self.am_pm_set_btn_style)
        self.button_pm.setStyleSheet(self.am_pm_set_btn_style)
        self.button_set.setStyleSheet(self.am_pm_set_btn_style)

        # 6.  强制界面重绘生效
        self.repaint()

    def _destroy_button(self):
        for name in ['button_zaodu', 'button_am', 'button_1', 'button_2', 'button_3',
                     'button_4', 'button_5', 'button_pm', 'button_6', 'button_7', 'button_8']:
            btn = getattr(self, name, None)
            if btn:
                btn.deleteLater()
                setattr(self, name, None)

    def _make_shouzuoye(self):
        self.button_set = QPushButton("设置")
        self.button_set.setStyleSheet(self.am_pm_set_btn_style)
        self.button_set.setFont(QFont("SimSun", 16))
        self.button_set.clicked.connect(self._set)
        self.grid_layout.addWidget(self.button_set, 21, 0)

    def _set(self):
        self.tk_Set = TKRun_SetTk(self, self)
        self.tk_Set.show()

    def _flash_then_minimize(self):
        # 添加触发锁，避免1分钟内重复执行闪烁
        if hasattr(self, '_is_flashing') and self._is_flashing:
            return
        self._is_flashing = True  # 标记为正在闪烁

        current_alpha = self.windowOpacity()
        step = 0.1
        flash_count = 0

        def flash():
            nonlocal current_alpha, step, flash_count
            self.setWindowOpacity(current_alpha)

            if current_alpha <= 0.3:
                step = 0.1
            elif current_alpha >= 1.0:
                step = -0.1
                flash_count += 1

            if flash_count > 2:
                self.showMinimized()
                # 闪烁结束，1分钟后解锁（与课前最小化时长一致）
                QTimer.singleShot(self.hide_minute * 60 * 1000 if hasattr(self, 'hide_minute') else 60000,
                                lambda: setattr(self, '_is_flashing', False))
                return

            current_alpha += step
            QTimer.singleShot(150, flash)

        flash()

    def update_time(self):
        self.current_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self.current_time_ = self.current_time.split(" ")[1]
        self.time_label.setText(self.current_time_)

        if self.is_school_over():
            self.show_school_over_ui()
        else:
            self.show_normal_ui()

        # 壁纸的切换，每60秒切换一次壁纸
        self.wallpaper_counter += 1
        if self.wallpaper_counter >= 60:
            self.wallpaper_counter = 0
            # 切换下一节课壁纸
            next_course_name = get_current_course(last_schedule_path, self.class_name, self.week)
            wallpaper_filename = f"{next_course_name}.jpg"
            wallpaper_path = self._get_resource_path(os.path.join("课表壁纸2.0", wallpaper_filename))
            set_wallpaper(wallpaper_path)
            print(f"切换到 Wallpaper: {get_current_course(last_schedule_path, self.class_name, self.week)}")

        self._check_time()  # 确保调用

    def time_to_seconds(self, time_str):
        """把 "HH:MM:SS" 转换成一天中的秒数"""
        h, m, s = map(int, time_str.split(":"))
        return h * 3600 + m * 60 + s

    def compare_time(self, current_str, compare_str):
        current_sec = self.time_to_seconds(current_str)
        compare_sec = self.time_to_seconds(compare_str)
        return current_sec > compare_sec

    def compare_dagai_time(self, current, compare):
        return int(current.replace(":", "")[:-2]) == int(compare.replace(":", "")[:-2])

    def wait_for_next_maximize(self):
        """跳过当前的时间检查点，防止重复最大化"""
        self.is_maximized = False


    def _check_time(self):
        # 先判断是否放学
        if self.is_school_over():
            self.show_school_over_ui()
            return

        for idx, config in enumerate(COURSE_TIME_CONFIGS):
            btn = getattr(self, config.button_attr, None)
            if not btn:
                continue
            # 闪烁最小化逻辑：使用计算后的flash_time（课前最小化时间）
            if self.compare_dagai_time(self.current_time_, config.flash_time):
                self._flash_then_minimize()
            # 恢复显示逻辑：使用计算后的recover_time（课后恢复时间）
            if self.compare_dagai_time(self.current_time_, config.recover_time):
                if not self.is_maximized:
                    self.is_maximized = True
                    self.showNormal()
                    QTimer.singleShot(60 * 1000, self.wait_for_next_maximize)

            # 绿色按钮样式逻辑不变
            self.green_btn_style = f"""
                QPushButton {{
                    background-color: {style_change_btn_hover};
                    color: black;
                    border: none;
                    border-radius: 5px;
                }}
                QPushButton:hover {{
                    background-color: {style_change_btn_hover};
                }}
                QPushButton:pressed {{
                    background-color: {style_change_btn_hover};
                }}
            """
            if self.compare_time(self.current_time_, config.start_time):
                btn.setStyleSheet(self.green_btn_style)
                btn.setEnabled(False)

            else:
                btn.setStyleSheet(self.normal_btn_style)
                btn.setEnabled(True)

    def is_school_over(self):
        now = datetime.now()
        # 把小时和分钟转为“时分”数字（比如16点35分就是1635，12点25分就是1225）
        current_hhmm = now.hour * 100 + now.minute
        # 获取星期几：Python中weekday()返回0(周一)-6(周日)，+1后变成1(周一)-7(周日)
        current_weekday = now.weekday() + 1

        # if current_weekday not in (1,2,3,4,5):
        #     return True
        if current_hhmm > 1830 or 1250 < current_hhmm < 1340:
            if not self.end_class_win:
                self.end_class_win = EndClassWin(
                    self.week, class_name=self.class_name,
                    screensaver_config=getattr(self, 'screensaver_config', None)
                )
            return True
        return False

    def show_school_over_ui(self):
        # 已经是放学界面就不再执行
        if hasattr(self, '_is_school_over_ui') and self._is_school_over_ui:
            return

        # 隐藏课程按钮
        self.hide()
        # 显示放学的窗口
        self.end_class_win.show()

        self._is_school_over_ui = True

    def show_normal_ui(self):
        if not hasattr(self, '_is_school_over_ui') or not self._is_school_over_ui:
            return
        # 显示课程按钮
        self.show()
        # 隐藏放学的窗口
        self.end_class_win.hide()

        self._is_school_over_ui = False


#########################################################################
#########################################################################
##########                   TKRun_SetTk 类
#########################################################################
#########################################################################


class TKRun_SetTk(QDialog, BaseWindow):
    def __init__(self, parent, tkRun):
        super().__init__(parent)
        self.tkRun = tkRun
        self._init_module()

    def _init_module(self):
        # 窗口基础设置：无边框 + 模态
        self.setWindowTitle('课表设置')
        self.setWindowIcon(QIcon(self._get_resource_path(r'icon.ico')))
        self.setModal(True)

        # 移除setFixedSize，改为按屏幕比例设置初始尺寸
        screen_rect = QDesktopWidget().availableGeometry()
        init_width = int(screen_rect.width() * 0.4)  # 初始宽度=屏幕40%
        init_height = int(screen_rect.height() * 0.5)  # 初始高度=屏幕50%
        self.resize(init_width, init_height)
        # 允许窗口缩放（移除FramelessWindowHint中的固定限制）
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Dialog | Qt.WindowMinMaxButtonsHint)

        # 全局样式
        self.setStyleSheet(f"""
            QDialog {{
                background-color: {style_background};
            }}
            QLabel {{
                color: black;
                font-family: SimSun;
                font-size: 14px;
            }}
            QPushButton {{
                background-color: {style_normal_btn};
                color: black;
                border: none;
                border-radius: 5px;
                font-family: SimSun;
                font-size: 14px;
                height: 40px;
            }}
            QPushButton:hover {{
                background-color: {style_normal_btn_hover};
            }}
            QPushButton:pressed {{
                background-color: {style_normal_btn_pressed};
            }}
        """)

        # ========== 自定义标题栏 ==========
        self.title_bar = QWidget()
        self.title_bar.setFixedHeight(30)
        self.title_layout = QHBoxLayout(self.title_bar)
        self.title_layout.setContentsMargins(5, 0, 5, 0)
        self.title_layout.setSpacing(5)

        self.title_label = QLabel("课表设置")
        self.title_layout.addWidget(self.title_label)
        self.title_layout.addStretch()

        # ========== 主布局 ==========
        # 直接使用QDialog的布局，无需嵌套central_widget
        self.main_layout = QVBoxLayout(self)
        self.main_layout.setContentsMargins(0, 0, 0, 0)
        self.main_layout.setSpacing(0)

        # 添加标题栏
        self.main_layout.addWidget(self.title_bar)

        # 内容布局（带边距和间距）
        self.content_layout = QVBoxLayout()
        self.content_layout.setContentsMargins(20, 20, 20, 20)
        self.content_layout.setSpacing(15)
        self.main_layout.addLayout(self.content_layout)

        # ========== 6个功能按钮（3行2列） ==========
        self.buttons_layout = QGridLayout()
        self.buttons_layout.setSpacing(15)

        # 1. 作者
        self.author_btn = QPushButton("作者及更多")
        self.author_btn.clicked.connect(self._show_author_window)
        self.buttons_layout.addWidget(self.author_btn, 0, 0)

        # 2. 记录窗口配置
        self.save_config_btn = QPushButton("记录窗口配置")
        self.save_config_btn.clicked.connect(self.but_record_size)
        self.buttons_layout.addWidget(self.save_config_btn, 0, 1)

        # 3. 取消自动关机
        self.cancel_shutdown_btn = QPushButton("开/关 语音唤醒")
        # self.cancel_shutdown_btn.clicked.connect(self._open_close_call_kebiao)
        self.buttons_layout.addWidget(self.cancel_shutdown_btn, 1, 0)

        # 4. 调整窗口高度
        self.adjust_height_btn = QPushButton("调整窗口高度")
        self.adjust_height_btn.clicked.connect(self._show_adjust_height_window)
        self.buttons_layout.addWidget(self.adjust_height_btn, 1, 1)

        # 5. 创建新的课表
        self.reserve_btn1 = QPushButton("创建新的课表")
        self.reserve_btn1.clicked.connect(self._reserve_func1)
        self.buttons_layout.addWidget(self.reserve_btn1, 2, 0)

        # 6. 导入新的课表
        self.reserve_btn2 = QPushButton("导入新的课表")
        self.reserve_btn2.clicked.connect(self._reserve_func2)
        self.buttons_layout.addWidget(self.reserve_btn2, 2, 1)

        self.content_layout.addLayout(self.buttons_layout)

        # 7. 倒计时工具
        self.reserve_btn2 = QPushButton("倒计时工具")
        self.reserve_btn2.clicked.connect(self._reserve_func3)
        self.buttons_layout.addWidget(self.reserve_btn2, 3, 0)
        self.content_layout.addLayout(self.buttons_layout)

        # 8. 简易计算机
        self.reserve_btn2 = QPushButton("简易计算机")
        self.reserve_btn2.clicked.connect(self._reserve_func4)
        self.buttons_layout.addWidget(self.reserve_btn2, 3, 1)
        self.content_layout.addLayout(self.buttons_layout)

        # ========== 底部关闭按钮 ==========
        self.close_btn = QPushButton("关闭此窗口（设置窗口）")
        self.close_btn.setFixedHeight(45)
        self.close_btn.clicked.connect(self.reject)
        self.content_layout.addWidget(self.close_btn, alignment=Qt.AlignCenter)

        # ========== 关闭主窗口按钮 ==========
        self.close_main_win = QPushButton("⚠️关闭课表程序（主程序）")
        self.close_main_win.setFixedHeight(45)
        self.close_main_win.clicked.connect(self._close_main_win)
        self.content_layout.addWidget(self.close_main_win, alignment=Qt.AlignCenter)

        # ========== 窗口拖动 ==========
        self.drag_pos = None
        self.title_bar.mousePressEvent = self._on_title_bar_press
        self.title_bar.mouseMoveEvent = self._on_title_bar_move

    # ========== 窗口拖动 ==========
    def _on_title_bar_press(self, event):
        if event.button() == Qt.LeftButton:
            self.drag_pos = event.globalPos() - self.frameGeometry().topLeft()
            event.accept()

    def _on_title_bar_move(self, event):
        if event.buttons() == Qt.LeftButton and self.drag_pos is not None:
            self.move(event.globalPos() - self.drag_pos)
            event.accept()

    # ========== 功能1：作者窗口 ==========
    def _show_author_window(self):
        webbrowser.open(self._get_resource_path(r'about.html'))
        author_win = QDialog(self)
        author_win.setWindowTitle("作者信息")
        author_win.setWindowFlags(Qt.FramelessWindowHint | Qt.Dialog)
        # 移除固定尺寸，改为内容自适应
        author_win.setMinimumSize(200, 150)  # 仅设置最小尺寸
        author_win.setStyleSheet(self.tkRun.am_pm_set_btn_style)

        layout = QVBoxLayout(author_win)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(15)

        label = QLabel("开发作者：2025届 高一3班 魏苇轩\n版本号：6.0")
        label.setAlignment(Qt.AlignCenter)
        label.setStyleSheet(self.tkRun.normal_btn_style)
        layout.addWidget(label)

        close_btn = QPushButton("关闭")
        close_btn.clicked.connect(author_win.close)
        layout.addWidget(close_btn, alignment=Qt.AlignCenter)

        # 让布局自适应内容
        layout.setSizeConstraint(QVBoxLayout.SetMinimumSize)
        author_win.exec_()

    # ========== 功能2：记录窗口配置 ==========
    def but_record_size(self):
        data = (
            self.tkRun.width(), self.tkRun.height(),
            self.tkRun.x(), self.tkRun.y(),
            self.tkRun.word_size
        )
        path = self._get_data_path(r'data_for_auto\data.json')
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w') as f:
            json.dump(data, f)
        QMessageBox.information(self, "成功", "窗口位置和大小已记录！", QMessageBox.Ok)

    # ========== 功能3：取消课表唤醒 ==========
    def _open_close_call_kebiao(self):
        if self.tkRun.wakeup_worker.is_running:
            QMessageBox.information(self, "提示", "已取消课表唤醒", QMessageBox.Ok)
            print("已取消课表唤醒")
            self.tkRun.wakeup_worker.stop_listen()
        else:
            QMessageBox.information(self, "提示", "已开启课表唤醒", QMessageBox.Ok)
            print("已开启课表唤醒")
            self.tkRun.wakeup_worker.start_listen()

    # ========== 功能4：调整窗口高度（修复QInputDialog用法） ==========
    def _show_adjust_height_window(self):
        current_height = self.tkRun.height()
        # 正确使用QInputDialog.getInt静态方法
        new_height, ok = QInputDialog.getInt(
            self, "调整窗口高度",
            f"当前高度：{current_height}px\n请输入新高度（px）：",
            current_height, 400, 2000, 10
        )
        if ok:
            self.tkRun.resize(self.tkRun.width(), new_height)
            QMessageBox.information(self, "成功", f"窗口高度已调整为 {new_height}px", QMessageBox.Ok)

    # ========== 功能5：创建新的课表 ==========
    def _reserve_func1(self):
        window = ScheduleEditWindow(parent=self if isinstance(self, QWidget) else None)
        window.exec_()

    # ========== 功能6：导入新的课表 ==========
    # 功能6：导入新的课表
    def _reserve_func2(self):
        # 创建导入课表窗口
        import_window = ImportScheduleWindow(self)
        if import_window.exec_() == QDialog.Accepted:
            # 获取用户选择的课表路径
            selected_path = import_window.selected_path
            if selected_path:
                # 加载选中的课表
                result = self._load_selected_schedule(selected_path)
                if result:
                    all_class_name_list, class_dir, class_timeTable, semester_start, class_dir_even = result
                    # 更新主窗口数据
                    self.tkRun.all_class_name_list = all_class_name_list
                    self.tkRun.class_dir = class_dir
                    self.tkRun.class_timeTable = class_timeTable
                    self.tkRun.semester_start_monday = semester_start
                    self.tkRun.class_dir_even = class_dir_even

                    # 重新创建按钮以显示新数据
                    self.tkRun._destroy_button()
                    self.tkRun._make_button()
                    self.tkRun._make_shouzuoye()

                     # ===== 新增：记录导入的课表路径 =====
                    try:
                        # 获取last_schedule_path.json的路径
                        last_schedule_config = last_schedule_path
                        # 写入路径到JSON文件
                        with open(last_schedule_config, 'w', encoding='utf-8') as f:
                            json.dump({"last_schedule_path": selected_path}, f, ensure_ascii=False, indent=4)
                        print(f"已记录课表路径到：{last_schedule_config}")
                    except Exception as e:
                        print(f"记录课表路径失败：{str(e)}")
                        QMessageBox.warning(self, "警告", f"课表导入成功，但记录路径失败：{str(e)}")

                    QMessageBox.information(self, "成功", "课表导入成功！", QMessageBox.Ok)

    def _reserve_func3(self):
        # 打开内置倒计时工具窗口
        window = CountdownWindow(parent=self)
        window.exec_()

    def _reserve_func4(self):
        # 启动 Windows 自带计算器
        os.startfile('calc.exe')


    def _close_main_win(self):
        if QMessageBox.question(self, "确认", "确定要关闭程序吗？", QMessageBox.Yes | QMessageBox.No) == QMessageBox.Yes:
            self.tkRun.wakeup_worker.stop_listen() # 关闭音频流
            self.deleteLater()
            self.tkRun.deleteLater()


    def _load_selected_schedule(self, file_path):
        try:
            if not os.path.isfile(file_path):  # 检查是否为文件（非目录）
                raise FileNotFoundError(f"选择的不是有效文件：{file_path}")

            with open(file_path, 'r', encoding='utf-8') as f:
                data = json.load(f)

            all_class_name_list = data.get('all_class_name_list', [])
            class_dir = {int(week_str): courses for week_str, courses in data.get('class_dir', {}).items()}
            class_timeTable = data.get('class_timeTable', {})
            # 新增：读取单双周相关字段
            semester_start = data.get('semester_start_monday', None)
            class_dir_even_raw = data.get('class_dir_even', {})
            class_dir_even = {int(k): v for k, v in class_dir_even_raw.items()} if class_dir_even_raw else {}

            if not all([all_class_name_list, class_dir, class_timeTable]):
                raise ValueError("课表文件缺少必要字段（all_class_name_list / class_dir / class_timeTable）")

            return all_class_name_list, class_dir, class_timeTable, semester_start, class_dir_even

        except Exception as e:
            QMessageBox.critical(self, "导入失败", f"无法识别课表文件：{str(e)}")
            return None

#########################################################################
#########################################################################
##########                    倒计时工具窗口 类
#########################################################################
#########################################################################

class CountdownWindow(QDialog, BaseWindow):
    DATA_FILE = "countdown_data.json"

    def __init__(self, parent=None):
        super().__init__(parent)
        self.countdowns = self._load_data()
        self._init_ui()
        self._refresh_list()

    def _load_data(self):
        path = self._get_data_path(self.DATA_FILE)
        if os.path.exists(path):
            try:
                with open(path, 'r', encoding='utf-8') as f:
                    return json.load(f)
            except Exception:
                return []
        return []

    def _save_data(self):
        path = self._get_data_path(self.DATA_FILE)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(self.countdowns, f, ensure_ascii=False, indent=4)

    def _init_ui(self):
        self.setWindowTitle('倒计时工具')
        self.setWindowIcon(QIcon(self._get_resource_path(r'icon.ico')))
        self.setModal(True)
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Dialog | Qt.WindowMinMaxButtonsHint)

        screen_rect = QDesktopWidget().availableGeometry()
        self.resize(int(screen_rect.width() * 0.35), int(screen_rect.height() * 0.5))

        self.title_bar = QWidget()
        self.title_bar.setFixedHeight(30)
        self.title_layout = QHBoxLayout(self.title_bar)
        self.title_layout.setContentsMargins(5, 0, 5, 0)
        self.title_layout.setSpacing(5)

        self.title_label = QLabel("⏰ 倒计时工具")
        self.title_label.setFont(QFont("SimHei", 12, QFont.Bold))
        self.title_layout.addWidget(self.title_label)
        self.title_layout.addStretch()

        self.close_title_btn = QPushButton("✕")
        self.close_title_btn.setFixedSize(30, 30)
        self.close_title_btn.setStyleSheet("""
            QPushButton {
                background-color: #E74C3C;
                color: white;
                border: none;
                border-radius: 3px;
                font-size: 14px;
            }
            QPushButton:hover {
                background-color: #C0392B;
            }
        """)
        self.close_title_btn.clicked.connect(self.reject)
        self.title_layout.addWidget(self.close_title_btn)

        self.main_layout = QVBoxLayout(self)
        self.main_layout.setContentsMargins(10, 0, 10, 10)
        self.main_layout.setSpacing(8)
        self.main_layout.addWidget(self.title_bar)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setFrameShape(QScrollArea.NoFrame)

        self.scroll_content = QWidget()
        self.scroll_layout = QVBoxLayout(self.scroll_content)
        self.scroll_layout.setContentsMargins(5, 5, 5, 5)
        self.scroll_layout.setSpacing(8)
        self.scroll_layout.addStretch()

        self.scroll.setWidget(self.scroll_content)
        self.main_layout.addWidget(self.scroll)

        self.bottom_layout = QHBoxLayout()

        self.add_btn = QPushButton("➕ 添加倒计时")
        self.add_btn.setMinimumHeight(40)
        self.add_btn.setFont(QFont("SimSun", 12))
        self.add_btn.clicked.connect(self._add_countdown)
        self.bottom_layout.addWidget(self.add_btn)

        self.close_btn = QPushButton("关闭")
        self.close_btn.setMinimumHeight(40)
        self.close_btn.setFont(QFont("SimSun", 12))
        self.close_btn.clicked.connect(self.reject)
        self.bottom_layout.addWidget(self.close_btn)

        self.main_layout.addLayout(self.bottom_layout)

        self.drag_pos = None
        self.title_bar.mousePressEvent = self._on_title_bar_press
        self.title_bar.mouseMoveEvent = self._on_title_bar_move

    def _on_title_bar_press(self, event):
        if event.button() == Qt.LeftButton:
            self.drag_pos = event.globalPos() - self.frameGeometry().topLeft()
            event.accept()

    def _on_title_bar_move(self, event):
        if event.buttons() == Qt.LeftButton and self.drag_pos is not None:
            self.move(event.globalPos() - self.drag_pos)
            event.accept()

    def _refresh_list(self):
        while self.scroll_layout.count() > 1:
            item = self.scroll_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        if not self.countdowns:
            empty_label = QLabel("还没有倒计时目标，点击下方按钮添加一个！")
            empty_label.setAlignment(Qt.AlignCenter)
            empty_label.setFont(QFont("SimSun", 12))
            empty_label.setStyleSheet("color: #999; padding: 40px 0;")
            self.scroll_layout.insertWidget(0, empty_label)
            return

        for i, item in enumerate(self.countdowns):
            self.scroll_layout.insertWidget(i, self._create_card(item, i))

    def _create_card(self, item, index):
        name = item.get("name", "未命名")
        date_str = item.get("date", "")

        try:
            target_date = datetime.strptime(date_str, "%Y-%m-%d").date()
            today = datetime.now().date()
            delta = (target_date - today).days
        except Exception:
            delta = None

        if delta is None:
            days_text = "日期格式错误"
        elif delta < 0:
            days_text = f"已过 {-delta} 天"
        elif delta == 0:
            days_text = "就是今天！\U0001F389"
        elif delta == 1:
            days_text = "还剩 1 天"
        else:
            days_text = f"还剩 {delta} 天"

        card = QWidget()
        card.setStyleSheet("""
            QWidget {
                background-color: #7DAAC1;
                border-radius: 8px;
            }
        """)
        card_layout = QHBoxLayout(card)
        card_layout.setContentsMargins(12, 10, 12, 10)

        info_layout = QVBoxLayout()
        info_layout.setSpacing(2)

        name_label = QLabel(name)
        name_label.setFont(QFont("SimHei", 14, QFont.Bold))
        info_layout.addWidget(name_label)

        date_label = QLabel(f"目标日期：{date_str}")
        date_label.setFont(QFont("SimSun", 10))
        date_label.setStyleSheet("color: #333;")
        info_layout.addWidget(date_label)

        days_label = QLabel(days_text)
        days_label.setFont(QFont("SimHei", 12, QFont.Bold))
        if delta is not None and delta == 0:
            days_label.setStyleSheet("color: #E74C3C;")
        elif delta is not None and delta < 0:
            days_label.setStyleSheet("color: #888;")
        else:
            days_label.setStyleSheet("color: #1A1A2E;")
        info_layout.addWidget(days_label)

        card_layout.addLayout(info_layout, stretch=1)

        del_btn = QPushButton("✕")
        del_btn.setFixedSize(32, 32)
        del_btn.setStyleSheet("""
            QPushButton {
                background-color: #C0392B;
                color: white;
                border: none;
                border-radius: 16px;
                font-size: 14px;
                font-weight: bold;
            }
            QPushButton:hover {
                background-color: #E74C3C;
            }
        """)
        del_btn.clicked.connect(lambda checked, idx=index: self._delete_countdown(idx))
        card_layout.addWidget(del_btn, alignment=Qt.AlignVCenter)

        return card

    def _add_countdown(self):
        name, ok_name = QInputDialog.getText(
            self, "添加倒计时", "倒计时名称：", QLineEdit.Normal, "高考"
        )
        if not ok_name or not name.strip():
            return

        date_str, ok_date = QInputDialog.getText(
            self, "添加倒计时", "目标日期（YYYY-MM-DD）：", QLineEdit.Normal,
            (datetime.now().date() + timedelta(days=30)).strftime("%Y-%m-%d")
        )
        if not ok_date or not date_str.strip():
            return

        try:
            datetime.strptime(date_str.strip(), "%Y-%m-%d")
        except ValueError:
            QMessageBox.warning(self, "错误", "日期格式不正确，请使用 YYYY-MM-DD 格式")
            return

        self.countdowns.append({"name": name.strip(), "date": date_str.strip()})
        self._save_data()
        self._refresh_list()

    def _delete_countdown(self, index):
        item = self.countdowns[index]
        reply = QMessageBox.question(
            self, "确认删除",
            f"确定要删除倒计时「{item['name']}」吗？",
            QMessageBox.Yes | QMessageBox.No
        )
        if reply == QMessageBox.Yes:
            self.countdowns.pop(index)
            self._save_data()
            self._refresh_list()


class EndClassScreensaverSettings(QDialog, BaseWindow):
    """屏保设置窗口"""
    def __init__(self, parent, config):
        super().__init__(parent)
        self.config = dict(config)
        self._init_ui()

    def _init_ui(self):
        self.setWindowTitle("屏保设置")
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Dialog)
        self.setModal(True)
        self.setFixedSize(420, 520)
        self.setStyleSheet("""
            QDialog {
                background-color: #1E1E2E;
            }
            QLabel {
                color: #ddd;
                font-family: "Microsoft YaHei";
                font-size: 13px;
            }
            QCheckBox {
                color: #ddd;
                font-family: "Microsoft YaHei";
                font-size: 13px;
            }
            QComboBox, QDateEdit {
                color: #ddd;
                background-color: #2A2A3E;
                border: 1px solid #444;
                border-radius: 4px;
                padding: 4px;
                font-size: 12px;
                font-family: "Microsoft YaHei";
            }
            QPushButton {
                background-color: #4A4A7C;
                color: white;
                border: none;
                border-radius: 6px;
                padding: 8px 20px;
                font-size: 14px;
                font-family: "Microsoft YaHei";
            }
            QPushButton:hover {
                background-color: #5A5A9C;
            }
        """)

        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(20, 15, 20, 15)
        main_layout.setSpacing(12)

        # 标题
        title = QLabel("⏱ 屏保设置")
        title.setStyleSheet("color: #fff; font-size: 18px; font-weight: bold;")
        title.setAlignment(Qt.AlignCenter)
        main_layout.addWidget(title)

        # 1. 启用屏保
        self.cb_enabled = QCheckBox("启用屏保模式（放学期间闲置自动全屏）")
        self.cb_enabled.setChecked(self.config.get("enabled", True))
        main_layout.addWidget(self.cb_enabled)

        # 2. 闲置时间
        idle_layout = QHBoxLayout()
        idle_layout.addWidget(QLabel("闲置时间："))
        self.spinbox_idle = QSpinBox()
        self.spinbox_idle.setRange(10, 3600)
        self.spinbox_idle.setValue(self.config.get("idle_timeout_seconds", 300))
        self.spinbox_idle.setSuffix(" 秒")
        idle_layout.addWidget(self.spinbox_idle)
        main_layout.addLayout(idle_layout)

        # 3. 显示模式
        mode_layout = QHBoxLayout()
        mode_layout.addWidget(QLabel("显示模式："))
        self.combo_mode = QComboBox()
        self.combo_mode.addItem("完全全屏（覆盖任务栏）", "fullscreen")
        self.combo_mode.addItem("窗口最大化（保留任务栏）", "maximized")
        current_mode = self.config.get("display_mode", "fullscreen")
        idx = 0 if current_mode == "fullscreen" else 1
        self.combo_mode.setCurrentIndex(idx)
        mode_layout.addWidget(self.combo_mode)
        main_layout.addLayout(mode_layout)

        # 分割线
        line1 = QLabel()
        line1.setStyleSheet("background-color: #444; max-height: 1px; min-height: 1px;")
        main_layout.addWidget(line1)

        # 4. 中高考倒计时
        self.cb_exam = QCheckBox("显示中/高考倒计时")
        self.cb_exam.setChecked(self.config.get("show_gaokao_zhongkao", True))
        self.cb_exam.toggled.connect(self._toggle_exam_dates)
        main_layout.addWidget(self.cb_exam)

        # 高考日期
        gaokao_layout = QHBoxLayout()
        gaokao_layout.addWidget(QLabel("高考日期："))
        self.date_gaokao = QDateEdit()
        self.date_gaokao.setCalendarPopup(True)
        self.date_gaokao.setDisplayFormat("yyyy-MM-dd")
        try:
            self.date_gaokao.setDate(QDate.fromString(self.config.get("gaokao_date", "2028-06-07"), "yyyy-MM-dd"))
        except Exception:
            self.date_gaokao.setDate(QDate.currentDate())
        gaokao_layout.addWidget(self.date_gaokao)
        main_layout.addLayout(gaokao_layout)

        # 中考日期
        zhongkao_layout = QHBoxLayout()
        zhongkao_layout.addWidget(QLabel("中考日期："))
        self.date_zhongkao = QDateEdit()
        self.date_zhongkao.setCalendarPopup(True)
        self.date_zhongkao.setDisplayFormat("yyyy-MM-dd")
        try:
            self.date_zhongkao.setDate(QDate.fromString(self.config.get("zhongkao_date", "2028-06-15"), "yyyy-MM-dd"))
        except Exception:
            self.date_zhongkao.setDate(QDate.currentDate())
        zhongkao_layout.addWidget(self.date_zhongkao)
        main_layout.addLayout(zhongkao_layout)

        # 分割线
        line2 = QLabel()
        line2.setStyleSheet("background-color: #444; max-height: 1px; min-height: 1px;")
        main_layout.addWidget(line2)

        # 5. 自定义倒计时
        self.cb_custom = QCheckBox("显示自定义倒计时")
        self.cb_custom.setChecked(self.config.get("show_custom_countdowns", True))
        main_layout.addWidget(self.cb_custom)

        # 管理按钮
        self.manage_btn = QPushButton("📋 管理自定义倒计时")
        self.manage_btn.clicked.connect(self._open_countdown_manager)
        main_layout.addWidget(self.manage_btn)

        # 分割线
        line3 = QLabel()
        line3.setStyleSheet("background-color: #444; max-height: 1px; min-height: 1px;")
        main_layout.addWidget(line3)

        # 6. 提示标签
        hint = QLabel("💡 提示：屏保仅在放学期间生效。移动鼠标或按键即可退出屏保。")
        hint.setStyleSheet("color: #888; font-size: 11px;")
        hint.setWordWrap(True)
        main_layout.addWidget(hint)

        # 按钮
        btn_layout = QHBoxLayout()
        save_btn = QPushButton("保存")
        save_btn.clicked.connect(self.accept)
        cancel_btn = QPushButton("取消")
        cancel_btn.setStyleSheet("background-color: #555;")
        cancel_btn.clicked.connect(self.reject)
        btn_layout.addWidget(save_btn)
        btn_layout.addWidget(cancel_btn)
        main_layout.addLayout(btn_layout)

    def _toggle_exam_dates(self, checked):
        self.date_gaokao.setEnabled(checked)
        self.date_zhongkao.setEnabled(checked)

    def _open_countdown_manager(self):
        CountdownWindow(self).exec_()

    def get_config(self):
        return {
            "enabled": self.cb_enabled.isChecked(),
            "idle_timeout_seconds": self.spinbox_idle.value(),
            "display_mode": self.combo_mode.currentData(),
            "show_gaokao_zhongkao": self.cb_exam.isChecked(),
            "show_custom_countdowns": self.cb_custom.isChecked(),
            "gaokao_date": self.date_gaokao.date().toString("yyyy-MM-dd"),
            "zhongkao_date": self.date_zhongkao.date().toString("yyyy-MM-dd")
        }


#########################################################################
#########################################################################
##########                    导入课表的窗口 类
#########################################################################
#########################################################################

class ImportScheduleWindow(QDialog, BaseWindow):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.selected_path = None
        self._init_ui()

    def _init_ui(self):
        self.setWindowTitle("选择课表JSON文件")
        self.setFixedSize(400, 150)
        layout = QVBoxLayout(self)

        # 添加文件选择按钮
        select_btn = QPushButton("浏览并选择课表文件（.json）")
        select_btn.clicked.connect(self._select_file)
        layout.addWidget(select_btn)

        # 确认/取消按钮
        btn_layout = QHBoxLayout()
        confirm_btn = QPushButton("确认")
        confirm_btn.clicked.connect(self.accept)
        cancel_btn = QPushButton("取消")
        cancel_btn.clicked.connect(self.reject)
        btn_layout.addWidget(confirm_btn)
        btn_layout.addWidget(cancel_btn)
        layout.addLayout(btn_layout)

    def _select_file(self):
        # 打开文件选择对话框，只显示 JSON 文件
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            "选择课表文件",
            data_dir_path,  # 将目录路径作为默认打开目录
            "JSON Files (*.json);;All Files (*)",
            initialFilter="JSON Files (*.json)"  # 指定初始过滤器为 JSON 文件
        )
        if file_path:
            self.selected_path = file_path
            QMessageBox.information(self, "提示", f"已选择文件：{file_path}")

    def _on_title_bar_press(self, event):
        if event.button() == Qt.LeftButton:
            self.drag_pos = event.globalPos() - self.frameGeometry().topLeft()
            event.accept()

    def _on_title_bar_move(self, event):
        if event.buttons() == Qt.LeftButton and self.drag_pos is not None:
            self.move(event.globalPos() - self.drag_pos)
            event.accept()

    def _load_schedule_files(self):
        """加载C盘database文件夹下的课表文件"""
        self.file_list.clear()
        database_path = data_dir_path

        try:
            # 确保文件夹存在
            os.makedirs(database_path, exist_ok=True)

            # 获取所有json文件
            for file_name in os.listdir(database_path):
                if file_name.endswith(".json"):
                    # 只添加看起来像课表的文件
                    item = QListWidgetItem(file_name)
                    item.setData(Qt.UserRole, os.path.join(database_path, file_name))
                    self.file_list.addItem(item)

            if self.file_list.count() == 0:
                self.file_list.addItem("未找到课表文件，请在C:\\database下放置json格式的课表文件")

        except Exception as e:
            self.file_list.addItem(f"加载文件失败: {str(e)}")

    def _confirm_selection(self):
        """确认选择的课表文件"""
        selected_item = self.file_list.currentItem()
        if not selected_item:
            QMessageBox.warning(self, "提示", "请先选择一个课表文件", QMessageBox.Ok)
            return

        file_path = selected_item.data(Qt.UserRole)
        if not file_path or not os.path.isfile(file_path):
            QMessageBox.warning(self, "提示", "请选择有效的课表文件", QMessageBox.Ok)
            return

        self.selected_path = file_path
        self.accept()

#########################################################################
#########################################################################
##########                      引导 类
#########################################################################
#########################################################################


class ScheduleEditWindow(QDialog, BaseWindow):
    def __init__(self, is_used=True, parent=None):
        super().__init__(parent)
        self.is_used = is_used
        self.dataset_name = ""
        self.current_page = 0  # 0:欢迎页 1:时间配置页 2-6:周一至周五 7:完成页
        self.week_names = {2: "周一", 3: "周二", 4: "周三", 5: "周四", 6: "周五"}
        self.temp_schedule = {i: {"早读": "", "上午": [], "下午": []} for i in range(2, 7)}

        # 单双周支持
        self.semester_start_monday = ""
        self.has_even_week = False
        self.temp_schedule_even = {i: {"早读": "", "上午": [], "下午": []} for i in range(2, 7)}
        self._current_is_even_week = False  # 当前录入的是单周还是双周

        # 屏保配置 + 默认考试日期
        self.screensaver_config = dict(DEFAULT_SCREENSAVER_CONFIG)

        # 时间配置相关变量
        self.zaodu_start = ""
        self.zaodu_end = ""
        self.am_courses = []  # 格式: [{"start": "", "end": ""}, ...]
        self.pm_courses = []  # 格式: [{"start": "", "end": ""}, ...]
        self.hide_minute = 0
        self.show_minute = 0

        # 初始化屏幕适配比例
        self._init_scale_factor()

        self._init_ui()

    def _init_scale_factor(self):
        """初始化屏幕缩放比例，用于适配不同分辨率"""
        # 获取屏幕尺寸
        screen = QApplication.primaryScreen()
        screen_geometry = screen.geometry()
        screen_width = screen_geometry.width()
        screen_height = screen_geometry.height()

        # 基准分辨率（1920*1080），以此为基准计算缩放比例
        base_width = 1920
        base_height = 1080

        # 计算宽/高缩放比例，取较小值避免过度缩放
        self.scale_factor = min(screen_width / base_width, screen_height / base_height)
        # 限制缩放范围（0.8~1.5倍），避免极端分辨率出错
        self.scale_factor = max(0.8, min(1.5, self.scale_factor))

        # 动态计算字体大小（基准值*缩放比例）
        self.font_title_size = int(16 * self.scale_factor)  # 标题字体基准16
        self.font_main_size = int(12 * self.scale_factor)   # 主字体基准12
        self.font_btn_size = int(11 * self.scale_factor)    # 按钮字体基准11

        # 动态计算控件尺寸/间距（基准值*缩放比例）
        self.window_width = int(550 * self.scale_factor)    # 窗口宽度基准550
        self.window_height = int(850 * self.scale_factor)   # 窗口高度基准850
        self.title_bar_height = int(25 * self.scale_factor) # 标题栏高度基准25
        self.layout_margin = int(15 * self.scale_factor)    # 布局边距基准15
        self.layout_spacing = int(10 * self.scale_factor)   # 布局间距基准10
        self.small_spacing = int(4 * self.scale_factor)     # 小间距基准4


    def _init_ui(self):
        self.setWindowTitle("课表录入工具")
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Dialog)
        self.setModal(True)
        # 替换固定尺寸为动态计算的尺寸
        self.setFixedSize(self.window_width, self.window_height)
        self.setStyleSheet(STYLE_BACKGROUND)

        self.main_layout = QVBoxLayout(self)
        # 替换固定边距/间距为动态值
        self.main_layout.setContentsMargins(self.layout_margin, self.layout_margin//2, self.layout_margin, self.layout_margin//2)
        self.main_layout.setSpacing(self.layout_spacing)

        # 标题栏
        self.title_bar = QWidget()
        # 替换固定高度为动态值
        self.title_bar.setFixedHeight(self.title_bar_height)
        self.title_layout = QHBoxLayout(self.title_bar)
        self.title_layout.setContentsMargins(self.layout_margin//3, 0, self.layout_margin//3, 0)
        self.title_layout.setSpacing(self.layout_spacing//2)
        self.title_label = QLabel("课表录入工具")
        # 动态设置字体大小
        self.title_label.setFont(QFont("SimHei", self.font_title_size, QFont.Bold))  # 替换原FONT_TITLE
        self.title_layout.addWidget(self.title_label)
        self.title_layout.addStretch()
        self.close_btn = QPushButton("×")
        self.close_btn.setStyleSheet(STYLE_CLOSE_BTN)
        # 按钮字体自适应
        self.close_btn.setFont(QFont("SimHei", self.font_btn_size))
        if self.is_used:
            self.close_btn.clicked.connect(self.deleteLater)
        else:
            self.close_btn.clicked.connect(QApplication.quit)
        self.title_layout.addWidget(self.close_btn)
        self.main_layout.addWidget(self.title_bar)

        # 内容区域
        self.content_widget = QWidget()
        self.content_layout = QVBoxLayout(self.content_widget)
        self.content_layout.setContentsMargins(self.layout_margin//2, self.layout_margin//3, self.layout_margin//2, self.layout_margin//3)
        self.content_layout.setSpacing(self.small_spacing*2)
        self.main_layout.addWidget(self.content_widget, stretch=1)

        # 默认课程名称列表
        self.default_course_names = [
            "语文", "数学", "英语", "物理", "化学", "生物",
            "历史", "政治", "地理", "音乐", "美术", "体育",
            "信息", "班会", "自习", "阅读", "心理", "社团"
        ]

        # 按钮区域
        self.btn_widget = QWidget()
        self.btn_layout = QHBoxLayout(self.btn_widget)
        self.btn_layout.setContentsMargins(0, self.layout_margin//3, 0, self.layout_margin//3)
        self.btn_layout.setSpacing(self.layout_spacing)
        self.main_layout.addWidget(self.btn_widget)

        self._show_welcome_page()

        self.drag_pos = None
        self.title_bar.mousePressEvent = self._on_title_bar_press
        self.title_bar.mouseMoveEvent = self._on_title_bar_move

        if not self.is_used:
            QMessageBox.information(None,
                                    "提示",
                                    "检测到您未使用过，请先创建课表，再关闭重启。")


    def _on_title_bar_press(self, event):
        if event.button() == Qt.LeftButton:
            self.drag_pos = event.globalPos() - self.frameGeometry().topLeft()
            event.accept()

    def _on_title_bar_move(self, event):
        if event.buttons() == Qt.LeftButton and self.drag_pos is not None:
            self.move(event.globalPos() - self.drag_pos)
            event.accept()

    def _clear_content(self):
        """彻底清空内容区域"""
        while self.content_layout.count():
            item = self.content_layout.takeAt(0)
            widget = item.widget()
            if widget:
                widget.deleteLater()
            else:
                layout = item.layout()
                if layout:
                    while layout.count():
                        sub_item = layout.takeAt(0)
                        sub_widget = sub_item.widget()
                        if sub_widget:
                            sub_widget.deleteLater()
                    layout.deleteLater()

    def _clear_buttons(self):
        """清空按钮区域"""
        while self.btn_layout.count():
            item = self.btn_layout.takeAt(0)
            widget = item.widget()
            if widget:
                widget.deleteLater()

    def _show_welcome_page(self):
        self.current_page = 0
        self._clear_content()
        self._clear_buttons()

        guide_label = QLabel(
            "欢迎使用课表录入工具！\n\n"
            "1. 输入班级名称（如“高一1班”）\n"
            "2. 点击开始录入，先配置全局时间和课程时间\n"
            "3. 分页填写周一至周五的课程名称\n"
            "4. 完成后生成标准课表JSON文件"
        )
        guide_label.setWordWrap(True)
        guide_label.setAlignment(Qt.AlignCenter)
        # 动态设置主字体
        guide_label.setFont(QFont("SimHei", self.font_main_size))  # 替换原FONT_MAIN
        self.content_layout.addWidget(guide_label, alignment=Qt.AlignCenter)

        # 班级名称输入框
        name_widget = QWidget()
        name_layout = QHBoxLayout(name_widget)
        name_layout.setContentsMargins(self.layout_margin*2//3, 0, self.layout_margin*2//3, 0)

        # 年级下拉框
        grade_label = QLabel("年级：")
        grade_label.setFont(QFont("SimHei", self.font_main_size))
        self.grade_combo = QComboBox()
        # 下拉框字体/尺寸自适应
        self.grade_combo.setFont(QFont("SimHei", self.font_main_size))
        self.grade_combo.setMinimumHeight(int(30 * self.scale_factor))  # 下拉框高度自适应
        self.grade_combo.addItems(["初一", "初二", "初三", "高一", "高二", "高三"])
        name_layout.addWidget(grade_label)
        name_layout.addWidget(self.grade_combo)

        # 班级下拉框
        class_label = QLabel("班级：")
        class_label.setFont(QFont("SimHei", self.font_main_size))
        self.class_combo = QComboBox()
        self.class_combo.setFont(QFont("SimHei", self.font_main_size))
        self.class_combo.setMinimumHeight(int(30 * self.scale_factor))
        self.class_combo.addItems([f"{i}班" for i in range(1, 31)])  # 1-30班
        name_layout.addWidget(class_label)
        name_layout.addWidget(self.class_combo)

        self.content_layout.addWidget(name_widget, alignment=Qt.AlignCenter)

        # 学期起始日期选择
        date_widget = QWidget()
        date_layout = QHBoxLayout(date_widget)
        date_layout.setContentsMargins(self.layout_margin*2//3, 0, self.layout_margin*2//3, 0)

        date_label = QLabel("学期起始周一：")
        date_label.setFont(QFont("SimHei", self.font_main_size))
        self.semester_date_edit = QDateEdit()
        self.semester_date_edit.setCalendarPopup(True)
        self.semester_date_edit.setDate(QDate.currentDate())
        self.semester_date_edit.setDisplayFormat("yyyy-MM-dd")
        self.semester_date_edit.setFont(QFont("SimHei", self.font_main_size))
        self.semester_date_edit.setMinimumHeight(int(30 * self.scale_factor))

        date_layout.addWidget(date_label)
        date_layout.addWidget(self.semester_date_edit)
        self.content_layout.addWidget(date_widget, alignment=Qt.AlignCenter)

        # 双周课表勾选
        self.even_week_checkbox = QCheckBox("是否录入双周课表")
        self.even_week_checkbox.setFont(QFont("SimHei", self.font_main_size))
        self.content_layout.addWidget(self.even_week_checkbox, alignment=Qt.AlignCenter)

        self.start_btn = QPushButton("开始录入")
        self.start_btn.setStyleSheet(STYLE_NORMAL_BTN)
        # 按钮字体/尺寸自适应
        self.start_btn.setFont(QFont("SimHei", self.font_btn_size))
        self.start_btn.setMinimumHeight(int(35 * self.scale_factor))
        self.start_btn.clicked.connect(self._to_time_config_page)
        self.btn_layout.addStretch()
        self.btn_layout.addWidget(self.start_btn)
        self.btn_layout.addStretch()


    def _show_time_config_page(self):
        self.current_page = 1
        self._clear_content()
        self._clear_buttons()

        title_label = QLabel("时间全局配置")
        title_label.setFont(FONT_TITLE)
        title_label.setAlignment(Qt.AlignCenter)
        self.content_layout.addWidget(title_label)

        # 全局隐藏/显示分钟数
        global_widget = QWidget()
        global_layout = QHBoxLayout(global_widget)

        global_layout.addWidget(QLabel("课前最小化分钟数："))
        self.hide_minute_input = QLineEdit()
        self.hide_minute_input.setPlaceholderText("如 1 表示课前1分钟最小化")
        self.hide_minute_input.setText("1")
        global_layout.addWidget(self.hide_minute_input)

        global_layout.addWidget(QLabel("课后恢复显示分钟数："))
        self.show_minute_input = QLineEdit()
        self.show_minute_input.setPlaceholderText("如 1 表示课后1分钟恢复")
        self.show_minute_input.setText("1")
        global_layout.addWidget(self.show_minute_input)

        self.content_layout.addWidget(global_widget)

        # 早读时间配置
        zaodu_widget = QWidget()
        zaodu_layout = QVBoxLayout(zaodu_widget)

        zaodu_title = QLabel("早读时间配置")
        zaodu_title.setFont(FONT_MAIN)
        zaodu_layout.addWidget(zaodu_title)

        zaodu_time_layout = QHBoxLayout()
        zaodu_time_layout.addWidget(QLabel("开始时间："))
        self.zaodu_start_input = QLineEdit()
        self.zaodu_start_input.setPlaceholderText("例如 07:30:00")
        self.zaodu_start_input.setText("07:30:00")
        zaodu_time_layout.addWidget(self.zaodu_start_input)

        zaodu_time_layout.addWidget(QLabel("结束时间："))
        self.zaodu_end_input = QLineEdit()
        self.zaodu_end_input.setPlaceholderText("例如 07:50:00")
        self.zaodu_end_input.setText("07:50:00")
        zaodu_time_layout.addWidget(self.zaodu_end_input)

        zaodu_layout.addLayout(zaodu_time_layout)
        self.content_layout.addWidget(zaodu_widget)

        # 上午课程时间配置
        am_widget = QWidget()
        am_layout = QVBoxLayout(am_widget)
        am_title = QLabel("上午课程时间配置")
        am_title.setFont(FONT_MAIN)
        am_layout.addWidget(am_title)

        self.am_course_layout = QVBoxLayout()
        self.am_course_layout.setSpacing(5)
        am_layout.addLayout(self.am_course_layout)

        am_btn_layout = QHBoxLayout()
        self.add_am_btn = QPushButton("新增上午课程")
        self.add_am_btn.setStyleSheet(STYLE_NORMAL_BTN)
        self.add_am_btn.clicked.connect(lambda: self._add_course_time("am"))
        self.del_am_btn = QPushButton("删除最后一节")
        self.del_am_btn.setStyleSheet(STYLE_NORMAL_BTN)
        self.del_am_btn.clicked.connect(lambda: self._del_course_time("am"))
        am_btn_layout.addWidget(self.add_am_btn)
        am_btn_layout.addWidget(self.del_am_btn)
        am_layout.addLayout(am_btn_layout)
        self.content_layout.addWidget(am_widget)

        # 下午课程时间配置
        pm_widget = QWidget()
        pm_layout = QVBoxLayout(pm_widget)
        pm_title = QLabel("下午课程时间配置")
        pm_title.setFont(FONT_MAIN)
        pm_layout.addWidget(pm_title)

        self.pm_course_layout = QVBoxLayout()
        self.pm_course_layout.setSpacing(5)
        pm_layout.addLayout(self.pm_course_layout)

        pm_btn_layout = QHBoxLayout()
        self.add_pm_btn = QPushButton("新增下午课程")
        self.add_pm_btn.setStyleSheet(STYLE_NORMAL_BTN)
        self.add_pm_btn.clicked.connect(lambda: self._add_course_time("pm"))
        self.del_pm_btn = QPushButton("删除最后一节")
        self.del_pm_btn.setStyleSheet(STYLE_NORMAL_BTN)
        self.del_pm_btn.clicked.connect(lambda: self._del_course_time("pm"))
        pm_btn_layout.addWidget(self.add_pm_btn)
        pm_btn_layout.addWidget(self.del_pm_btn)
        pm_layout.addLayout(pm_btn_layout)
        self.content_layout.addWidget(pm_widget)

        # 默认添加上午5节课和下午3节课，并设置时间
        default_am_times = [
            ("07:55:00", "08:40:00"),
            ("08:55:00", "09:35:00"),
            ("09:45:00", "10:30:00"),
            ("10:40:00", "11:25:00"),
            ("11:40:00", "12:25:00")
        ]
        default_pm_times = [
            ("14:00:00", "14:45:00"),
            ("14:55:00", "15:40:00"),
            ("15:50:00", "16:35:00")
        ]

        for start, end in default_am_times:
            self._add_course_time("am", init=False, start_time=start, end_time=end)
        for start, end in default_pm_times:
            self._add_course_time("pm", init=False, start_time=start, end_time=end)

        # 确认按钮
        self.confirm_time_btn = QPushButton("确认时间配置")
        self.confirm_time_btn.setStyleSheet(STYLE_NORMAL_BTN)
        self.confirm_time_btn.clicked.connect(self._save_time_config)
        self.btn_layout.addStretch()
        self.btn_layout.addWidget(self.confirm_time_btn)
        self.btn_layout.addStretch()


    def _add_course_time(self, area, init=False, start_time=None, end_time=None):
        """添加课程时间输入项"""
        layout = self.am_course_layout if area == "am" else self.pm_course_layout
        courses = self.am_courses if area == "am" else self.pm_courses

        course_index = len(courses) + 1
        time_widget = QWidget()
        time_layout = QHBoxLayout(time_widget)
        time_layout.setContentsMargins(0, 0, 0, 0)

        time_layout.addWidget(QLabel(f"第{course_index}节："))
        start_input = QLineEdit()
        start_input.setPlaceholderText("开始时间 如 08:00:00")
        if start_time:
            start_input.setText(start_time)
        time_layout.addWidget(start_input)

        time_layout.addWidget(QLabel("结束时间："))
        end_input = QLineEdit()
        end_input.setPlaceholderText("结束时间 如 08:40:00")
        if end_time:
            end_input.setText(end_time)
        time_layout.addWidget(end_input)

        layout.addWidget(time_widget)
        courses.append({"start": start_input, "end": end_input, "widget": time_widget})


    def _del_course_time(self, area):
        """删除最后一节课程时间"""
        layout = self.am_course_layout if area == "am" else self.pm_course_layout
        courses = self.am_courses if area == "am" else self.pm_courses

        if len(courses) <= 1:
            QMessageBox.warning(self, "提示", "至少保留1节课程")
            return

        course = courses.pop()
        course["widget"].deleteLater()

    def _save_time_config(self):
        """保存时间配置并进入周一课程录入"""
        # 验证全局配置
        try:
            self.hide_minute = int(self.hide_minute_input.text().strip())
            self.show_minute = int(self.show_minute_input.text().strip())
            if self.hide_minute < 0 or self.show_minute < 0:
                raise ValueError
        except ValueError:
            QMessageBox.warning(self, "错误", "隐藏/显示分钟数必须为非负整数")
            return

        # 验证早读时间
        self.zaodu_start = self.zaodu_start_input.text().strip()
        self.zaodu_end = self.zaodu_end_input.text().strip()
        if not self.zaodu_start or not self.zaodu_end:
            QMessageBox.warning(self, "错误", "请填写早读的开始和结束时间")
            return

        # 验证上午课程时间
        self.am_courses_data = []
        for course in self.am_courses:
            start = course["start"].text().strip()
            end = course["end"].text().strip()
            if not start or not end:
                QMessageBox.warning(self, "错误", "请填写完整的上午课程时间")
                return
            self.am_courses_data.append({"start": start, "end": end})

        # 验证下午课程时间
        self.pm_courses_data = []
        for course in self.pm_courses:
            start = course["start"].text().strip()
            end = course["end"].text().strip()
            if not start or not end:
                QMessageBox.warning(self, "错误", "请填写完整的下午课程时间")
                return
            self.pm_courses_data.append({"start": start, "end": end})

        # 进入周一课程录入
        self._show_week_page(2)

    def _show_week_page(self, week, is_even_week=False):
        self.current_page = week
        is_even = is_even_week
        self._current_is_even_week = is_even
        self._clear_content()
        self._clear_buttons()

        week_label = self.week_names[week]
        mode_label = " (双周)" if is_even else " (单周)"
        title_label = QLabel(f"当前编辑：{week_label} 课表{mode_label}")
        # 标题字体自适应
        title_label.setFont(QFont("SimHei", self.font_title_size, QFont.Bold))
        title_label.setAlignment(Qt.AlignCenter)
        self.content_layout.addWidget(title_label)

        # 早读课程
        zaodu_widget = QWidget()
        zaodu_layout = QHBoxLayout(zaodu_widget)
        zaodu_label = QLabel("早读")
        zaodu_label.setStyleSheet(STYLE_AM_PM_LABEL)
        zaodu_label.setAlignment(Qt.AlignCenter)
        zaodu_label.setFont(QFont("SimHei", self.font_main_size))
        zaodu_layout.addWidget(zaodu_label)

        # 1. 把单行输入框换成下拉选择框
        self.zaodu_input = QComboBox()
        # 下拉框字体/尺寸自适应
        self.zaodu_input.setFont(QFont("SimHei", self.font_main_size))
        self.zaodu_input.setMinimumHeight(int(30 * self.scale_factor))
        # 2. 添加预设的课程选项（和你之前扩展的default_course_names一致）
        self.zaodu_input.addItems(self.default_course_names)
        # 3. 可选：设置默认选中项（比如默认选“语文”）
        self.zaodu_input.setCurrentText("语文")
        # 4. 保留布局添加逻辑
        zaodu_layout.addWidget(self.zaodu_input)

        self.content_layout.addWidget(zaodu_widget)

        # 上午课程
        am_widget = QWidget()
        am_layout = QHBoxLayout(am_widget)
        am_label = QLabel("上午")
        am_label.setStyleSheet(STYLE_AM_PM_LABEL)
        am_label.setAlignment(Qt.AlignCenter)
        am_label.setFont(QFont("SimHei", self.font_main_size))
        am_layout.addWidget(am_label)
        self.am_course_input_layout = QVBoxLayout()
        self.am_course_input_layout.setSpacing(self.small_spacing)
        am_layout.addLayout(self.am_course_input_layout, stretch=1)
        self.content_layout.addWidget(am_widget)

        # 下午课程
        pm_widget = QWidget()
        pm_layout = QHBoxLayout(pm_widget)
        pm_label = QLabel("下午")
        pm_label.setStyleSheet(STYLE_AM_PM_LABEL)
        pm_label.setAlignment(Qt.AlignCenter)
        pm_label.setFont(QFont("SimHei", self.font_main_size))
        pm_layout.addWidget(pm_label)
        self.pm_course_input_layout = QVBoxLayout()
        self.pm_course_input_layout.setSpacing(self.small_spacing)
        pm_layout.addLayout(self.pm_course_input_layout, stretch=1)
        self.content_layout.addWidget(pm_widget)

        # 加载已有的课程数据
        self._load_week_courses(week)

        # 导航按钮
        self.prev_week_btn = QPushButton("上一页")
        self.prev_week_btn.setStyleSheet(STYLE_NORMAL_BTN)
        self.prev_week_btn.setFont(QFont("SimHei", self.font_btn_size))
        self.prev_week_btn.setMinimumHeight(int(35 * self.scale_factor))
        self.prev_week_btn.clicked.connect(self._to_prev_week)
        self.prev_week_btn.setEnabled(week > 2)

        self.next_week_btn = QPushButton("下一页")
        self.next_week_btn.setStyleSheet(STYLE_NORMAL_BTN)
        self.next_week_btn.setFont(QFont("SimHei", self.font_btn_size))
        self.next_week_btn.setMinimumHeight(int(35 * self.scale_factor))
        # 周五时根据模式设置按钮文字和动作
        if week == 6:
            if is_even:
                self.next_week_btn.setText("完成录入")
                self.next_week_btn.clicked.connect(self._to_finish_page)
            elif self.has_even_week:
                # 单周周五 + 勾选双周 → 提示进入双周
                self.next_week_btn.setText("录入双周课表")
                self.next_week_btn.clicked.connect(self._to_next_week)
            else:
                self.next_week_btn.setText("完成录入")
                self.next_week_btn.clicked.connect(self._to_finish_page)
        else:
            self.next_week_btn.clicked.connect(self._to_next_week)

        self.btn_layout.addWidget(self.prev_week_btn)
        self.btn_layout.addStretch()
        self.btn_layout.addWidget(self.next_week_btn)


    def _load_week_courses(self, week):
        """加载某天的课程输入框，包括早读"""
        # 根据当前单双周模式选择数据源
        source = self.temp_schedule_even if getattr(self, '_current_is_even_week', False) else self.temp_schedule

        while self.am_course_input_layout.count():
            item = self.am_course_input_layout.takeAt(0)
            widget = item.widget()
            if widget:
                widget.deleteLater()
        while self.pm_course_input_layout.count():
            item = self.pm_course_input_layout.takeAt(0)
            widget = item.widget()
            if widget:
                widget.deleteLater()

        # 早读 - 把 setText 改成 setCurrentText（适配QComboBox）
        zaodu_course = source[week].get("早读", "")
        self.zaodu_input.setCurrentText(zaodu_course if zaodu_course else self.default_course_names[0])

        # 上午课程 - 替换为下拉框
        am_courses = source[week]["上午"]
        for i in range(len(self.am_courses_data)):
            # 把 QLineEdit 换成 QComboBox
            course_input = QComboBox()
            # 下拉框字体/尺寸自适应
            course_input.setFont(QFont("SimHei", self.font_main_size))
            course_input.setMinimumHeight(int(30 * self.scale_factor))
            course_input.addItems(self.default_course_names)  # 添加预设课程选项
            # 保持原有默认值逻辑，仅适配下拉框
            if i < len(am_courses) and am_courses[i].strip():
                # 兼容已保存的非预设课程
                if am_courses[i] in self.default_course_names:
                    course_input.setCurrentText(am_courses[i])
                else:
                    course_input.addItem(am_courses[i])
                    course_input.setCurrentText(am_courses[i])
            else:
                course_input.setCurrentIndex(i % len(self.default_course_names))
            self.am_course_input_layout.addWidget(course_input)

        # 下午课程 - 替换为下拉框
        pm_courses = source[week]["下午"]
        for i in range(len(self.pm_courses_data)):
            # 把 QLineEdit 换成 QComboBox
            course_input = QComboBox()
            # 下拉框字体/尺寸自适应
            course_input.setFont(QFont("SimHei", self.font_main_size))
            course_input.setMinimumHeight(int(30 * self.scale_factor))
            course_input.addItems(self.default_course_names)  # 添加预设课程选项
            # 保持原有默认值逻辑，仅适配下拉框
            if i < len(pm_courses) and pm_courses[i].strip():
                # 兼容已保存的非预设课程
                if pm_courses[i] in self.default_course_names:
                    course_input.setCurrentText(pm_courses[i])
                else:
                    course_input.addItem(pm_courses[i])
                    course_input.setCurrentText(pm_courses[i])
            else:
                course_input.setCurrentIndex(i % len(self.default_course_names))
            self.pm_course_input_layout.addWidget(course_input)


    def _add_week_course(self, area, week):
        """新增课程输入框（实际课程数不能超过时间配置的课程数）"""
        layout = self.am_course_input_layout if area == "am" else self.pm_course_input_layout
        max_count = len(self.am_courses_data) if area == "am" else len(self.pm_courses_data)

        if layout.count() >= max_count:
            QMessageBox.warning(self, "提示", f"最多只能添加{max_count}节课程（与时间配置一致）")
            return

        course_index = layout.count() + 1
        # 把 QLineEdit 换成 QComboBox
        course_input = QComboBox()
        course_input.addItems(self.default_course_names)  # 添加预设课程选项
        course_input.setCurrentIndex((course_index-1) % len(self.default_course_names))  # 保持原有默认值逻辑
        layout.addWidget(course_input)


    def _del_week_course(self, area, week):
        """删除最后一节课程输入框"""
        layout = self.am_course_input_layout if area == "am" else self.pm_course_input_layout

        if layout.count() <= 0:
            return

        item = layout.takeAt(layout.count() - 1)
        widget = item.widget()
        if widget:
            widget.deleteLater()

    def _save_week_courses(self, week):
        """保存某天的课程数据，包括早读"""
        # 根据当前单双周模式选择目标
        target = self.temp_schedule_even if getattr(self, '_current_is_even_week', False) else self.temp_schedule

        # 早读（已改，保持不变）
        zaodu_course = self.zaodu_input.currentText().strip()
        target[week]["早读"] = zaodu_course if zaodu_course else "早读"

        # 保存上午课程 - 适配下拉框取值
        am_courses = []
        for i in range(self.am_course_input_layout.count()):
            input_widget = self.am_course_input_layout.itemAt(i).widget()
            # 把 text() 换成 currentText()
            course_name = input_widget.currentText().strip()
            am_courses.append(course_name if course_name else f"上午第{i+1}节")
        target[week]["上午"] = am_courses

        # 保存下午课程 - 适配下拉框取值
        pm_courses = []
        for i in range(self.pm_course_input_layout.count()):
            input_widget = self.pm_course_input_layout.itemAt(i).widget()
            # 把 text() 换成 currentText()
            course_name = input_widget.currentText().strip()
            pm_courses.append(course_name if course_name else f"下午第{i+1}节")
        target[week]["下午"] = pm_courses

    def _to_prev_week(self):
        self._save_week_courses(self.current_page)
        self._show_week_page(self.current_page - 1)

    def _to_next_week(self):
        self._save_week_courses(self.current_page)
        is_even = getattr(self, '_current_is_even_week', False)
        # 双周周五 → 完成页
        if self.current_page == 6 and is_even:
            self._show_finish_page()
        # 单周周五 + 勾选了双周 → 进入双周周一
        elif self.current_page == 6 and self.has_even_week:
            self._show_week_page(2, is_even_week=True)
        else:
            self._show_week_page(self.current_page + 1)

    def _to_finish_page(self):
        self._save_week_courses(self.current_page)
        is_even = getattr(self, '_current_is_even_week', False)
        # 单周周五 + 勾选了双周 → 进入双周周一
        if self.current_page == 6 and not is_even and self.has_even_week:
            self._show_week_page(2, is_even_week=True)
            return
        self._show_finish_page()

    def _show_finish_page(self):
        self.current_page = 7
        self._clear_content()
        self._clear_buttons()

        title_label = QLabel("课表录入完成 - 预览")
        title_label.setFont(FONT_TITLE)
        title_label.setAlignment(Qt.AlignCenter)
        self.content_layout.addWidget(title_label)

        self.preview_text = QTextEdit()
        self.preview_text.setReadOnly(True)
        self.preview_text.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.content_layout.addWidget(self.preview_text, stretch=1)

        self._generate_preview()

        self.generate_json_btn = QPushButton("生成JSON文件")
        self.generate_json_btn.setStyleSheet(STYLE_NORMAL_BTN)
        self.generate_json_btn.clicked.connect(self._generate_final_json)
        self.back_edit_btn = QPushButton("返回修改")
        self.back_edit_btn.setStyleSheet(STYLE_NORMAL_BTN)
        self.back_edit_btn.clicked.connect(lambda: self._show_week_page(6))

        self.btn_layout.addStretch()
        self.btn_layout.addWidget(self.back_edit_btn)
        self.btn_layout.addWidget(self.generate_json_btn)
        self.btn_layout.addStretch()

    def _generate_preview(self):
        """生成预览内容"""
        preview_content = f"班级名称：{self.dataset_name}\n\n"
        preview_content += f"全局时间配置：\n"
        preview_content += f"  课前最小化分钟数：{self.hide_minute}\n"
        preview_content += f"  课后恢复显示分钟数：{self.show_minute}\n\n"

        preview_content += f"早读时间：{self.zaodu_start} - {self.zaodu_end}\n\n"

        preview_content += f"上午课程时间（共{len(self.am_courses_data)}节）：\n"
        for i, course in enumerate(self.am_courses_data, 1):
            preview_content += f"  第{i}节：{course['start']} - {course['end']}\n"
        preview_content += "\n"

        preview_content += f"下午课程时间（共{len(self.pm_courses_data)}节）：\n"
        for i, course in enumerate(self.pm_courses_data, 1):
            preview_content += f"  第{i}节：{course['start']} - {course['end']}\n"
        preview_content += "\n"

        preview_content += "=" * 50 + "\n"
        preview_content += "单周课程表：\n"
        for week in range(2, 7):
            am_courses = self.temp_schedule[week]["上午"]
            pm_courses = self.temp_schedule[week]["下午"]
            zaodu_course = self.temp_schedule[week].get("早读", "")
            preview_content += f"\n{self.week_names[week]}：\n"
            preview_content += f"  早读：{zaodu_course}\n"
            preview_content += f"  上午：{am_courses}\n"
            preview_content += f"  下午：{pm_courses}\n"

        # 如果录入了双周，也显示双周课表
        if self.has_even_week:
            preview_content += "\n" + "=" * 50 + "\n"
            preview_content += "双周课程表：\n"
            for week in range(2, 7):
                am_courses = self.temp_schedule_even[week]["上午"]
                pm_courses = self.temp_schedule_even[week]["下午"]
                zaodu_course = self.temp_schedule_even[week].get("早读", "")
                preview_content += f"\n{self.week_names[week]}：\n"
                preview_content += f"  早读：{zaodu_course}\n"
                preview_content += f"  上午：{am_courses}\n"
                preview_content += f"  下午：{pm_courses}\n"

        self.preview_text.setText(preview_content)

    def _generate_final_json(self):
        """生成最终的JSON文件，包含早读、上午、下午标记"""
        all_courses = set()
        class_dir = {}

        for week in range(2, 7):
            zaodu_course = self.temp_schedule[week].get("早读", "")
            am_courses = self.temp_schedule[week]["上午"]
            pm_courses = self.temp_schedule[week]["下午"]

            day_schedule = []
            if zaodu_course:
                day_schedule.append(zaodu_course)
            if am_courses:
                day_schedule.append("上午")
                day_schedule.extend(am_courses)
            if pm_courses:
                day_schedule.append("下午")
                day_schedule.extend(pm_courses)

            class_dir[str(week - 1)] = day_schedule

            all_courses.add(zaodu_course)
            all_courses.update(am_courses)
            all_courses.update(pm_courses)

            class_timeTable = {
                "早读": [self.zaodu_start, self.zaodu_end],
                "上午": [course["start"] for course in self.am_courses_data],
                "下午": [course["start"] for course in self.pm_courses_data]
            }

            global_time_config = {
                "hide_minute": self.hide_minute,
                "show_minute": self.show_minute
            }

        def calculate_time(base_time_str, delta_minutes):
            try:
                # 兼容 "HH:MM" 或 "HH:MM:SS" 格式
                if len(base_time_str.split(":")) == 2:
                    base_time_str += ":00"
                base_time = datetime.strptime(base_time_str, "%H:%M:%S")
                new_time = base_time + timedelta(minutes=delta_minutes)
                return new_time.strftime("%H:%M:%S")
            except ValueError:
                QMessageBox.warning(self, "警告", f"时间格式错误：{base_time_str}，将使用原始时间")
                return base_time_str

        course_time_configs = []
        course_time_configs.append({
            "course_name": "早读",
            "button_attr": "button_zaodu",
            "start_time": self.zaodu_start,
            "end_time": self.zaodu_end,
            "hide_time": calculate_time(self.zaodu_start, -self.hide_minute),
            "show_time": calculate_time(self.zaodu_end, self.show_minute)
        })
        for i, course in enumerate(self.am_courses_data, 1):
            course_time_configs.append({
                "course_name": f"第{i}节课",
                "button_attr": f"button_{i}",
                "start_time": course["start"],
                "end_time": course["end"],
                "hide_time": calculate_time(course["start"], -self.hide_minute),
                "show_time": calculate_time(course["end"], self.show_minute)
            })
        for i, course in enumerate(self.pm_courses_data, len(self.am_courses_data) + 1):
            course_time_configs.append({
                "course_name": f"第{i}节课",
                "button_attr": f"button_{i}",
                "start_time": course["start"],
                "end_time": course["end"],
                "hide_time": calculate_time(course["start"], -self.hide_minute),
                "show_time": calculate_time(course["end"], self.show_minute)
            })

        # 生成双周课表（如果用户勾选了）
        class_dir_even = {}
        if self.has_even_week:
            for week in range(2, 7):
                zaodu_course = self.temp_schedule_even[week].get("早读", "")
                am_courses = self.temp_schedule_even[week]["上午"]
                pm_courses = self.temp_schedule_even[week]["下午"]

                day_schedule = []
                if zaodu_course:
                    day_schedule.append(zaodu_course)
                if am_courses:
                    day_schedule.append("上午")
                    day_schedule.extend(am_courses)
                if pm_courses:
                    day_schedule.append("下午")
                    day_schedule.extend(pm_courses)

                class_dir_even[str(week - 1)] = day_schedule

                # 收集双周所有课程名称
                all_courses.add(zaodu_course)
                all_courses.update(am_courses)
                all_courses.update(pm_courses)

        final_data = {
            "class_name": self.dataset_name,
            "semester_start_monday": self.semester_start_monday,
            "all_class_name_list": sorted(list(all_courses)),
            "class_dir": class_dir,
            "class_dir_even": class_dir_even if self.has_even_week else {},
            "class_timeTable": class_timeTable,
            "global_time_config": global_time_config,
            "course_time_configs": course_time_configs,
            "screensaver_config": self.screensaver_config
        }

        # 在引导用户是否使用过程序的判断中只是判断，在这里还要创建数据目录，以及返回的地址
        data_dir_path = self._get_data_path()
        last_schedule_path = os.path.join(data_dir_path, "last_schedule_path.json")  # 修复：路径拼接

        filename = os.path.join(data_dir_path, f"{self.dataset_name}_schedule.json")
        try:
            # 生成最终的JSON文件
            with open(filename, "w", encoding="utf-8") as f:
                json.dump(final_data, f, ensure_ascii=False, indent=4)
            # 记录最新课表路径到 last_schedule_path.json
            with open(last_schedule_path, 'w', encoding='utf-8') as f:
                json.dump({"last_schedule_path": filename}, f, ensure_ascii=False, indent=4)
                print(f"已记录课表路径到：{last_schedule_path}")
            if QMessageBox.information(self, "成功", f"JSON文件已生成并记录：\n{filename}\n手动重启即可：）") == QMessageBox.Ok:
                if self.is_used:
                    QApplication.quit()
                else:
                    check_and_set_startup()
                    QApplication.quit()

        except Exception as e:
            QMessageBox.critical(self, "错误", f"生成JSON失败：\n{str(e)}")

    def _to_time_config_page(self):
        """从欢迎页进入时间配置页"""
        # 拼接年级+班级作为最终班级名称
        self.dataset_name = f"{self.grade_combo.currentText()}{self.class_combo.currentText()}"        # 无需判断空值，因为下拉框默认有选中项
        # 保存学期起始日期
        self.semester_start_monday = self.semester_date_edit.date().toString("yyyy-MM-dd")
        # 保存是否录入双周
        self.has_even_week = self.even_week_checkbox.isChecked()
        # 根据年级推算默认考试日期，写入屏保配置
        grade = self.grade_combo.currentText()
        exam_dates = get_default_exam_dates(grade)
        self.screensaver_config["gaokao_date"] = exam_dates["gaokao_date"]
        self.screensaver_config["zhongkao_date"] = exam_dates["zhongkao_date"]
        self._show_time_config_page()



#########################################################################
#########################################################################
##########                      放学 类
#########################################################################
#########################################################################


class EndClassWin(QWidget, BaseWindow):
    def __init__(self, week, parent=None, class_name='1', screensaver_config=None):
        super().__init__(parent)

        self.week = week
        self.class_name = class_name
        # 记录关闭次数，用于判断是否真的关闭
        self.is_need_closs = 0

        # 屏保配置
        self.screensaver_config = screensaver_config if screensaver_config else dict(DEFAULT_SCREENSAVER_CONFIG)
        self._load_screensaver_settings()

        # 加载自定义倒计时
        self.custom_countdowns = self._load_custom_countdowns()

        self.setWindowTitle("Wwx 自动课表6.0")
        self.setWindowIcon(QIcon(self._get_resource_path(r'icon.ico')))

        # 初始大小：屏幕 1/16
        screen = QApplication.primaryScreen().geometry()
        self.resize(screen.width() // 4, screen.height() // 4)
        x = (screen.width() - screen.width() // 4) // 2
        y = 0
        self.move(x, y)

        # 深色样式基础
        self.setStyleSheet("""
            QWidget {
                background-color: #1E1E2E;
            }
        """)

        # 主布局
        self.main_layout = QVBoxLayout()
        self.main_layout.setContentsMargins(10, 8, 10, 8)
        self.main_layout.setSpacing(6)
        self.setLayout(self.main_layout)

        # 时间 Label（只占一行）
        self.label_time = QLabel()
        self.label_time.setAlignment(Qt.AlignCenter)
        self.main_layout.addWidget(self.label_time)

        # 信息 Label（占剩下所有空间）
        self.label_info = QLabel("天气信息请等待")
        self.label_info.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        self.main_layout.addWidget(self.label_info, stretch=1)

        # 设置按钮（小窗口模式也显示）
        self.settings_btn = QPushButton("⚙ 屏保设置")
        self.settings_btn.setStyleSheet("""
            QPushButton {
                background-color: #3A3A5C;
                color: #aaa;
                border: none;
                border-radius: 5px;
                padding: 4px 10px;
                font-size: 11px;
            }
            QPushButton:hover {
                background-color: #4A4A7C;
                color: #fff;
            }
        """)
        self.settings_btn.clicked.connect(self._show_screensaver_settings)
        self.main_layout.addWidget(self.settings_btn, alignment=Qt.AlignCenter)

        self.update_time()
        # 定时器刷新时间
        self.timer = QTimer()
        self.timer.timeout.connect(self.update_time)
        self.timer.start(1000)
        self.update_time()

        self.weather_timer = QTimer(self)
        self.weather_timer.timeout.connect(self.update_weather)
        self.weather_timer.start(120000)
        self.update_weather()

        # 屏保相关
        self.is_in_screensaver = False
        self.screensaver_widget = None
        self.screensaver_timer = QTimer(self)
        self.screensaver_timer.timeout.connect(self._check_idle)
        self.screensaver_timer.start(1000)
        self.last_mouse_pos = None
        self._setup_screensaver_layout()

        next_course_name = get_current_course(last_schedule_path, self.class_name, self.week)
        wallpaper_filename = f"{next_course_name}.jpg"
        wallpaper_path = self._get_resource_path(os.path.join("课表壁纸2.0", wallpaper_filename))
        set_wallpaper(wallpaper_path)

        # 第一次手动触发样式适配
        self.update_style_by_window_size()

    def _load_screensaver_settings(self):
        """从配置中加载屏保设置"""
        self.screensaver_enabled = self.screensaver_config.get("enabled", True)
        self.idle_timeout = self.screensaver_config.get("idle_timeout_seconds", 300)
        self.display_mode = self.screensaver_config.get("display_mode", "fullscreen")
        self.show_exam = self.screensaver_config.get("show_gaokao_zhongkao", True)
        self.show_custom = self.screensaver_config.get("show_custom_countdowns", True)
        self.gaokao_date = self.screensaver_config.get("gaokao_date", "2028-06-07")
        self.zhongkao_date = self.screensaver_config.get("zhongkao_date", "2028-06-15")

    def _load_custom_countdowns(self):
        """加载自定义倒计时数据"""
        try:
            path = self._get_data_path("countdown_data.json")
            if os.path.exists(path):
                with open(path, 'r', encoding='utf-8') as f:
                    return json.load(f)
        except Exception:
            pass
        return []

    def _setup_screensaver_layout(self):
        """初始化屏保布局（隐藏，进入屏保时显示）"""
        self.screensaver_widget = QWidget()
        self.screensaver_widget.setStyleSheet("background-color: #0D0D1A;")
        self.ss_layout = QVBoxLayout(self.screensaver_widget)
        self.ss_layout.setContentsMargins(40, 40, 40, 40)
        self.ss_layout.setSpacing(20)

        # 大号时间
        self.ss_time_label = QLabel()
        self.ss_time_label.setAlignment(Qt.AlignCenter)
        self.ss_time_label.setStyleSheet("""
            QLabel {
                color: #FFFFFF;
                font-family: "Microsoft YaHei";
                font-size: 72px;
                font-weight: bold;
            }
        """)
        self.ss_layout.addWidget(self.ss_time_label)

        # 倒计时滚动区域
        self.ss_scroll = QScrollArea()
        self.ss_scroll.setWidgetResizable(True)
        self.ss_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.ss_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.ss_scroll.setStyleSheet("background: transparent; border: none;")

        self.ss_scroll_content = QWidget()
        self.ss_countdown_layout = QVBoxLayout(self.ss_scroll_content)
        self.ss_countdown_layout.setContentsMargins(0, 10, 0, 10)
        self.ss_countdown_layout.setSpacing(15)
        self.ss_scroll.setWidget(self.ss_scroll_content)

        self.ss_layout.addWidget(self.ss_scroll, stretch=1)

        # 底部设置按钮（半透明，悬停显示）
        self.ss_bottom_layout = QHBoxLayout()
        self.ss_settings_btn = QPushButton("⚙ 设置")
        self.ss_settings_btn.setStyleSheet("""
            QPushButton {
                background-color: rgba(60, 60, 90, 0.6);
                color: #888;
                border: 1px solid rgba(100, 100, 140, 0.3);
                border-radius: 8px;
                padding: 8px 20px;
                font-size: 14px;
            }
            QPushButton:hover {
                background-color: rgba(80, 80, 120, 0.8);
                color: #fff;
            }
        """)
        self.ss_settings_btn.clicked.connect(self._show_screensaver_settings)
        self.ss_bottom_layout.addStretch()
        self.ss_bottom_layout.addWidget(self.ss_settings_btn)
        self.ss_layout.addLayout(self.ss_bottom_layout)

        self.screensaver_widget.hide()

    def _update_screensaver_content(self):
        """更新屏保中的倒计时卡片"""
        # 清空旧内容
        while self.ss_countdown_layout.count() > 0:
            item = self.ss_countdown_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        today = datetime.now().date()

        # 中高考倒计时卡片
        if self.show_exam:
            # 高考
            try:
                gaokao = datetime.strptime(self.gaokao_date, "%Y-%m-%d").date()
                days = (gaokao - today).days
                card = self._create_countdown_card("📚 高考", self.gaokao_date, days, "#E74C3C")
                self.ss_countdown_layout.addWidget(card)
            except ValueError:
                pass

            # 中考
            try:
                zhongkao = datetime.strptime(self.zhongkao_date, "%Y-%m-%d").date()
                days = (zhongkao - today).days
                card = self._create_countdown_card("📝 中考", self.zhongkao_date, days, "#3498DB")
                self.ss_countdown_layout.addWidget(card)
            except ValueError:
                pass

        # 自定义倒计时
        if self.show_custom and self.custom_countdowns:
            for item in self.custom_countdowns:
                try:
                    target = datetime.strptime(item["date"], "%Y-%m-%d").date()
                    days = (target - today).days
                    card = self._create_countdown_card(item.get("name", "未命名"), item["date"], days, "#9B59B6")
                    self.ss_countdown_layout.addWidget(card)
                except (ValueError, KeyError):
                    pass

        # 天气信息
        weather_text = self.label_info.text()
        if weather_text and "请等待" not in weather_text:
            weather_label = QLabel(f"🌤 {weather_text}")
            weather_label.setAlignment(Qt.AlignCenter)
            weather_label.setStyleSheet("""
                QLabel {
                    color: #888;
                    font-size: 16px;
                    font-family: "Microsoft YaHei";
                    padding: 10px;
                    background-color: rgba(40, 40, 60, 0.5);
                    border-radius: 10px;
                }
            """)
            self.ss_countdown_layout.addWidget(weather_label)

        self.ss_countdown_layout.addStretch()

    def _create_countdown_card(self, name, date_str, days, color):
        """创建一个倒计时卡片"""
        card = QWidget()
        card.setStyleSheet(f"""
            QWidget {{
                background-color: rgba(50, 50, 80, 0.8);
                border-radius: 15px;
                border-left: 5px solid {color};
            }}
        """)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(20, 15, 20, 15)

        name_label = QLabel(name)
        name_label.setStyleSheet(f"color: {color}; font-size: 20px; font-weight: bold; font-family: 'Microsoft YaHei';")
        layout.addWidget(name_label)

        if days < 0:
            days_text = f"已过 {-days} 天"
        elif days == 0:
            days_text = "就是今天！🎉"
        elif days == 1:
            days_text = "还剩 1 天"
        else:
            days_text = f"还剩 {days} 天"

        days_label = QLabel(days_text)
        days_label.setStyleSheet("color: #FFFFFF; font-size: 48px; font-weight: bold; font-family: 'Microsoft YaHei';")
        layout.addWidget(days_label)

        date_label = QLabel(f"目标日期：{date_str}")
        date_label.setStyleSheet("color: #666; font-size: 14px; font-family: 'Microsoft YaHei';")
        layout.addWidget(date_label)

        return card

    def _check_idle(self):
        """检查用户是否闲置，触发屏保"""
        if not self.screensaver_enabled:
            return
        if self.is_in_screensaver:
            return
        idle = get_idle_seconds()
        if idle >= self.idle_timeout:
            self._enter_screensaver()

    def _enter_screensaver(self):
        """进入屏保模式"""
        self.is_in_screensaver = True
        self._update_screensaver_content()

        if self.display_mode == "fullscreen":
            # 完全全屏：覆盖任务栏
            self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
            self.showFullScreen()
        else:
            # 窗口最大化
            self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Dialog)
            self.showMaximized()

        self.screensaver_widget.show()
        self.main_layout.addWidget(self.screensaver_widget, stretch=1)
        self.screensaver_widget.raise_()

    def _exit_screensaver(self):
        """退出屏保模式"""
        if not self.is_in_screensaver:
            return
        self.is_in_screensaver = False

        # 隐藏屏保
        if self.screensaver_widget:
            self.screensaver_widget.hide()
            self.main_layout.removeWidget(self.screensaver_widget)

        # 恢复窗口
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Dialog)
        self.showNormal()
        self.update_style_by_window_size()

    def mouseMoveEvent(self, event):
        if self.is_in_screensaver:
            self._exit_screensaver()
        super().mouseMoveEvent(event)

    def mousePressEvent(self, event):
        if self.is_in_screensaver:
            self._exit_screensaver()
        super().mousePressEvent(event)

    def keyPressEvent(self, event):
        if self.is_in_screensaver:
            self._exit_screensaver()
        super().keyPressEvent(event)

    def update_time(self):
        now = QDateTime.currentDateTime()
        exam_text = self._calculate_time_to_gaokao()
        self.label_time.setText(f'{now.toString("yyyy-MM-dd HH:mm:ss")} | {exam_text}')

        # 屏保模式下更新时间
        if self.is_in_screensaver and hasattr(self, 'ss_time_label'):
            self.ss_time_label.setText(now.toString("HH:mm:ss"))

    def _calculate_time_to_gaokao(self):
        today = datetime.now().date()
        try:
            gaokao = datetime.strptime(self.gaokao_date, "%Y-%m-%d").date()
            days = (gaokao - today).days
            return f"距高考：{days}天"
        except (ValueError, TypeError):
            return "距高考：未设置"

    def update_weather(self):
        """更新天气信息"""
        text, is_get_data = self.get_weather_data()
        if is_get_data:
            self.label_info.setText(text)
            self.weather_timer.stop()

    def get_weather_data(self):
        """获取天气数据"""
        weather, is_get_data = self.get_weather()
        if is_get_data:
            if weather:
                text = (
                    f"今天：{weather['今天']['天气情况']} \n {weather['今天']['最低温']}~{weather['今天']['最高温']}\n"
                    f"明天：{weather['明天']['天气情况']} \n {weather['明天']['最低温']}~{weather['明天']['最高温']}"
                )
            else:
                text = "天气获取失败，120秒后重试"
        else:
            text = "天气获取失败，120秒后重试"
        return text, is_get_data

    def update_style_by_window_size(self):
        w = self.width()
        scale = w / 250.0
        margin = int(10 * scale)
        spacing = int(6 * scale)
        self.main_layout.setContentsMargins(margin, margin//2, margin, margin)
        self.main_layout.setSpacing(spacing)
        time_height = int(24 * scale)
        time_fontsize = int(14 * scale)
        self.label_time.setFixedHeight(time_height)
        self.label_time.setStyleSheet(f"""
            QLabel {{
                color: #ffffff;
                font-size: {time_fontsize}px;
                font-family: "Microsoft YaHei";
            }}
        """)
        info_fontsize = int(13 * scale)
        self.label_info.setStyleSheet(f"""
            QLabel {{
                color: #d0d0d0;
                font-size: {info_fontsize}px;
                font-family: "Microsoft YaHei";
            }}
        """)

    def resizeEvent(self, event):
        self.update_style_by_window_size()
        super().resizeEvent(event)

    def closeEvent(self, event):
        event.ignore()
        self.is_need_closs += 1
        if self.is_need_closs >= 2:
            self.deleteLater()
        else:
            self.showMinimized()

    def _show_screensaver_settings(self):
        """打开屏保设置窗口"""
        dialog = EndClassScreensaverSettings(self, self.screensaver_config)
        if dialog.exec_() == QDialog.Accepted:
            # 更新配置
            self.screensaver_config = dialog.get_config()
            self._load_screensaver_settings()
            # 保存回 JSON
            self._save_screensaver_config()
            # 重新加载自定义倒计时
            self.custom_countdowns = self._load_custom_countdowns()

    def _save_screensaver_config(self):
        """保存屏保配置到 schedule JSON"""
        try:
            data_dir_path = self._get_data_path()
            last_schedule_config = os.path.join(data_dir_path, "last_schedule_path.json")
            if not os.path.exists(last_schedule_config):
                return

            with open(last_schedule_config, 'r', encoding='utf-8') as f:
                config_data = json.load(f)

            schedule_path = config_data.get("last_schedule_path")
            if not schedule_path or not os.path.exists(schedule_path):
                return

            with open(schedule_path, 'r', encoding='utf-8') as f:
                data = json.load(f)

            data["screensaver_config"] = self.screensaver_config

            with open(schedule_path, 'w', encoding='utf-8') as f:
                json.dump(data, f, ensure_ascii=False, indent=4)

            print(f"屏保配置已保存: {schedule_path}")
        except Exception as e:
            print(f"保存屏保配置失败: {e}")




#########################################################################
#########################################################################
##########                      闲杂的全局函数
#########################################################################
#########################################################################



def get_idle_seconds():
    """获取用户闲置秒数（基于 Windows LastInputInfo API）"""
    class LASTINPUTINFO(ctypes.Structure):
        _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_ulong)]
    info = LASTINPUTINFO()
    info.cbSize = ctypes.sizeof(info)
    ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info))
    millis = ctypes.windll.kernel32.GetTickCount() - info.dwTime
    return millis / 1000.0


def get_default_exam_dates(grade_name):
    """
    根据年级字符串（如"高一"、"初二"）推算默认的高考/中考日期。
    返回 {"gaokao_date": "YYYY-MM-DD", "zhongkao_date": "YYYY-MM-DD"}
    """
    now = datetime.now()
    # 中考日期默认6月15日，高考默认6月7日
    def _make_june7(year):
        return f"{year}-06-07"
    def _make_june15(year):
        return f"{year}-06-15"

    # 如果今年6月7日已过，高考日期推到明年
    gaokao_this_year = datetime(now.year, 6, 7).date()
    zhongkao_this_year = datetime(now.year, 6, 15).date()

    gaokao_default = gaokao_this_year if now.date() < gaokao_this_year else datetime(now.year + 1, 6, 7).date()
    zhongkao_default = zhongkao_this_year if now.date() < zhongkao_this_year else datetime(now.year + 1, 6, 15).date()

    if "初一" in grade_name:
        zhongkao_default = datetime(now.year + 3, 6, 15).date()
    elif "初二" in grade_name:
        zhongkao_default = datetime(now.year + 2, 6, 15).date()
    elif "初三" in grade_name:
        zhongkao_default = zhongkao_this_year if now.date() < zhongkao_this_year else datetime(now.year + 1, 6, 15).date()
    elif "高一" in grade_name:
        gaokao_default = datetime(now.year + 3, 6, 7).date()
    elif "高二" in grade_name:
        gaokao_default = datetime(now.year + 2, 6, 7).date()
    elif "高三" in grade_name:
        gaokao_default = gaokao_this_year if now.date() < gaokao_this_year else datetime(now.year + 1, 6, 7).date()

    return {
        "gaokao_date": gaokao_default.strftime("%Y-%m-%d"),
        "zhongkao_date": zhongkao_default.strftime("%Y-%m-%d")
    }


DEFAULT_SCREENSAVER_CONFIG = {
    "enabled": True,
    "idle_timeout_seconds": 300,
    "display_mode": "fullscreen",
    "show_gaokao_zhongkao": True,
    "show_custom_countdowns": True,
    "zhongkao_date": "2028-06-15",
    "gaokao_date": "2028-06-07"
}


def set_wallpaper(image_path, style="fill"):
    """调用Windows API设置壁纸"""
    # 确保图片路径存在
    if not os.path.exists(image_path):
        print(f"警告：图片文件不存在 -> {image_path}")
        return
    # 壁纸显示方式对应注册表值
    style_map = {
        "fill": 10,
        "fit": 6,
        "stretch": 2,
        "tile": 0,
        "center": 0
    }

    # 1. 修改注册表设置壁纸样式
    key = winreg.OpenKey(
        winreg.HKEY_CURRENT_USER,
        r"Control Panel\Desktop",
        0, winreg.KEY_SET_VALUE
    )
    winreg.SetValueEx(key, "WallpaperStyle", 0, winreg.REG_SZ, str(style_map[style]))
    winreg.SetValueEx(key, "TileWallpaper", 0, winreg.REG_SZ, "0")
    winreg.CloseKey(key)
    # Windows API设置壁纸（SPI_SETDESKWALLPAPER=20，SPIF_UPDATEINIFILE=1）
    ctypes.windll.user32.SystemParametersInfoW(20, 0, image_path, 3)
    # print(f"壁纸已切换为：{os.path.basename(image_path)}")



def check_and_set_startup():
    # 注册表自启项路径
    key_path = r"Software\Microsoft\Windows\CurrentVersion\Run"
    # 自启项名称
    app_name = "课表6.0"
    # 获取当前运行的Python解释器/打包后的exe路径
    exe_path = os.path.abspath(sys.executable)

    # 初始化key变量，避免finally中关闭时变量未定义
    key = None
    try:
        # 打开注册表项（读写权限）
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_READ | winreg.KEY_WRITE)
        # 尝试读取现有键值
        existing_path, _ = winreg.QueryValueEx(key, app_name)

        if existing_path == exe_path:
            print("已配置开机自启，无需操作")
        else:
            # 路径不一致则更新
            winreg.SetValueEx(key, app_name, 0, winreg.REG_SZ, exe_path)
            print("开机自启路径更新成功")
    except FileNotFoundError:
        # 键值不存在则创建
        winreg.SetValueEx(key, app_name, 0, winreg.REG_SZ, exe_path)
        print("首次配置开机自启成功")
    except PermissionError:
        print("错误：权限不足，无法修改注册表（建议以管理员身份运行）")
    except Exception as e:
        print(f"操作失败: {e}")
    finally:
        # 确保注册表键被关闭，避免资源泄漏
        if key is not None:
            try:
                winreg.CloseKey(key)
            except Exception as e:
                print(f"关闭注册表键失败: {e}")



def get_current_course(path_config_file, class_name, week):
    """
    最终版：优先判定放学时段，解决12:26返回下午第一节课的问题
    """
    # ========== 第一步：读取路径配置文件 ==========
    try:
        with open(path_config_file, 'r', encoding='utf-8') as f:
            path_data = json.load(f)
    except FileNotFoundError:
        return "路径配置文件不存在"
    except json.JSONDecodeError:
        return "路径配置文件JSON格式错误"

    # 提取并处理真正的课表文件路径
    real_schedule_path = path_data.get("last_schedule_path", "").replace("/", "\\")
    if not real_schedule_path or not os.path.exists(real_schedule_path):
        return f"课表文件不存在：{real_schedule_path}"

    # ========== 第二步：读取课表文件 ==========
    schedule_data = None
    encodings = ['utf-8', 'gbk', 'utf-8-sig']
    for encoding in encodings:
        try:
            with open(real_schedule_path, 'r', encoding=encoding) as f:
                schedule_data = json.load(f)
            break
        except:
            continue
    if schedule_data is None:
        return "课表文件编码/语法错误"

    # 校验核心键
    if "course_time_configs" not in schedule_data or "class_dir" not in schedule_data:
        return "课表文件缺少核心配置"

    # ========== 第三步：基础时间处理（优先级最高的放学判定） ==========
    now = datetime.now()
    current_hhmm = now.hour * 100 + now.minute
    current_weekday = week  # 周一=1，周五=5

    # 1. 非上课日 → 直接放学
    # if current_weekday not in [1,2,3,4,5]:
    #     return class_name

    # 2. 午休时段（12:25-14:00）→ 直接放学（核心修复：优先判定）
    if 1230 < current_hhmm < 1400:
        return class_name

    # 3. 所有课程结束后（16:35之后）→ 直接放学
    last_course_end = 1635  # 第8节课结束时间（固定值，避免解析错误）
    if current_hhmm > last_course_end:
        return class_name

    # ========== 第四步：解析课程时间 ==========
    course_times = []
    for item in schedule_data["course_time_configs"]:
        try:
            start_hh, start_mm = map(int, item["start_time"].split(":")[:2])
            end_hh, end_mm = map(int, item["end_time"].split(":")[:2])
            course_times.append({
                "start": start_hh * 100 + start_mm,
                "end": end_hh * 100 + end_mm,
                "idx": len(course_times)
            })
        except:
            continue
    if not course_times:
        return "课表时间配置错误"

    # ========== 第五步：读取当天课程表（单双周适配） ==========
    # 从JSON中读取学期起始日期，计算当前单双周
    semester_start = schedule_data.get("semester_start_monday", None)
    is_even = False
    if semester_start:
        try:
            start = datetime.strptime(semester_start, "%Y-%m-%d").date()
            today = datetime.now().date()
            if today >= start:
                semester_week = ((today - start).days // 7) + 1
                is_even = (semester_week % 2 == 0)
        except (ValueError, TypeError):
            pass

    # 选择对应的课表
    class_dir_key = "class_dir_even" if is_even else "class_dir"
    class_dir_data = schedule_data.get(class_dir_key, schedule_data.get("class_dir", {}))
    today_class_list = class_dir_data.get(str(current_weekday), [])
    # 回退：双周无数据时用单周
    if not today_class_list and is_even:
        today_class_list = schedule_data["class_dir"].get(str(current_weekday), [])
    if len(today_class_list) < 11:
        print(f"当前星期：{current_weekday}")
        print("当天课程表不完整，today_class_list长度：",len(today_class_list))
        print("当天课程表不完整，today_class_list：",today_class_list)
        return "当天课程表不完整"

    # 课程索引→课程表位置映射
    idx_to_class_pos = {0:0,1:2,2:3,3:4,4:5,5:6,6:8,7:9,8:10}

    # ========== 第六步：上课/课间判断（仅非放学时段执行） ==========
    current_course = None
    next_course = None

    # 判断是否正在上课
    for ct in course_times:
        if ct["start"] <= current_hhmm <= ct["end"]:
            class_pos = idx_to_class_pos.get(ct["idx"], -1)
            if 0 <= class_pos < len(today_class_list):
                current_course = today_class_list[class_pos]
            break

    # 未上课则找下一节课（仅非放学时段）
    if not current_course:
        for ct in course_times:
            if ct["start"] > current_hhmm:
                class_pos = idx_to_class_pos.get(ct["idx"], -1)
                if 0 <= class_pos < len(today_class_list):
                    next_course = today_class_list[class_pos]
                break

    # 最终结果
    print("当前课程：",current_course, "下一节课：",next_course)
    return current_course if current_course else (next_course if next_course else class_name)



if __name__ == "__main__":
    print("开始运行课表6.0")

    base_window = BaseWindow()
    # # 仅仅检查 c 盘文件夹是否存在,不创建
    data_dir_path = base_window._get_data_path(see_and_create=False)
    # 引导类也要用到它
    colour_style_random()



    # 壁纸
    wallpaper_path_base = base_window._get_resource_path(r"课表壁纸2.0")

    if HaveUserUse == False:
        print("未使用过程序")

        # 适配高分屏 DPI
        QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
        QApplication.setAttribute(Qt.AA_EnableHighDpiScaling)
        QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps)
        app = QApplication(sys.argv)
        # 显示课表编辑窗口
        win = ScheduleEditWindow(is_used=False)
        win.exec_()
        sys.exit(app.exec_())



    else:
        # 设置启动项
        check_and_set_startup()
        # 适配高分屏 DPI
        QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
        QApplication.setAttribute(Qt.AA_EnableHighDpiScaling)
        QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps)
        app = QApplication(sys.argv)

        data_dir_path = base_window._get_data_path()
        last_schedule_path = os.path.join(data_dir_path, "last_schedule_path.json")  # 修复：路径拼接

        if not os.path.exists(last_schedule_path):
            with open(last_schedule_path, mode="w", encoding="utf-8") as f:
                f.write('{}')
        # 下载课表数据（接收 7 个返回值）
        schedule_data = base_window.load_schedule_from_json()
        if schedule_data:
            all_class_name_list, class_dir, class_timeTable, course_time_configs, class_name, semester_start, class_dir_even, screensaver_config = schedule_data
            win = TKRun(
                all_class_name_list=all_class_name_list,
                class_dir=class_dir,
                class_timeTable=class_timeTable,
                course_time_configs=course_time_configs,  # 传给 TKRun 类
                class_name=class_name,  # 传给 TKRun 类
                semester_start_monday=semester_start,  # 单双周支持
                class_dir_even=class_dir_even,  # 单双周支持
                screensaver_config=screensaver_config  # 屏保配置
            )
        else:
            win = TKRun()
        win.show()
        sys.exit(app.exec_())




