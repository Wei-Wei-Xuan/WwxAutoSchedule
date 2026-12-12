"""
main.py - 程序唯一入口
【7.4 改进】aboutToQuit 超时保护，显式停止 admin_auth 和 power_scheduler；faulthandler 启用
"""

import sys
import os
import multiprocessing
import faulthandler
from PyQt5.QtWidgets import QApplication, QMessageBox, QDialog
from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtGui import QFont, QFontDatabase

from ui.theme_manager import ThemeManager
from core.config_manager import ConfigManager
from utils.file_utils import FileUtils
from utils.logger import init_logging, get_logger, info, error
from hardware.system_utils import check_and_set_startup, get_current_wallpaper_path
from core.schedule_manager import ScheduleManager
from version import APP_VERSION

# 启用 faulthandler，捕获底层崩溃（但会输出到 stderr，可考虑重定向）
faulthandler.enable()

logger = get_logger(__name__)

# 8.0：更新脚本安装失败后会带这个参数重启旧版本，本次启动不再自动装同一个包，
# 否则会"启动→安装→失败→再启动"无限循环。
SKIP_AUTO_UPDATE = "--skip-auto-update" in sys.argv


def maybe_run_updater_script():
    """
    打包后 sys.executable 是 main.exe 而不是 python.exe，
    旧版 `Popen([sys.executable, script])` 实际会再启动一个课表进程，更新脚本从未执行。
    新版由 updater 以 `main.exe --run-updater <script>` 调用，这里在执行任何网络/UI
    初始化之前直接把脚本跑起来（脚本只用标准库）。
    """
    argv = sys.argv
    if "--run-updater" not in argv:
        return
    idx = argv.index("--run-updater")
    if idx + 1 >= len(argv):
        return
    script = argv[idx + 1]
    try:
        import runpy
        runpy.run_path(script, run_name="__main__")
    except Exception as e:
        try:
            with open(os.path.join(os.path.dirname(script), "updater.log"), "a", encoding="utf-8") as f:
                f.write(f"[入口] 运行更新脚本失败：{e}\n")
        except Exception:
            pass
    sys.exit(0)


def load_custom_font():
    file_utils = FileUtils()
    font_path = file_utils.get_resource_path("myfont.ttf")
    if not os.path.exists(font_path):
        info("瘦金体字体文件未找到，将使用默认字体")
        logger.debug(f"[字体] 查找路径：{font_path}")
        return None
    try:
        font_id = QFontDatabase.addApplicationFont(font_path)
        if font_id == -1:
            info("加载瘦金体字体失败")
            return None
        families = QFontDatabase.applicationFontFamilies(font_id)
        if families:
            family = families[0]
            info(f"瘦金体字体加载成功：{family}")
            return family
        return None
    except Exception as e:
        error(f"加载字体异常：{e}", exc_info=True)
        return None


def show_welcome_message():
    msg = QMessageBox()
    msg.setWindowTitle("欢迎使用 Wwx 自动课表")
    msg.setText(
        "👋 欢迎第一次使用 Wwx 自动课表！\n\n"
        "接下来，您需要创建一个课表。\n"
        "请按照以下步骤操作：\n\n"
        "1️⃣ 选择年级和班级\n"
        "2️⃣ 选择单双周判定方式（开学日期/当前周数）\n"
        "3️⃣ 配置课程时间（早读、上午、下午）\n"
        "4️⃣ 在下方表格中填写每天的具体课程\n"
        "5️⃣ 点击「生成 JSON 文件」完成创建\n\n"
        "💡 创建完成后，程序会自动重启并显示主课表窗口。"
    )
    msg.setIcon(QMessageBox.Information)
    msg.setStandardButtons(QMessageBox.Ok)
    msg.exec_()


def show_load_failed_dialog(error_msg):
    msg = QMessageBox()
    msg.setWindowTitle("加载课表失败")
    msg.setIcon(QMessageBox.Critical)
    msg.setText(
        "❌ 无法加载课表文件\n\n"
        f"错误原因：{error_msg}\n\n"
        "这可能是由于课表文件损坏、格式错误或版本不兼容导致的。\n"
        "请选择以下操作："
    )
    btn_create = msg.addButton("创建新课表", QMessageBox.YesRole)
    btn_import = msg.addButton("导入已有课表", QMessageBox.NoRole)
    btn_exit = msg.addButton("退出程序", QMessageBox.RejectRole)
    msg.exec_()

    clicked = msg.clickedButton()
    if clicked == btn_create:
        return 'create'
    elif clicked == btn_import:
        return 'import'
    else:
        return 'exit'


