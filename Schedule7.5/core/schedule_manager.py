"""
核心业务层：课表数据管理与时间状态调度
绝对禁止导入 PyQt5 等 UI 框架
增加日志记录
"""
import json
import os
from datetime import datetime, date
from typing import Dict, Any, Optional

from config import DEFAULT_LUNCH_START, DEFAULT_LUNCH_END, DEFAULT_SCHOOL_OVER
from utils.logger import get_logger

logger = get_logger(__name__)


class ScheduleManager:

    @staticmethod
    def load_schedule(file_path: str) -> Dict[str, Any]:
        """
        读取并校验 JSON 课表文件
        :param file_path: 课表 JSON 文件路径
        :return: 解析后的字典数据
        :raises FileNotFoundError: 文件不存在
        :raises ValueError: 文件格式错误或数据无效
        """
        if not os.path.exists(file_path):
            logger.error(f"课表文件不存在: {file_path}")
            raise FileNotFoundError(f"课表文件不存在: {file_path}")

        encodings = ['utf-8', 'gbk', 'utf-8-sig']
        schedule_data = None
        for encoding in encodings:
            try:
                with open(file_path, 'r', encoding=encoding) as f:
                    schedule_data = json.load(f)
                logger.info(f"课表加载成功：{file_path} (编码 {encoding})")
                break
            except UnicodeDecodeError:
                continue
            except json.JSONDecodeError as e:
                logger.error(f"JSON解析失败: {e}", exc_info=True)
                raise ValueError(f"课表文件 JSON 格式错误: {e}")

        if schedule_data is None:
            logger.error("课表文件编码无法识别或内容为空")
            raise ValueError("课表文件编码无法识别或内容为空")

        if not isinstance(schedule_data, dict):
            raise ValueError(
                f"课表文件格式错误：根节点必须是对象（dict），但当前类型为 {type(schedule_data).__name__}。\n"
                "请检查 JSON 文件是否被误编辑（例如直接写成了字符串）。"
            )

        required_keys = ["course_time_configs", "class_dir", "class_timeTable", "all_class_name_list"]
        for key in required_keys:
            if key not in schedule_data:
                raise ValueError(f"课表文件缺少必要字段: {key}")

        if "week_mode" not in schedule_data:
            schedule_data["week_mode"] = "start_date"
            if "semester_start_monday" not in schedule_data:
                schedule_data["semester_start_monday"] = ""

        if "lunch_break_start" not in schedule_data:
            schedule_data["lunch_break_start"] = DEFAULT_LUNCH_START
        if "lunch_break_end" not in schedule_data:
            schedule_data["lunch_break_end"] = DEFAULT_LUNCH_END
        if "school_over_time" not in schedule_data:
            schedule_data["school_over_time"] = DEFAULT_SCHOOL_OVER

        return schedule_data

    @staticmethod
    def save_schedule(file_path: str, data: Dict[str, Any]) -> None:
        """
        安全保存课表 JSON
        :raises IOError: 保存失败时抛出异常
        """
        try:
            dir_name = os.path.dirname(file_path)
            if dir_name:
                os.makedirs(dir_name, exist_ok=True)

            with open(file_path, 'w', encoding='utf-8') as f:
                json.dump(data, f, ensure_ascii=False, indent=4)
            logger.info(f"课表保存成功：{file_path}")
        except Exception as e:
            logger.error(f"保存课表文件失败: {e}", exc_info=True)
            raise IOError(f"保存课表文件失败: {e}")

    @staticmethod
    def calc_is_even_week(schedule_data: Dict[str, Any], for_date: Optional[date] = None) -> bool:
        """
        根据课表数据判断指定日期是单周还是双周。
        支持三种录入方式：
        1. start_date: 根据学期起始周一日期自动计算
        2. current_week: 根据用户输入的当前周数判断
        3. direct: 用户直接指定单周/双周

        :param schedule_data: 完整的课表数据字典
        :param for_date: 要判断的日期，默认今天。定时校准日期时传入新日期即可。
        :return: True 表示双周，False 表示单周
        """
        if not isinstance(schedule_data, dict):
            logger.error(f"calc_is_even_week 期望传入 dict，但收到了 {type(schedule_data).__name__}")
            raise TypeError(f"calc_is_even_week 期望传入 dict，但收到了 {type(schedule_data).__name__}")

        week_mode = schedule_data.get("week_mode", "start_date")

        if week_mode == "current_week":
            week_num = schedule_data.get("current_week_number", 1)
            return week_num % 2 == 0

        if week_mode == "direct":
            return schedule_data.get("is_even_week", False)

        semester_start = schedule_data.get("semester_start_monday")
        if not semester_start:
            logger.warning("未设置学期起始日期，默认单周")
            return False

        try:
            start = datetime.strptime(semester_start, "%Y-%m-%d").date()
            today = for_date or date.today()
            if today < start:
                return False
            days_diff = (today - start).days
            semester_week = (days_diff // 7) + 1
            return semester_week % 2 == 0
        except (ValueError, TypeError) as e:
            logger.error(f"计算单双周失败: {e}", exc_info=True)
            return False

    @staticmethod
    def _parse_evening_times(schedule_data: Dict[str, Any]) -> list:
        """把 evening_study_configs 解析成分钟数列表，向后兼容旧课表（没有该字段）。"""
        result = []
        for idx, item in enumerate(schedule_data.get("evening_study_configs") or []):
            try:
                start_hh, start_mm = map(int, item["start_time"].split(":")[:2])
                end_hh, end_mm = map(int, item["end_time"].split(":")[:2])
                result.append({
                    "start": start_hh * 60 + start_mm,
                    "end": end_hh * 60 + end_mm,
                    "idx": idx,
                    "course_name": item.get("course_name") or f"晚自习{idx + 1}",
                })
            except Exception as e:
                logger.warning(f"解析晚自习时间出错: {item}, 错误: {e}")
        return result

    @staticmethod
    def get_evening_periods(schedule_data: Dict[str, Any]) -> list:
        """公开入口：晚自习各节的时间（分钟数），供 UI 与自动切换逻辑复用。"""
        return ScheduleManager._parse_evening_times(schedule_data)

    @staticmethod
    def get_evening_span(schedule_data: Dict[str, Any]):
        """
        晚自习整体跨度：第一节课开始 → 最后一节结束（分钟数）。
        中间的小课间也算在晚自习里，避免 19:50-20:00 这种 10 分钟空档来回切窗口。
        没有配置晚自习时返回 None。
        """
        periods = ScheduleManager._parse_evening_times(schedule_data)
        if not periods:
            return None
        return min(p["start"] for p in periods), max(p["end"] for p in periods)

    @staticmethod
    def is_in_evening_study(schedule_data: Dict[str, Any],
                            now: Optional[datetime] = None) -> bool:
        """当前是否处于晚自习时段（8.0：主窗口自动切横版用）。"""
        span = ScheduleManager.get_evening_span(schedule_data)
        if not span:
            return False
        now = now or datetime.now()
        current_minutes = now.hour * 60 + now.minute
        return span[0] <= current_minutes < span[1]

    @staticmethod
    def get_day_courses(schedule_data: Dict[str, Any], target_date: date = None) -> list:
        """某一天要上的课程（按课表顺序，去掉"上午/下午"与空位）。"""
        target = target_date or date.today()
        weekday = target.isocalendar()[2]
        is_even = ScheduleManager.calc_is_even_week(schedule_data, target)
        key = "class_dir_even" if is_even else "class_dir"
        day_list = (schedule_data.get(key) or {}).get(str(weekday)) or []
        if not day_list and is_even:
            day_list = (schedule_data.get("class_dir") or {}).get(str(weekday)) or []
        return [c for c in day_list if c and c not in ("上午", "下午")]

    @staticmethod
    def _clock_to_seconds(text) -> Optional[int]:
        """'08:45:00' / '08:45' → 当天秒数；解析失败返回 None。"""
        try:
            parts = [int(x) for x in str(text).split(":")]
            while len(parts) < 3:
                parts.append(0)
            if len(parts) > 3:
                return None
            return parts[0] * 3600 + parts[1] * 60 + parts[2]
        except (TypeError, ValueError):
            return None

    @staticmethod
    def get_period_countdown(schedule_data: Dict[str, Any],
                             now: Optional[datetime] = None) -> Optional[Dict[str, Any]]:
        """
        8.0：横条上的"距下课 / 距上课"倒计时与进度。

        返回 None 表示不显示（没课、放学后、或者离下一节超过 1 小时）。
        否则返回：
            phase    : "class"（上课中）/ "break"（课间）
            label    : "距下课" / "距上课"
            seconds  : 剩余秒数
            progress : 0~1，当前节/当前课间的进度
            course   : 当前或下一节的名字
        """
        now = now or datetime.now()
        now_sec = now.hour * 3600 + now.minute * 60 + now.second

        periods = []
        for item in schedule_data.get("course_time_configs") or []:
            start = ScheduleManager._clock_to_seconds(item.get("start_time"))
            end = ScheduleManager._clock_to_seconds(item.get("end_time"))
            if start is None or end is None or end <= start:
                continue
            periods.append({"start": start, "end": end,
                            "name": item.get("course_name") or "课程"})
        for item in schedule_data.get("evening_study_configs") or []:
            start = ScheduleManager._clock_to_seconds(item.get("start_time"))
            end = ScheduleManager._clock_to_seconds(item.get("end_time"))
            if start is None or end is None or end <= start:
                continue
            periods.append({"start": start, "end": end,
                            "name": item.get("course_name") or "晚自习"})

        if not periods:
            return None

        for period in periods:
            if period["start"] <= now_sec <= period["end"]:
                duration = max(1, period["end"] - period["start"])
                return {
                    "phase": "class",
                    "label": "距下课",
                    "seconds": max(0, period["end"] - now_sec),
                    "progress": min(1.0, max(0.0, (now_sec - period["start"]) / duration)),
                    "course": period["name"],
                }

        upcoming = [p for p in periods if p["start"] > now_sec]
        if not upcoming:
            return None
        nxt = min(upcoming, key=lambda p: p["start"])
        remaining = nxt["start"] - now_sec
        if remaining > 3600:
            # 放学后到晚自习、长假这种，一小时以上不显示，避免"80:00"这种奇怪数字
            return None
        prev_ends = [p["end"] for p in periods if p["end"] <= now_sec]
        if prev_ends:
            break_start = max(prev_ends)
            span = max(1, nxt["start"] - break_start)
            progress = min(1.0, max(0.0, (now_sec - break_start) / span))
        else:
            progress = 0.0
        return {
            "phase": "break",
            "label": "距上课",
            "seconds": remaining,
            "progress": progress,
            "course": nxt["name"],
        }

    @staticmethod
    def get_current_course_status(schedule_data: Dict[str, Any],
                                  current_weekday: int,
                                  now: Optional[datetime] = None) -> Dict[str, Any]:
        """
        核心算法：根据当前时间和课表数据，判定当前/下一节课或放学状态。

        7.8 起返回值额外包含：
            current_period_idx / next_period_idx：course_time_configs 的下标
            period_type：day / evening / None
            current_evening_idx / next_evening_idx：晚自习下标
        这样界面不再靠"课程名相等"猜是哪一节，避免同名课程改错。
        """
        if not isinstance(schedule_data, dict):
            logger.error(f"期望 dict，收到 {type(schedule_data).__name__}")
            raise TypeError(f"期望 dict，收到 {type(schedule_data).__name__}")

        class_name = schedule_data.get('class_name', '未知班级')
        result = {
            "status": "school_over",
            "current_course": None,
            "next_course": None,
            "class_name": class_name,
            "current_period_idx": None,
            "next_period_idx": None,
            "period_type": None,
            "current_evening_idx": None,
            "next_evening_idx": None,
        }

        now = now or datetime.now()
        current_minutes = now.hour * 60 + now.minute

        course_times = []
        for idx, item in enumerate(schedule_data.get("course_time_configs", [])):
            try:
                start_hh, start_mm = map(int, item["start_time"].split(":")[:2])
                end_hh, end_mm = map(int, item["end_time"].split(":")[:2])
                course_times.append({
                    "start": start_hh * 60 + start_mm,
                    "end": end_hh * 60 + end_mm,
                    "idx": idx
                })
            except Exception as e:
                logger.warning(f"解析课程时间配置出错: {item}, 错误: {e}")

        if not course_times:
            return ScheduleManager._fill_evening_status(
                result, schedule_data, current_minutes
            )

        lunch_start = schedule_data.get("lunch_break_start", 750)
        lunch_end = schedule_data.get("lunch_break_end", 820)
        school_over = schedule_data.get("school_over_time", 1110)

        # 午休：保持原有行为，视为放学状态（不显示下一节）
        if lunch_start <= current_minutes < lunch_end:
            return result

        # 放学后：如果有晚自习，晚自习优先；否则才是真的放学
        if current_minutes >= school_over:
            return ScheduleManager._fill_evening_status(
                result, schedule_data, current_minutes
            )

        is_even = ScheduleManager.calc_is_even_week(schedule_data, now.date())
        class_dir_key = "class_dir_even" if is_even else "class_dir"
        class_dir_data = schedule_data.get(class_dir_key, schedule_data.get("class_dir", {}))

        today_class_list = class_dir_data.get(str(current_weekday), class_dir_data.get(current_weekday, []))

        if not today_class_list and is_even:
            today_class_list = schedule_data.get("class_dir", {}).get(str(current_weekday), [])

        if not today_class_list:
            result["status"] = "school_over"
            return result

        try:
            am_pos = today_class_list.index("上午")
        except ValueError:
            am_pos = 1
        try:
            pm_pos = today_class_list.index("下午")
        except ValueError:
            pm_pos = len(today_class_list)

        am_count = pm_pos - am_pos - 1
        pm_count = len(today_class_list) - pm_pos - 1

        idx_to_class_pos = {}
        idx_to_class_pos[0] = 0
        for i in range(1, am_count + 1):
            idx_to_class_pos[i] = am_pos + i
        for i in range(am_count + 1, am_count + pm_count + 1):
            idx_to_class_pos[i] = pm_pos + (i - am_count)

        def course_at(ct):
            pos = idx_to_class_pos.get(ct["idx"], -1)
            if 0 <= pos < len(today_class_list):
                val = today_class_list[pos]
                if val and val not in ["上午", "下午", ""]:
                    return val
            return None

        current = None
        next_item = None
        for ct in course_times:
            if ct["start"] <= current_minutes <= ct["end"]:
                val = course_at(ct)
                if val:
                    current = (ct, val)
                break

        if current:
            result["status"] = "in_class"
            result["current_course"] = current[1]
            result["current_period_idx"] = current[0]["idx"]
            result["period_type"] = "day"
            # 下一节：继续往后找，跳过空课（旧版遇到空课就停，导致"下节"丢失）
            for ct in course_times:
                if ct["start"] > current[0]["end"]:
                    val = course_at(ct)
                    if val:
                        result["next_course"] = val
                        result["next_period_idx"] = ct["idx"]
                        break
            return result

        # 当前不在上课：找最近的一节非空课
        for ct in course_times:
            if ct["start"] > current_minutes:
                val = course_at(ct)
                if val:
                    next_item = (ct, val)
                    break

        if next_item:
            result["status"] = "next_class"
            result["next_course"] = next_item[1]
            result["next_period_idx"] = next_item[0]["idx"]
            result["period_type"] = "day"
        else:
            # 白天课已结束但还没到 school_over 的边界情况，也交给晚自习判断
            ScheduleManager._fill_evening_status(result, schedule_data, current_minutes)
        return result

    @staticmethod
    def _fill_evening_status(result: Dict[str, Any],
                             schedule_data: Dict[str, Any],
                             current_minutes: int) -> Dict[str, Any]:
        """填充晚自习当前/下一节状态；没有配置时保持 school_over。"""
        evening_times = ScheduleManager._parse_evening_times(schedule_data)
        if not evening_times:
            result["status"] = "school_over"
            return result

        for ct in evening_times:
            if ct["start"] <= current_minutes <= ct["end"]:
                result["status"] = "in_class"
                result["current_course"] = "晚自习"
                result["current_evening_idx"] = ct["idx"]
                result["period_type"] = "evening"
                return result

        for ct in evening_times:
            if ct["start"] > current_minutes:
                result["status"] = "next_class"
                result["next_course"] = "晚自习"
                result["next_evening_idx"] = ct["idx"]
                result["period_type"] = "evening"
                return result

        result["status"] = "school_over"
        return result

    @staticmethod
    def is_school_over(schedule_data: Dict[str, Any], current_minutes: int) -> bool:
        """
        根据课表配置判断当前是否处于放学/午休状态
        :param schedule_data: 课表数据
        :param current_minutes: 当前时间的分钟数 (0~1439)
        :return: True 表示处于放学/午休状态
        """
        lunch_start = schedule_data.get("lunch_break_start", DEFAULT_LUNCH_START)
        lunch_end = schedule_data.get("lunch_break_end", DEFAULT_LUNCH_END)
        school_over = schedule_data.get("school_over_time", DEFAULT_SCHOOL_OVER)

        if lunch_start <= current_minutes < lunch_end:
            return True
        if current_minutes >= school_over:
            return True
        return False