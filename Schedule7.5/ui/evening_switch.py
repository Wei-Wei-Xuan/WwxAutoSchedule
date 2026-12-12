"""
ui/evening_switch.py - 晚自习时段自动切换主窗口（8.0 新增）

规则：
  1. 到了晚自习时间（课表里 evening_study_configs 的第一节开始 ~ 最后一节结束），
     竖版主窗口自动换成横版主窗口，横条中间滚动当天作业；
  2. 晚自习结束后再换回竖版；
  3. 用户在设置/托盘里手动切换过窗口模式时，当天不再自动抢回来
     （config.json 记 evening_override_date = 今天）；
  4. 关闭「横版窗口设置 → 晚自习自动切换」就完全回到旧行为。

实现方式：不重启进程，直接新建目标窗口并挂到 app._main_window，
旧窗口 hide + 停掉所有定时器（避免两个窗口同时刷壁纸/抢托盘），
但保留对象不销毁 —— 设置窗口等工具窗口还持有旧主窗口的引用，
立即 deleteLater 会留下野指针。
"""
from datetime import date

from PyQt5.QtCore import QTimer
from PyQt5.QtWidgets import QApplication

from core.config_manager import ConfigManager
from core.schedule_manager import ScheduleManager
from utils.logger import get_logger

logger = get_logger(__name__)

_switching = False


def _today_key() -> str:
    return date.today().strftime("%Y-%m-%d")


def auto_evening_enabled() -> bool:
    try:
        return bool(ConfigManager().get_topbar_config().get("auto_evening_switch", True))
    except Exception as e:
        logger.warning(f"读取晚自习自动切换配置失败：{e}")
        return True


def manual_override_today() -> bool:
    """用户今天手动选过窗口模式？"""
    try:
        return str(ConfigManager().get("evening_override_date", "")) == _today_key()
    except Exception:
        return False


def mark_manual_window_mode():
    """手动切换窗口模式时调用：当天不再被晚自习自动切换覆盖。"""
    try:
        ConfigManager().update({"evening_override_date": _today_key()})
        logger.info("已记录手动窗口模式，今天不再自动切换")
    except Exception as e:
        logger.warning(f"记录手动窗口模式失败：{e}")


def should_show_evening_bar(schedule_data) -> bool:
    """现在是否应该显示晚自习横条。"""
    if not auto_evening_enabled() or manual_override_today():
        return False
    return ScheduleManager.is_in_evening_study(schedule_data)


def clone_schedule_data(window) -> dict:
    """
    给新窗口准备课表数据：用"基线"重建 class_dir，避免当天的换课覆盖被叠加两次
    （构造函数里还会再叠一次 config.json 的覆盖）。
    """
    data = dict(getattr(window, "schedule_data", {}) or {})
    base = getattr(window, "_base_class_dir", None)
    if base:
        data["class_dir"] = {str(k): list(v) for k, v in base.items()}
    base_even = getattr(window, "_base_class_dir_even", None)
    if base_even:
        data["class_dir_even"] = {str(k): list(v) for k, v in base_even.items()}
    return data


def suspend_window(window):
    """隐藏旧主窗口：停掉它所有定时器、收起托盘图标，避免和窗口抢资源。"""
    if window is None:
        return
    try:
        for timer in window.findChildren(QTimer):
            timer.stop()
    except Exception as e:
        logger.debug(f"停止旧窗口定时器失败：{e}")
    try:
        tray = getattr(window, "tray_icon", None)
        if tray is not None:
            tray.hide()
    except Exception:
        pass
    try:
        window.hide()
    except Exception as e:
        logger.debug(f"隐藏旧窗口失败：{e}")


def _replace_window(app, owner, factory, reason: str):
    global _switching
    if _switching:
        return None
    _switching = True
    try:
        new_window = factory(clone_schedule_data(owner))
        new_window.show()
        app._main_window = new_window
        app._main_window_created = True
        suspend_window(owner)
        logger.info(f"[晚自习] 主窗口已自动切换：{reason}")
        return new_window
    except Exception as e:
        logger.error(f"[晚自习] 切换主窗口失败：{e}", exc_info=True)
        return None
    finally:
        # 切换后 2 秒内不响应新的切换请求，避免两个窗口来回打架
        QTimer.singleShot(2000, _unlock)


def _unlock():
    global _switching
    _switching = False


def switch_to_evening_bar(owner):
    """竖版 → 晚自习横版。"""
    app = QApplication.instance()
    if app is None:
        return None
    from ui.topbar.topbar_window import TopBarWindow
    return _replace_window(
        app, owner,
        lambda data: TopBarWindow(schedule_data=data, evening_mode=True),
        "竖版 → 横版（晚自习）",
    )


def switch_to_vertical(owner):
    """晚自习横版 → 竖版。"""
    app = QApplication.instance()
    if app is None:
        return None
    from ui.main_window import MainWindow
    return _replace_window(
        app, owner,
        lambda data: MainWindow(schedule_data=data),
        "横版 → 竖版（晚自习结束）",
    )


def switch_to_day_bar(owner):
    """晚自习横版 → 白天的普通横版（用户本来就偏好横条时用）。"""
    app = QApplication.instance()
    if app is None:
        return None
    from ui.topbar.topbar_window import TopBarWindow
    return _replace_window(
        app, owner,
        lambda data: TopBarWindow(schedule_data=data, evening_mode=False),
        "晚自习横版 → 普通横版",
    )


def leave_evening_mode(owner):
    """晚自习状态结束时离开横条：按用户在配置里的窗口模式决定回哪种窗口。"""
    try:
        if ConfigManager().get_window_mode() == "topbar":
            return switch_to_day_bar(owner)
    except Exception as e:
        logger.warning(f"读取窗口模式失败：{e}")
    return switch_to_vertical(owner)