def install_excepthook():
    """把未捕获异常写进日志，避免 PyQt5 在 slot 里直接 abort 后什么都不留下。"""
    def _hook(exc_type, exc_value, exc_tb):
        try:
            logger.critical(
                "未捕获异常：%s: %s",
                exc_type.__name__, exc_value, exc_info=(exc_type, exc_value, exc_tb),
            )
        except Exception:
            pass
        try:
            import traceback
            traceback.print_exception(exc_type, exc_value, exc_tb)
        except Exception:
            pass
    sys.excepthook = _hook


def ensure_evening_study_config(schedule_data, schedule_path):
    """
    旧课表没有 evening_study_configs 时提示补录。
    用户选择"现在配置"就打开课表编辑器（只显示晚自习卡片），
    保存后重新读取课表；不会改动原有课程。
    """
    if not isinstance(schedule_data, dict):
        return schedule_data
    if "evening_study_configs" in schedule_data:
        return schedule_data
    try:
        mgr = ConfigManager()
        if mgr.get("evening_prompt_disabled", False):
            return schedule_data
    except Exception:
        pass

    msg = QMessageBox()
    msg.setWindowTitle("需要补充晚自习时间")
    msg.setIcon(QMessageBox.Information)
    msg.setText(
        "这份课表是旧版本创建的，还没有晚自习时间。\n\n"
        "晚自习时间用于：作业窗口显示晚自习时段、主界面在放学后继续显示晚自习状态。\n"
        "现在补充吗？原有课程和时间不会改变。"
    )
    btn_now = msg.addButton("现在配置", QMessageBox.YesRole)
    btn_later = msg.addButton("稍后提醒", QMessageBox.NoRole)
    btn_never = msg.addButton("不再提醒", QMessageBox.RejectRole)
    msg.exec_()

    clicked = msg.clickedButton()
    if clicked == btn_never:
        try:
            ConfigManager().update({"evening_prompt_disabled": True})
        except Exception:
            pass
        return schedule_data
    if clicked != btn_now:
        return schedule_data

    try:
        from ui.schedule_creator import ScheduleCreatorWindow
        editor = ScheduleCreatorWindow(
            is_used=False, parent=None, modal=True,
            existing_schedule_path=schedule_path, evening_only=True,
        )
        editor.exec_()
        # 无论用户是否保存，都重新读一次；保存了就是新数据，没保存就是原数据
        return ScheduleManager.load_schedule(schedule_path)
    except Exception as e:
        logger.error(f"补充晚自习时间失败：{e}", exc_info=True)
        QMessageBox.warning(None, "补充失败", f"补充晚自习时间失败：{e}")
        return schedule_data


