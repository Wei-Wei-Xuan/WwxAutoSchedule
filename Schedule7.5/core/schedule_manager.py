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
    def calc_is_even_week(schedule_data: Dict[str, Any]) -> bool:
        """
        根据课表数据判断当前是单周还是双周。
        支持三种录入方式：
        1. start_date: 根据学期起始周一日期自动计算
        2. current_week: 根据用户输入的当前周数判断
        3. direct: 用户直接指定单周/双周

        :param schedule_data: 完整的课表数据字典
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
            today = date.today()
            if today < start:
                return False
            days_diff = (today - start).days
            semester_week = (days_diff // 7) + 1
            return semester_week % 2 == 0
        except (ValueError, TypeError) as e:
            logger.error(f"计算单双周失败: {e}", exc_info=True)
            return False

    @staticmethod
    def get_current_course_status(schedule_data: Dict[str, Any], current_weekday: int) -> Dict[str, Any]:
        """
        核心算法：根据当前时间和课表数据，判定当前/下一节课或放学状态
        """
        if not isinstance(schedule_data, dict):
            logger.error(f"期望 dict，收到 {type(schedule_data).__name__}")
            raise TypeError(f"期望 dict，收到 {type(schedule_data).__name__}")

        class_name = schedule_data.get('class_name', '未知班级')
        result = {
            "status": "school_over",
            "current_course": None,
            "next_course": None,
            "class_name": class_name
        }

        now = datetime.now()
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
            return result

        lunch_start = schedule_data.get("lunch_break_start", 750)
        lunch_end = schedule_data.get("lunch_break_end", 820)
        school_over = schedule_data.get("school_over_time", 1110)

        if lunch_start <= current_minutes < lunch_end:
            return result
        if current_minutes >= school_over:
            return result

        is_even = ScheduleManager.calc_is_even_week(schedule_data)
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

        current_course = None
        next_course = None

        for ct in course_times:
            if ct["start"] <= current_minutes <= ct["end"]:
                pos = idx_to_class_pos.get(ct["idx"], -1)
                if 0 <= pos < len(today_class_list):
                    val = today_class_list[pos]
                    if val and val not in ["上午", "下午", ""]:
                        current_course = val
                break

        if not current_course:
            for ct in course_times:
                if ct["start"] > current_minutes:
                    pos = idx_to_class_pos.get(ct["idx"], -1)
                    if 0 <= pos < len(today_class_list):
                        val = today_class_list[pos]
                        if val and val not in ["上午", "下午", ""]:
                            next_course = val
                    break

        if current_course:
            result["status"] = "in_class"
            result["current_course"] = current_course
        elif next_course:
            result["status"] = "next_class"
            result["next_course"] = next_course
        else:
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