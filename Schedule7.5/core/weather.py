"""
核心业务层：天气数据服务
绝对禁止导入 PyQt5 等 UI 框架
"""
import requests
import random
import time
from typing import Dict, Any, Tuple

class WeatherService:
    # WMO 天气代码映射表
    WEATHER_CODE_MAP = {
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

    @staticmethod
    def _generate_random_ua() -> str:
        """生成随机的 Chrome User-Agent 以绕过基础反爬"""
        chrome_main_ver = random.randint(100, 125)
        ver1 = random.randint(0, 999)
        ver2 = random.randint(0, 999)
        ver3 = random.randint(0, 999)
        return f"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/{chrome_main_ver}.{ver1}.{ver2}.{ver3} Safari/537.36"

    @classmethod
    def _get_default_weather(cls, error_msg: str) -> Dict[str, Any]:
        """生成兜底的默认天气数据，防止 UI 层因 None 值崩溃"""
        return {
            "今天": {"日期": "", "最高温": "", "最低温": "", "天气情况": error_msg},
            "明天": {"日期": "", "最高温": "", "最低温": "", "天气情况": error_msg}
        }

    @classmethod
    def fetch_weather(cls, city: str = "深圳", retries: int = 2) -> Tuple[Dict[str, Any], bool]:
        """
        获取天气信息 (基于 Open-Meteo API)
        :param city: 城市名称
        :param retries: 失败后的重试次数
        :return: (天气数据字典, 是否成功获取)
        """
        headers = {
            "User-Agent": cls._generate_random_ua(),
            "Accept": "application/json, text/plain, */*",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
            "Cache-Control": "no-cache",
        }

        for attempt in range(retries + 1):
            try:
                # 1. 获取城市地理坐标
                geo_url = f"https://geocoding-api.open-meteo.com/v1/search?name={requests.utils.quote(city)}&count=1&language=zh&format=json"
                geo_resp = requests.get(geo_url, headers=headers, timeout=5)
                geo_resp.raise_for_status()
                geo = geo_resp.json()

                if not geo.get("results"):
                    return cls._get_default_weather("未获取到城市信息"), False

                lat = geo["results"][0]["latitude"]
                lon = geo["results"][0]["longitude"]

                # 短暂延迟，避免连续请求触发 API 限流
                time.sleep(0.2)

                # 2. 获取天气预报数据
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
                    today_code = daily.get("weathercode", [0])[0]
                    tomorrow_code = daily.get("weathercode", [0])[1]

                    result = {
                        "今天": {
                            "日期": daily_time[0],
                            "最高温": f"{daily.get('temperature_2m_max', [0])[0]}℃",
                            "最低温": f"{daily.get('temperature_2m_min', [0])[0]}℃",
                            "天气情况": cls.WEATHER_CODE_MAP.get(today_code, "未知")
                        },
                        "明天": {
                            "日期": daily_time[1],
                            "最高温": f"{daily.get('temperature_2m_max', [0])[1]}℃",
                            "最低温": f"{daily.get('temperature_2m_min', [0])[1]}℃",
                            "天气情况": cls.WEATHER_CODE_MAP.get(tomorrow_code, "未知")
                        }
                    }
                    return result, True
                else:
                    return cls._get_default_weather("数据不完整"), False

            except requests.exceptions.RequestException:
                if attempt < retries:
                    time.sleep(1)  # 网络异常重试前等待 1 秒
                    continue
                return cls._get_default_weather("网络异常"), False
            except (KeyError, IndexError, TypeError, ValueError):
                return cls._get_default_weather("解析异常"), False
            except Exception:
                return cls._get_default_weather("未知错误"), False

        return cls._get_default_weather("获取失败"), False