def start_main_window(app):
    from ui.main_window import MainWindow
    from ui.topbar.topbar_window import TopBarWindow
    from network.network_manager import NetworkManager

    config_mgr = ConfigManager()
    window_mode = config_mgr.get("window_mode", "vertical")
    file_utils = FileUtils()
    schedule_manager = ScheduleManager()

    logger.debug("[主窗口] 开始启动主窗口")

    last_schedule_config_path = file_utils.get_last_schedule_path()
    config_data = file_utils.load_json(last_schedule_config_path, default={})
    schedule_file_path = config_data.get("last_schedule_path")

    if not schedule_file_path or not os.path.exists(schedule_file_path):
        data_dir = file_utils.get_data_path()
        files = [f for f in os.listdir(data_dir) if f.endswith('_schedule.json')]
        if files:
            schedule_file_path = os.path.join(data_dir, files[0])
            file_utils.save_json(last_schedule_config_path, {"last_schedule_path": schedule_file_path})
            info(f"自动使用课表文件：{schedule_file_path}")
        else:
            error("未找到课表文件")
            QMessageBox.critical(
                None,
                "错误",
                "未找到课表文件！\n\n"
                "请重新运行程序并创建课表。"
            )
            sys.exit(1)

    try:
        schedule_data = schedule_manager.load_schedule(schedule_file_path)
        schedule_data = ensure_evening_study_config(schedule_data, schedule_file_path)
        ThemeManager().randomize_theme()
        info("已随机应用主题配色")

        try:
            network_mgr = NetworkManager()
            network_mgr.start()
            info("网络模块已启动")

            def stop_network():
                try:
                    import threading
                    def _do_stop():
                        network_mgr.stop()
                    t = threading.Thread(target=_do_stop)
                    t.daemon = True
                    t.start()
                    t.join(timeout=5.0)
                    if t.is_alive():
                        logger.warning("网络模块停止超时，强制继续")
                    else:
                        logger.info("网络模块已停止")
                except Exception as e:
                    error(f"停止网络模块失败：{e}", exc_info=True)
            app.aboutToQuit.connect(stop_network)

        except Exception as e:
            error(f"启动网络模块失败：{e}", exc_info=True)

        # 8.0：晚自习时段直接用横版主窗口启动（即使配置里选的是竖版），
        # 横条中间滚动当天作业；晚自习结束后再自动换回竖版。
        evening_now = False
        try:
            from ui.evening_switch import should_show_evening_bar
            evening_now = should_show_evening_bar(schedule_data)
        except Exception as e:
            logger.warning(f"[主窗口] 判断晚自习时段失败：{e}")

        if window_mode == "topbar" or evening_now:
            main_win = TopBarWindow(schedule_data=schedule_data, evening_mode=evening_now)
            logger.debug(f"[主窗口] 启动横条模式（晚自习={evening_now}）")
        else:
            main_win = MainWindow(schedule_data=schedule_data)
            logger.debug("[主窗口] 启动竖版模式")
        main_win.show()
        app._main_window = main_win
        logger.info("[主窗口] 主窗口已显示")
        QTimer.singleShot(1500, lambda: show_update_failure_notice(app))
        return main_win
    except Exception as e:
        error_msg = str(e)
        error(f"加载课表失败: {e}", exc_info=True)
        if len(error_msg) > 100:
            error_msg = error_msg[:100] + "..."
        choice = show_load_failed_dialog(error_msg)

        if choice == 'create':
            from ui.schedule_creator import ScheduleCreatorWindow
            editor = ScheduleCreatorWindow(is_used=False, parent=None, modal=False)
            editor.show()
        elif choice == 'import':
            from ui.settings import ImportScheduleWindow
            import_dialog = ImportScheduleWindow()
            if import_dialog.exec_() == QDialog.Accepted:
                from hardware.system_utils import restart_application
                restart_application()
        else:
            sys.exit(0)


def show_update_failure_notice(app):
    """上次自动更新失败时，用托盘气泡提示一次（不打断上课）。"""
    try:
        from update.updater import Updater
        notice = Updater().consume_failure_notice()
        if not notice:
            return
        version = notice.get("version") or "?"
        reason = notice.get("reason") or "未知原因"
        logger.warning(f"[更新] 上次自动更新 {version} 未完成：{reason}")
        window = getattr(app, "_main_window", None)
        tray = getattr(window, "tray_icon", None) if window else None
        if tray is not None:
            from PyQt5.QtWidgets import QSystemTrayIcon
            tray.showMessage(
                "上次自动更新未完成",
                f"版本 {version} 安装失败，已继续使用旧版本。\n原因：{reason}\n"
                f"详情见 %APPDATA%\\WwxAutoSchedule\\update\\updater.log",
                QSystemTrayIcon.Warning, 12000,
            )
    except Exception as e:
        logger.debug(f"[更新] 显示失败提示失败：{e}")


def setup_broadcast_listener(app):
    try:
        from network.broadcast_server import BroadcastServer
        from network.protocol import MessageType
        from update.updater import Updater

        bs = BroadcastServer()

        if not bs._running:
            logger.error("[广播监听] BroadcastServer 未正常运行，更新通知无法接收！")
            QTimer.singleShot(1000, lambda: QMessageBox.warning(
                None,
                "更新服务警告",
                "⚠️ 广播服务未正常运行，无法接收管理员推送的更新通知。\n\n"
                "可能原因：\n"
                "• 端口 12345 被其他程序占用\n"
                "• 网络配置异常\n\n"
                "您仍可手动检查更新（通过管理员推送）或在程序下次启动时自检更新。"
            ))
            return None, None

        updater = Updater()

        if not hasattr(app, '_broadcast_listener_connected'):
            app._broadcast_listener_connected = False

        if app._broadcast_listener_connected:
            logger.debug("[广播监听] 已连接，跳过重复连接")
            return bs, updater

        def on_broadcast_received(msg):
            if msg.type == MessageType.ADMIN_STATUS.value:
                content = msg.content
                if isinstance(content, dict) and content.get("update_version"):
                    logger.info(f"[广播监听] 收到更新广播，版本：{content.get('update_version')}")
                    updater.on_update_available(msg)

        bs.broadcast_received.connect(on_broadcast_received)
        app._broadcast_listener_connected = True
        logger.info("[广播监听] 已连接广播信号，普通客户端可接收更新通知")
        return bs, updater

    except Exception as e:
        err_text = str(e)
        logger.error(f"[广播监听] 设置失败：{e}", exc_info=True)
        # 注意：Python 3 在 except 结束后会删除 e，lambda 延迟执行时引用 e 会 NameError，
        # 所以先落成普通变量。
        QTimer.singleShot(1000, lambda: QMessageBox.warning(
            None,
            "更新服务错误",
            f"⚠️ 更新监听服务启动失败：{err_text}\n\n"
            "您仍可手动检查更新（通过管理员推送）或在程序下次启动时自检更新。"
        ))
        return None, None


