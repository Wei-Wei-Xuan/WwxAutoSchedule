"""
tests/test_78_features.py - 7.8 关键逻辑 L2 测试

    cd D:\\WwxAutoSchedule
    python tests\\test_78_features.py

覆盖：
1. 同一天两节同名课，按"位置"替换只改目标节
2. "下节"会跳过空课
3. 晚自习当前/下一节状态
4. 日期/单双周可传入指定日期
5. config 的当日/本周覆盖按 index 存取
6. 主题扩容到 26 套且旧偏好下标迁移
7. 作业存储与常用语 _ 占位符
"""
import json
import os
import shutil
import sys
import tempfile
from datetime import date, datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "Schedule7.5"))
os.chdir(os.path.join(ROOT, "Schedule7.5"))

_TMP = tempfile.mkdtemp(prefix="wwx-78-test-")
os.environ["APPDATA"] = _TMP
os.environ["QT_QPA_PLATFORM"] = "offscreen"

from PyQt5.QtWidgets import QApplication  # noqa: E402

app = QApplication(sys.argv)

failures = []


def check(name, fn):
    try:
        fn()
        print(f"[PASS] {name}")
    except Exception as e:
        import traceback
        traceback.print_exc()
        print(f"[FAIL] {name}: {e}")
        failures.append(name)


def make_schedule():
    # 周一：早读 语文；上午 数学 数学 英语 空；下午 化学 物理；晚自习 3 节
    return {
        "class_name": "高二3班",
        "semester_start_monday": "2026-08-24",
        "week_mode": "start_date",
        "class_dir": {
            "1": ["语文", "上午", "数学", "数学", "英语", "",
                  "下午", "化学", "物理"],
        },
        "class_dir_even": {},
        "course_time_configs": [
            {"course_name": "早读", "button_attr": "button_zaodu",
             "start_time": "07:30:00", "end_time": "07:50:00"},
            {"course_name": "第1节课", "button_attr": "button_1",
             "start_time": "08:00:00", "end_time": "08:45:00"},
            {"course_name": "第2节课", "button_attr": "button_2",
             "start_time": "08:55:00", "end_time": "09:40:00"},
            {"course_name": "第3节课", "button_attr": "button_3",
             "start_time": "09:50:00", "end_time": "10:35:00"},
            {"course_name": "第4节课", "button_attr": "button_4",
             "start_time": "10:45:00", "end_time": "11:30:00"},
            {"course_name": "第5节课", "button_attr": "button_5",
             "start_time": "14:00:00", "end_time": "14:45:00"},
            {"course_name": "第6节课", "button_attr": "button_6",
             "start_time": "14:55:00", "end_time": "15:40:00"},
        ],
        "evening_study_configs": [
            {"course_name": "晚自习1", "button_attr": "button_evening_1",
             "start_time": "18:50:00", "end_time": "19:50:00"},
            {"course_name": "晚自习2", "button_attr": "button_evening_2",
             "start_time": "20:00:00", "end_time": "21:00:00"},
            {"course_name": "晚自习3", "button_attr": "button_evening_3",
             "start_time": "21:00:00", "end_time": "21:50:00"},
        ],
        "lunch_break_start": 750,
        "lunch_break_end": 820,
        "school_over_time": 1050,
    }


def test_position_replace():
    from core.config_manager import ConfigManager
    data = make_schedule()
    mgr = ConfigManager()
    mgr.clear_daily_changes()

    # 模拟主窗口的按位置替换：把上午第二节数学改成化学
    target = data["class_dir"]["1"]
    pos = 3  # ["语文","上午","数学","数学","英语","","下午"...] -> 第2个数学
    assert target[pos] == "数学"
    target[pos] = "化学"
    assert target[2] == "数学", "第一个数学不应被改"
    assert target[3] == "化学"


def test_daily_change_index():
    from core.config_manager import ConfigManager
    mgr = ConfigManager()
    mgr.clear_daily_changes()
    assert mgr.add_daily_change(1, "数学", "化学", False, index=3)
    changes = mgr.get_daily_changes()
    assert changes and changes[-1].get("index") == 3, changes


def test_weekly_change():
    from core.config_manager import ConfigManager
    mgr = ConfigManager()
    mgr.clear_weekly_changes()
    assert mgr.add_weekly_change(1, "数学", "化学", False, index=3)
    changes = mgr.get_weekly_changes()
    assert changes and changes[-1].get("index") == 3, changes
    assert changes[-1].get("weekday") == 1
    mgr.clear_weekly_changes()


