"""
tests/test_80_evening.py - 8.0 晚自习横条 / 作业字幕 / 托盘 L2 测试

    cd D:\\WwxAutoSchedule
    python tests\\test_80_evening.py

覆盖：
1. 晚自习时段判定（含两节课之间的小课间、开始/结束边界）
2. 当天课程列表（供作业排序）
3. 作业字幕文本（排序、空作业、未登记）
4. 晚自习横条装配：时间 | 滚动作业 | 设置，且没有课程按钮
5. 竖版主窗口带托盘图标与晚自习检测定时器
"""
import os
import shutil
import sys
import tempfile
from datetime import date, datetime, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "Schedule7.5"))
os.chdir(os.path.join(ROOT, "Schedule7.5"))

_TMP = tempfile.mkdtemp(prefix="wwx-80-test-")
os.environ["APPDATA"] = _TMP
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["WWX_LAN_UDP_PORT"] = "19475"
os.environ["WWX_LAN_API_PORT"] = "19476"
os.environ["WWX_LAN_FILE_PORT"] = "19477"

from PyQt5.QtWidgets import QApplication  # noqa: E402
from PyQt5.QtTest import QTest  # noqa: E402

app = QApplication(sys.argv)

# 测试会真的构造主窗口，别让它反复改桌面壁纸
from core.config_manager import ConfigManager  # noqa: E402
ConfigManager().update({"wallpaper_enabled": False})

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
    return {
        "class_name": "高二3班",
        "semester_start_monday": "2026-08-24",
        "week_mode": "start_date",
        "all_class_name_list": ["语文", "数学", "英语", "物理", "化学"],
        "class_dir": {
            "1": ["语文", "上午", "数学", "英语", "物理", "", "下午", "化学"],
        },
        "class_dir_even": {},
        "course_time_configs": [
            {"course_name": "早读", "button_attr": "button_zaodu",
             "start_time": "07:30:00", "end_time": "07:50:00"},
            {"course_name": "第1节课", "button_attr": "button_1",
             "start_time": "08:00:00", "end_time": "08:45:00"},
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


def test_evening_span():
    from core.schedule_manager import ScheduleManager
    data = make_schedule()
    assert ScheduleManager.get_evening_span(data) == (18 * 60 + 50, 21 * 60 + 50)
    assert ScheduleManager.is_in_evening_study(data, datetime(2026, 12, 7, 19, 10)) is True
    # 两节之间的小课间也算晚自习，避免 19:50-20:00 来回切窗口
    assert ScheduleManager.is_in_evening_study(data, datetime(2026, 12, 7, 19, 55)) is True
    assert ScheduleManager.is_in_evening_study(data, datetime(2026, 12, 7, 18, 49)) is False
    assert ScheduleManager.is_in_evening_study(data, datetime(2026, 12, 7, 21, 50)) is False
    # 没有晚自习配置
    assert ScheduleManager.is_in_evening_study({"class_dir": {}}) is False


def test_day_courses():
    from core.schedule_manager import ScheduleManager
    data = make_schedule()
    courses = ScheduleManager.get_day_courses(data, date(2026, 12, 7))  # 周一
    assert courses == ["语文", "数学", "英语", "物理", "化学"], courses


def test_homework_marquee_text():
    from core.homework_store import HomeworkStore
    path = os.path.join(_TMP, "homework_marquee.json")
    store = HomeworkStore(path)
    assert store.build_marquee_text(["数学", "语文"]) == ""

    today = date.today()
    store.set_day(today, {
        "语文": ["背诵课文"],
        "数学": ["小本 16 页", "改错"],
    })
    text = store.build_marquee_text(["数学", "英语", "语文"])
    assert text == "数学：小本 16 页、改错　｜　语文：背诵课文", text

    # 课程顺序里没有的科目也要带上
    store.set_day(today, {"语文": ["背诵"], "班会": ["准备材料"]})
    text = store.build_marquee_text(["语文"])
    assert "班会：准备材料" in text, text


def test_config_defaults():
    from core.config_manager import ConfigManager
    cfg = ConfigManager().get_topbar_config()
    assert cfg.get("auto_evening_switch") is True, cfg
    assert int(cfg.get("homework_font_size", 0)) == 28, cfg
    assert int(cfg.get("homework_scroll_speed", -1)) == 70, cfg


def test_evening_bar_ui():
    from core.homework_store import HomeworkStore
    from ui.topbar.topbar_window import TopBarWindow

    store = HomeworkStore()
    store.set_day(date.today(), {"数学": ["小本 16 页"]})

    win = TopBarWindow(schedule_data=make_schedule(), evening_mode=True)
    win.show()
    app.processEvents()

    layout = win.centralWidget().layout()
    idx_time = layout.indexOf(win.time_label)
    idx_countdown = layout.indexOf(win.countdown_label)
    idx_marquee = layout.indexOf(win.homework_marquee)
    idx_setting = layout.indexOf(win.btn_setting)
    assert idx_time == 0, "时间必须在最左边"
    assert hasattr(win, "homework_marquee"), "缺少滚动作业字幕"
    # 顺序：时间 → "- 距下课" → 滚动作业 → 设置
    assert idx_time < idx_countdown < idx_marquee < idx_setting, (
        idx_time, idx_countdown, idx_marquee, idx_setting
    )
    assert hasattr(win, "progress_line"), "横条应有顶部进度线"

    text = win.homework_marquee.text()
    assert "今日作业" in text and "数学" in text and "小本 16 页" in text, text
    assert win.course_buttons == [], "晚自习横条不应有课程按钮"
    assert not hasattr(win, "switch_mode_btn"), "晚自习横条不应有模式切换按钮"
    assert hasattr(win, "tray_icon"), "横条应有托盘图标"
    assert win._evening_timer.isActive(), "晚自习横条应定时检查是否结束"

    # 应用新字号/速度（设置里改完立即生效）
    win.apply_homework_display()
    assert win.homework_marquee._font_size >= 14
    win.hide()


def test_empty_homework_hint():
    from core.homework_store import HomeworkStore
    from ui.topbar.topbar_window import TopBarWindow

    HomeworkStore().set_day(date.today(), {})   # 清空

    win = TopBarWindow(schedule_data=make_schedule(), evening_mode=True)
    win.show()
    app.processEvents()
    text = win.homework_marquee.text()
    assert "还没有配置作业" in text and "点这里配置" in text, text
    assert win.homework_marquee._is_placeholder is True
    win.hide()


def test_vertical_window_tray():
    from ui.main_window import MainWindow

    win = MainWindow(schedule_data=make_schedule())
    win.show()
    app.processEvents()
    assert hasattr(win, "tray_icon"), "竖版主窗口应有托盘图标"
    assert win._evening_timer.isActive(), "竖版主窗口应定时检查晚自习"
    win.hide()


def test_day_bar_watches_evening():
    from ui.topbar.topbar_window import TopBarWindow
    win = TopBarWindow(schedule_data=make_schedule(), evening_mode=False)
    win.show()
    app.processEvents()
    assert hasattr(win, "switch_mode_btn"), "白天横条应有模式切换按钮"
    assert win._evening_timer.isActive(), "白天横条也要盯着晚自习开始"
    win.hide()


def test_switch_vertical_to_bar_and_back():
    from core.config_manager import ConfigManager
    from ui.main_window import MainWindow
    from ui.topbar.topbar_window import TopBarWindow

    now = datetime.now()
    if now.hour == 0 and now.minute < 10:
        return   # 跨零点附近跳过，避免时间段算反
    start = (now - timedelta(minutes=5)).strftime("%H:%M:%S")
    end = (now + timedelta(minutes=5)).strftime("%H:%M:%S")

    data = make_schedule()
    data["evening_study_configs"] = [{
        "course_name": "晚自习1", "button_attr": "button_evening_1",
        "start_time": start, "end_time": end,
    }]

    cfg = ConfigManager()
    cfg.update({"evening_override_date": ""})
    cfg.set_topbar_config(auto_evening_switch=True)
    cfg.set_window_mode("vertical")

    win = MainWindow(schedule_data=data)
    win.show()
    app.processEvents()
    win._check_evening_enter()
    app.processEvents()

    bar = app._main_window
    assert isinstance(bar, TopBarWindow), type(bar)
    assert bar.evening_mode is True
    assert win.isVisible() is False

    # 把晚自习改成"已经结束"，横条应自动换回竖版
    bar.schedule_data["evening_study_configs"][0]["end_time"] = "00:00:00"
    bar.schedule_data["evening_study_configs"][0]["start_time"] = "00:00:00"
    QTest.qWait(2100)          # 等 evening_switch 的 2 秒防抖解锁
    bar._check_evening_transition()
    app.processEvents()

    back = app._main_window
    assert isinstance(back, MainWindow), type(back)
    assert bar.isVisible() is False
    back.hide()


def test_period_countdown():
    from core.schedule_manager import ScheduleManager

    # 上课中：08:10，第1节 08:00-08:45 → 距下课 35:00，进度 10/45
    data = make_schedule()
    cd = ScheduleManager.get_period_countdown(data, datetime(2026, 12, 7, 8, 10, 0))
    assert cd and cd["phase"] == "class" and cd["label"] == "距下课", cd
    assert cd["seconds"] == 35 * 60, cd
    assert abs(cd["progress"] - 10 / 45) < 0.01, cd
    assert cd["course"] == "第1节课", cd

    # 课间：08:50，下一节 08:55 → 距上课 05:00
    data2 = make_schedule()
    data2["course_time_configs"] = [
        {"course_name": "第1节课", "button_attr": "button_1",
         "start_time": "08:00:00", "end_time": "08:45:00"},
        {"course_name": "第2节课", "button_attr": "button_2",
         "start_time": "08:55:00", "end_time": "09:40:00"},
    ]
    cd = ScheduleManager.get_period_countdown(data2, datetime(2026, 12, 7, 8, 50, 0))
    assert cd and cd["phase"] == "break" and cd["label"] == "距上课", cd
    assert cd["seconds"] == 300, cd
    assert abs(cd["progress"] - 0.5) < 0.01, cd

    # 晚自习课间：19:55，下一节 20:00
    cd = ScheduleManager.get_period_countdown(data, datetime(2026, 12, 7, 19, 55, 0))
    assert cd and cd["label"] == "距上课" and cd["seconds"] == 300, cd

    # 放学后到晚上第一节超过 1 小时：不显示
    assert ScheduleManager.get_period_countdown(data, datetime(2026, 12, 7, 16, 0, 0)) is None
    # 全部结束
    assert ScheduleManager.get_period_countdown(data, datetime(2026, 12, 7, 22, 30, 0)) is None
    # 没有任何时间配置
    assert ScheduleManager.get_period_countdown({"class_dir": {}}) is None


def test_progress_line_widget():
    from ui.progress_line import ProgressLine

    line = ProgressLine(None, 2)
    assert line.height() == 2
    line.set_value(0.5)
    assert abs(line.value() - 0.5) < 1e-6
    line.set_value(3)
    assert line.value() == 1.0
    line.set_value(-2)
    assert line.value() == 0.0


def test_homework_color_config():
    from core.config_manager import ConfigManager
    from ui.topbar.topbar_window import TopBarWindow

    cfg = ConfigManager()
    assert cfg.get_topbar_config().get("homework_text_color") == "#FFFFFF"
    cfg.set_topbar_config(homework_text_color="#FFD166")

    win = TopBarWindow(schedule_data=make_schedule(), evening_mode=True)
    win.show()
    app.processEvents()
    assert win.homework_marquee._color == "#FFD166", win.homework_marquee._color
    # 立即应用颜色（设置里改完不重启）
    cfg.set_topbar_config(homework_text_color="#7FD3FF")
    win.apply_homework_display()
    assert win.homework_marquee._color == "#7FD3FF"
    win.hide()
    cfg.set_topbar_config(homework_text_color="#FFFFFF")


def test_rebuild_keeps_countdown():
    """切换星期/跨天重建课程按钮时，不能把倒计时和进度线一起删掉。"""
    from core.config_manager import ConfigManager
    from ui.topbar.topbar_window import TopBarWindow

    ConfigManager().set_display_week_override(1)
    try:
        win = TopBarWindow(schedule_data=make_schedule(), evening_mode=False)
        win.show()
        app.processEvents()
        win._rebuild_course_buttons()
        app.processEvents()
        layout = win.centralWidget().layout()
        assert layout.indexOf(win.countdown_label) >= 0, "重建后倒计时标签丢了"
        assert hasattr(win, "progress_line"), "缺少进度线"
        win.hide()
    finally:
        ConfigManager().clear_display_week_override()


def test_settings_entries():
    from ui.main_window import MainWindow
    from ui.settings import SettingsWindow, TopBarSettingsDialog

    main = MainWindow(schedule_data=make_schedule())
    settings = SettingsWindow(main)
    assert settings.homework_btn.text() == "📝 配置今日作业", settings.homework_btn.text()

    dialog = TopBarSettingsDialog(settings)
    assert dialog.homework_font_spin.value() == 28, dialog.homework_font_spin.value()
    assert dialog.homework_speed_slider.value() == 70, dialog.homework_speed_slider.value()
    assert dialog.auto_evening_check.isChecked() is True

    dialog.deleteLater()
    settings.deleteLater()
    main.deleteLater()


def main():
    check("晚自习时段判定", test_evening_span)
    check("当天课程列表", test_day_courses)
    check("作业字幕文本", test_homework_marquee_text)
    check("横条新增配置默认值", test_config_defaults)
    check("晚自习横条装配（左时间/中作业/右设置）", test_evening_bar_ui)
    check("未配置作业时的提示", test_empty_homework_hint)
    check("竖版主窗口托盘与晚自习定时器", test_vertical_window_tray)
    check("白天横条也会盯晚自习开始", test_day_bar_watches_evening)
    check("距下课/距上课倒计时", test_period_countdown)
    check("2 像素进度线控件", test_progress_line_widget)
    check("作业字幕颜色可配置并立即生效", test_homework_color_config)
    check("重建课程按钮不丢倒计时/进度线", test_rebuild_keeps_countdown)
    check("竖版→晚自习横条→竖版自动切换", test_switch_vertical_to_bar_and_back)
    check("设置窗口的配置作业入口与字幕参数", test_settings_entries)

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