def sync_app_version_with_build():
    """
    版本号的唯一真相是 version.py 的 APP_VERSION。
    旧版只靠 applied.json 回读，全新安装的机器永远是 0.0.0 → 接入 GitHub 更新后
    会每次开机都判定"有新版本"，白下几十 MB。这里在启动时把常量写回 config
    （局域网广播读的是 config.app_version）。
    """
    try:
        from utils.version_utils import is_version_greater, parse_version
        mgr = ConfigManager()
        current = mgr.get_app_version()
        # 已下载并安装完成后，清掉"待安装"标记（安装没成功时 pending > 当前版本，会保留）
        pending = (mgr.get_github_update().get("pending_version") or "").strip()
        if pending and parse_version(pending) <= parse_version(APP_VERSION):
            mgr.set_github_update(pending_version="")
        if parse_version(current) == parse_version(APP_VERSION):
            return current
        if is_version_greater(APP_VERSION, current):
            mgr.set_app_version(APP_VERSION)
            logger.info(f"[版本] 本地版本号 {current} → {APP_VERSION}（以程序常量为准）")
            return APP_VERSION
        logger.warning(f"[版本] 配置版本 {current} 高于程序常量 {APP_VERSION}，保留配置值（防止回退）")
        return current
    except Exception as e:
        logger.warning(f"[版本] 同步版本号失败：{e}")
        return None