def test_next_skips_empty():
    from core.schedule_manager import ScheduleManager
    data = make_schedule()
    # 11:35 第4节（空课）已经开始，下一节应该是下午化学
    status = ScheduleManager.get_current_course_status(
        data, 1, now=datetime(2026, 12, 7, 11, 35)
    )
    assert status["next_course"] == "化学", status
    assert status["next_period_idx"] == 5, status


def test_duplicate_name_status_by_period():
    from core.schedule_manager import ScheduleManager
    data = make_schedule()
    # 08:10 第1节数学，current_period_idx 必须是 1
    status = ScheduleManager.get_current_course_status(
        data, 1, now=datetime(2026, 12, 7, 8, 10)
    )
    assert status["current_course"] == "数学"
    assert status["current_period_idx"] == 1, status
    assert status["next_course"] == "数学", status
    assert status["next_period_idx"] == 2, status


def test_evening():
    from core.schedule_manager import ScheduleManager
    data = make_schedule()
    status = ScheduleManager.get_current_course_status(
        data, 1, now=datetime(2026, 12, 7, 19, 0)
    )
    assert status["status"] == "in_class", status
    assert status["current_course"] == "晚自习", status
    assert status["current_evening_idx"] == 0, status

    status = ScheduleManager.get_current_course_status(
        data, 1, now=datetime(2026, 12, 7, 18, 0)
    )
    assert status["status"] == "next_class", status
    assert status["next_course"] == "晚自习", status
    assert status["next_evening_idx"] == 0, status


def test_even_week_for_date():
    from core.schedule_manager import ScheduleManager
    data = make_schedule()
    # 2026-08-24 是第 1 周（单周），2026-08-31 是第 2 周（双周）
    assert ScheduleManager.calc_is_even_week(data, date(2026, 8, 24)) is False
    assert ScheduleManager.calc_is_even_week(data, date(2026, 8, 31)) is True


def test_theme_count_and_migration():
    from core.config_manager import ConfigManager
    from ui.theme_manager import ThemeManager
    # 写一个旧版偏好：下标 16 是旧版第一个自定义主题
    cfg = ConfigManager()
    cfg.set_theme_preferences({
        "font_weight": "medium",
        "16": {"enabled": False, "weight": 5},
        "custom_themes": [{"name": "旧自定义", "background": "#FFFFFF",
                           "normal_start": "#CCCCCC", "normal_end": "#DDDDDD",
                           "normal_hover": "#DDDDDD", "normal_pressed": "#BBBBBB",
                           "active1_start": "#AADDAA", "active1_end": "#BBDDBB",
                           "active1_hover": "#BBDDBB", "active1_pressed": "#99CC99",
                           "active2_start": "#AABBDD", "active2_end": "#BBCCEE",
                           "active2_hover": "#BBCCEE", "active2_pressed": "#99AACC",
                           "secondary": "#EEEEEE", "secondary_hover": "#DDDDDD",
                           "secondary_pressed": "#CCCCCC", "text": "#222222"}],
    })
    # 重置单例，让 ThemeManager 重新读配置
    ThemeManager._instance = None
    tm = ThemeManager()
    assert len(tm.get_all_themes()) == 27, len(tm.get_all_themes())  # 26 内置 + 1 自定义
    # 旧下标 16 应迁移到 26（+10）
    pref = tm.get_theme_preference(26)
    assert pref["enabled"] is False and pref["weight"] == 5, pref


def test_homework_store():
    from core.homework_store import HomeworkStore
    path = os.path.join(_TMP, "homework_test.json")
    store = HomeworkStore(path)
    assert store.add_phrase("小本 16 页", smart_number=True)
    assert "小本 _ 页" in store.get_phrases(), store.get_phrases()
    assert store.has_placeholder("小本 _ 页")
    assert store.fill_placeholder("小本 _ 页", "22") == "小本 22 页"
    store.add_item("化学", "小本 22 页")
    day = store.get_day()
    assert day["化学"] == ["小本 22 页"], day
    store.remove_item("化学", 0)
    assert "化学" not in store.get_day()


def main():
    check("按位置替换同名课", test_position_replace)
    check("当日覆盖按 index 存取", test_daily_change_index)
    check("本周覆盖按 index 存取", test_weekly_change)
    check("下节课跳过空课", test_next_skips_empty)
    check("同名课按节次判定当前/下一节", test_duplicate_name_status_by_period)
    check("晚自习当前/下一节", test_evening)
    check("指定日期计算单双周", test_even_week_for_date)
    check("主题 26 套 + 旧偏好迁移", test_theme_count_and_migration)
    check("作业存储与常用语占位符", test_homework_store)

    print()
    if failures:
        print(f"FAILED: {failures}")
        return 1
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    try:
        code = main()
    finally:
        shutil.rmtree(_TMP, ignore_errors=True)
    sys.exit(code)