def main():
    # 初始化日志（放在最前面）
    init_logging()
    install_excepthook()
    logger.info(f"程序启动，版本 {APP_VERSION}")
    logger.info("=" * 60)

    # 上次更新是否真的生效：由更新脚本写 applied.json，新版本启动时读回。
    # 旧版在"下载完成"时就改版本号，更新失败也会显示新版本 → 永远不会重试。
    try:
        from update.updater import Updater
        applied = Updater().apply_pending_version()
        if applied:
            logger.info(f"[更新] 版本已更新为 {applied}")
    except Exception as e:
        logger.warning(f"[更新] 读取已应用版本失败：{e}")

    sync_app_version_with_build()

    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling)
    QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps)

    app = QApplication(sys.argv)
    # 8.0：主窗口收进托盘后，"最后一个窗口关闭"不能把程序带走，
    # 否则隐藏主窗口 → 打开设置 → 关闭设置 会直接退出。
    app.setQuitOnLastWindowClosed(False)
    logger.debug("[主程序] QApplication 创建成功")

    # 更新后旧版本目录会留在程序目录旁（更新进程当时还在运行，删不掉）。
    # 等 5 秒再清理，避免和还没退出的更新进程抢文件。
    def _cleanup_update_leftovers():
        try:
            from update.updater import Updater
            removed = Updater().cleanup_leftovers()
            if removed:
                logger.info(f"[更新] 启动清理：移除 {removed} 个旧版本残留目录")
        except Exception as e:
            logger.debug(f"[更新] 启动清理失败：{e}")

    QTimer.singleShot(5000, _cleanup_update_leftovers)

    # 加载瘦金体字体
    font_family = load_custom_font()
    theme_manager = ThemeManager()
    if font_family:
        theme_manager.set_custom_font_family(font_family)
        logger.info(f"加载瘦金体字体成功：{font_family}")
    else:
        theme_manager.set_custom_font_family("SimSun")
        logger.warning("瘦金体字体未找到，使用默认字体 SimSun")

    config_mgr = ConfigManager()
    font_weight = config_mgr.get_font_weight()
    theme_manager.set_font_weight(font_weight)
    logger.info(f"字体粗细：{font_weight}")

    file_utils = FileUtils()
    schedule_manager = ScheduleManager()

    # ----- 初始化网络、管理员认证、电源调度等模块 -----
    try:
        from network.network_manager import NetworkManager
        from network.client_manager import ClientManager
        from admin.admin_auth import AdminAuth
        from core.power_scheduler import PowerScheduler

        logger.debug("[主程序] 开始初始化网络模块")

        class_name = config_mgr.get_class_name()
        if class_name and class_name.strip():
            client_mgr = ClientManager()
            client_mgr.set_class_name(class_name)
            logger.info(f"客户端管理器班级名已设置：{class_name}")
        else:
            logger.warning("[主程序] 班级名为空，客户端管理器使用默认值")

        network_mgr = NetworkManager()
        network_mgr.start()
        logger.info("网络模块已启动")

        # 管理员认证
        admin_auth = AdminAuth()
        logger.info("管理员认证模块已启动")

        # 电源调度
        power_scheduler = PowerScheduler()
        power_scheduler.start()
        logger.info("电源调度模块已启动")

        # 后台日志服务
        try:
            from admin.log_service import LogService
            app._log_service = LogService()
            logger.info("后台日志服务已启动（静默模式）")
        except Exception as e:
            logger.error(f"启动后台日志服务失败：{e}", exc_info=True)

        # 广播监听
        bs, updater = setup_broadcast_listener(app)
        if bs and updater:
            app._broadcast_server = bs
            app._updater = updater

            # 关键修复：静默更新（反馈窗口没开）时也必须退出，否则更新脚本
            # 拿不到文件锁，替换必然失败。
            def on_update_finished(success, message):
                if success:
                    logger.info(f"[更新] {message}，1.5 秒后退出以便替换文件")
                    QTimer.singleShot(1500, app.quit)
                else:
                    logger.warning(f"[更新] 失败：{message}")

            try:
                updater.update_complete.connect(on_update_finished)
            except Exception as e:
                logger.warning(f"[更新] 连接完成信号失败：{e}")

            logger.info("广播监听已启用")
        else:
            pass

        # ----- GitHub 跨网自动更新（与局域网通道并存，互不替代）-----
        try:
            from update.updater import Updater as _Updater
            from update.github_updater import GitHubUpdater

            github_updater = GitHubUpdater(_Updater(), config_mgr)
            github_updater.status.connect(lambda s: logger.info(f"[GitHub] {s}"))
            github_updater.ready.connect(lambda v, m: logger.info(f"[GitHub] {m}（{v}）"))
            github_updater.failed.connect(lambda m: logger.warning(f"[GitHub] {m}"))
            github_updater.start_auto()
            app._github_updater = github_updater
            logger.info("[GitHub] 自动更新调度已启动")
        except Exception as e:
            logger.error(f"[GitHub] 初始化自动更新失败：{e}", exc_info=True)

        # ----- 开机校时：时间不对（如 2022-01-01）会让所有 HTTPS 失败 -----
        def _start_time_sync():
            try:
                from utils.time_sync import (
                    TimeSyncWorker, is_admin, task_exists, install_boot_task,
                )
                worker = TimeSyncWorker(allow_uac=False)

                def _on_time_sync_done(result):
                    logger.info(f"[校时] 结果：{result}")
                    try:
                        cfg = config_mgr.get_github_update()
                        if (cfg.get("auto_time_sync", True) and is_admin()
                                and not task_exists()):
                            r = install_boot_task()
                            logger.info(f"[校时] 注册开机校时任务：{r}")
                            if r.get("ok"):
                                config_mgr.set_github_update(time_sync_task_installed=True)
                    except Exception as e:
                        logger.warning(f"[校时] 注册开机任务失败：{e}")

                worker.done.connect(_on_time_sync_done)
                worker.start()
                app._time_sync_worker = worker
            except Exception as e:
                logger.warning(f"[校时] 启动失败：{e}")

        QTimer.singleShot(3000, _start_time_sync)

        # ----- aboutToQuit 综合清理（带超时保护） -----
        def about_to_quit_cleanup():
            logger.info("程序正在退出，开始清理资源...")

            # 停止管理员认证扫描
            try:
                if 'admin_auth' in locals():
                    admin_auth.stop()
            except Exception as e:
                logger.error(f"停止管理员认证失败：{e}", exc_info=True)

            # 停止电源调度
            try:
                if 'power_scheduler' in locals():
                    power_scheduler.stop()
            except Exception as e:
                logger.error(f"停止电源调度失败：{e}", exc_info=True)

            # 停止网络（已在上面注册，但这里再次确保超时）
            try:
                # 使用信号量等待网络停止，但网络 stop 可能已在之前调用过，此处只做兜底
                pass
            except Exception as e:
                logger.error(f"停止网络失败：{e}", exc_info=True)

            # 停止 GitHub 自动更新调度（正在下载的线程最多等 1.5 秒）
            try:
                if getattr(app, "_github_updater", None):
                    app._github_updater.stop()
            except Exception as e:
                logger.error(f"[GitHub] 停止自动更新失败：{e}", exc_info=True)

            logger.info("清理完成")
        app.aboutToQuit.connect(about_to_quit_cleanup)

        # 连接管理员信号（自动弹出窗口）
        def on_admin_activated():
            try:
                from ui.admin_window import AdminWindow
                if hasattr(app, '_admin_window') and app._admin_window is not None:
                    try:
                        if not app._admin_window.isVisible():
                            app._admin_window = None
                        else:
                            app._admin_window.raise_()
                            app._admin_window.activateWindow()
                            return
                    except RuntimeError:
                        app._admin_window = None

                if not hasattr(app, '_main_window_created') or not app._main_window_created:
                    start_main_window(app)
                    app._main_window_created = True

                admin_win = AdminWindow(None)
                admin_win.showNormal()
                admin_win.raise_()
                admin_win.activateWindow()
                app._admin_window = admin_win

                def on_admin_closed():
                    app._admin_window = None
                    try:
                        if hasattr(app, '_main_window') and app._main_window:
                            app._main_window.raise_()
                            app._main_window.activateWindow()
                            app._main_window.showNormal()
                            logger.info("主窗口已恢复显示")
                    except Exception as e:
                        logger.warning(f"恢复主窗口显示失败：{e}")
                admin_win.window_closed.connect(on_admin_closed)

                logger.info("管理员窗口已自动弹出")
            except Exception as e:
                logger.error(f"自动弹出管理员窗口失败：{e}", exc_info=True)

        def on_admin_deactivated():
            logger.info("管理员模式已退出，管理员窗口将自动关闭")

        admin_auth.admin_activated.connect(on_admin_activated)
        admin_auth.admin_deactivated.connect(on_admin_deactivated)
        logger.debug("[主程序] 已连接管理员认证信号")

        if admin_auth.is_admin_mode:
            logger.debug("[主程序] 启动时已是管理员模式，延迟弹出窗口")
            QTimer.singleShot(500, on_admin_activated)

        app._main_window_created = False

    except Exception as e:
        logger.error(f"初始化模块失败：{e}", exc_info=True)

    # ----- 启动自检更新 -----
    def check_update_on_startup():
        try:
            from update.updater import Updater
            updater = Updater()
            found = updater.check_for_updates_local()
            if found:
                logger.info("[启动自检] 发现本地更新，已启动更新流程")
            else:
                logger.debug("[启动自检] 无本地更新")
        except Exception as e:
            logger.error(f"[启动自检] 检查更新失败：{e}", exc_info=True)

    class_name = config_mgr.get_class_name()
    is_first_run = not class_name or class_name.strip() == ""

    def schedule_update_check():
        if SKIP_AUTO_UPDATE:
            logger.warning("[更新] 本次启动跳过自动更新（上次安装失败，更新脚本要求）")
            return
        QTimer.singleShot(3000, check_update_on_startup)

    try:
        if is_first_run:
            logger.info("[主程序] 首次运行，启动欢迎向导")
            orig_wallpaper = get_current_wallpaper_path()
            if orig_wallpaper:
                config_mgr.set_original_wallpaper(orig_wallpaper)
                logger.info(f"保存原始壁纸：{orig_wallpaper}")

            from ui.welcome_wizard import WelcomeWizard
            wizard = WelcomeWizard()
            wizard.wizard_finished.connect(lambda: start_main_window(app))
            wizard.exec_()

            if not wizard.result():
                logger.info("用户取消配置向导，退出程序")
                sys.exit(0)
            else:
                schedule_update_check()
        else:
            logger.debug("[主程序] 非首次运行，直接启动")
            check_and_set_startup()
            app._main_window_created = True
            start_main_window(app)
            schedule_update_check()
    except Exception as e:
        logger.error("程序运行中发生未捕获异常", exc_info=True)
        QMessageBox.critical(None, "致命错误", f"程序发生错误：{e}\n请查看日志文件。")
        sys.exit(1)

    logger.info("程序进入事件循环")
    sys.exit(app.exec_())


if __name__ == "__main__":
    multiprocessing.freeze_support()
    maybe_run_updater_script()
    main()