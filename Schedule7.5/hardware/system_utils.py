"""
硬件与系统交互层：封装 Windows 底层 API 调用。
包含壁纸设置、开机自启、系统空闲时间检测及考试日期推算。
增加日志记录
【7.1 修改】开机自启改用启动文件夹快捷方式（避免注册表被拦截）
"""
import os
import sys
import ctypes
import winreg
from datetime import datetime
from typing import Dict

from utils.logger import get_logger

logger = get_logger(__name__)


def set_wallpaper(image_path: str, style: str = "fill") -> bool:
    """调用 Windows API 设置桌面壁纸。"""
    if not os.path.exists(image_path):
        logger.error(f"图片文件不存在: {image_path}")
        return False

    style_map = {"fill": 10, "fit": 6, "stretch": 2, "tile": 0, "center": 0}
    style_value = style_map.get(style, 10)

    key = None
    try:
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Control Panel\Desktop", 0, winreg.KEY_SET_VALUE)
        winreg.SetValueEx(key, "WallpaperStyle", 0, winreg.REG_SZ, str(style_value))
        winreg.SetValueEx(key, "TileWallpaper", 0, winreg.REG_SZ, "1" if style == "tile" else "0")
        result = ctypes.windll.user32.SystemParametersInfoW(20, 0, image_path, 3)
        if result:
            logger.info(f"壁纸设置成功：{image_path}")
        else:
            logger.error(f"SystemParametersInfoW 返回失败，图片：{image_path}")
        return bool(result)
    except PermissionError:
        logger.error("权限不足，无法修改注册表设置壁纸", exc_info=True)
        return False
    except Exception as e:
        logger.error(f"设置壁纸失败: {e}", exc_info=True)
        return False
    finally:
        if key is not None:
            try:
                winreg.CloseKey(key)
            except Exception:
                pass


def _create_shortcut_pure_ctypes(shortcut_path: str, target_path: str, working_dir: str = "") -> bool:
    """
    使用纯 ctypes + shell32 创建快捷方式（无需 pywin32）
    参考：Windows IShellLink COM 接口
    """
    # 在函数开头添加
    import ctypes
    import sys
    if sys.version_info >= (3, 11):
        # Python 3.11+ 中 ctypes.wintypes 不再包含 HRESULT，直接跳过
        return False

    try:
        # 导入必要的 COM 接口
        from ctypes import POINTER, byref, c_uint, c_wchar_p, c_ulong, Structure, WinError
        from ctypes.wintypes import HRESULT, CLSID, REFCLSID, REFIID

        # 定义 GUID
        CLSID_ShellLink = CLSID("{00021401-0000-0000-C000-000000000046}")
        IID_IShellLinkW = REFIID("{000214F9-0000-0000-C000-000000000046}")
        IID_IPersistFile = REFIID("{0000010B-0000-0000-C000-000000000046}")

        # 定义接口方法
        class IShellLinkW(ctypes.c_void_p):
            pass

        class IPersistFile(ctypes.c_void_p):
            pass

        # 加载 shell32
        shell32 = ctypes.windll.shell32

        # CoInitialize
        ole32 = ctypes.windll.ole32
        ole32.CoInitialize(None)

        try:
            # 创建 ShellLink 对象
            ppv = ctypes.c_void_p()
            hr = shell32.CoCreateInstance(
                byref(CLSID_ShellLink),
                None,
                1,  # CLSCTX_INPROC_SERVER
                byref(IID_IShellLinkW),
                byref(ppv)
            )
            if hr != 0 or not ppv:
                logger.warning(f"[快捷方式] CoCreateInstance 失败，HRESULT={hr}")
                return False

            shell_link = IShellLinkW(ppv.value)

            # 设置目标路径
            shell32.IShellLinkW_SetPath(shell_link, c_wchar_p(target_path))

            # 设置工作目录
            if working_dir:
                shell32.IShellLinkW_SetWorkingDirectory(shell_link, c_wchar_p(working_dir))

            # 获取 IPersistFile 接口
            ppv2 = ctypes.c_void_p()
            hr = shell32.IShellLinkW_QueryInterface(shell_link, byref(IID_IPersistFile), byref(ppv2))
            if hr != 0 or not ppv2:
                logger.warning(f"[快捷方式] QueryInterface 失败，HRESULT={hr}")
                shell32.IShellLinkW_Release(shell_link)
                return False

            persist_file = IPersistFile(ppv2.value)

            # 保存快捷方式
            hr = shell32.IPersistFile_Save(persist_file, c_wchar_p(shortcut_path), 1)  # TRUE
            shell32.IPersistFile_Release(persist_file)
            shell32.IShellLinkW_Release(shell_link)

            if hr == 0:
                logger.info(f"[快捷方式] 创建成功：{shortcut_path}")
                return True
            else:
                logger.warning(f"[快捷方式] 保存失败，HRESULT={hr}")
                return False

        finally:
            ole32.CoUninitialize()

    except Exception as e:
        logger.error(f"[快捷方式] 创建失败：{e}", exc_info=True)
        return False


def _create_shortcut_with_win32com(shortcut_path: str, target_path: str, working_dir: str = "") -> bool:
    """使用 win32com 创建快捷方式（备用方案，需要 pywin32）"""
    try:
        import pythoncom
        from win32com.client import Dispatch

        pythoncom.CoInitialize()
        try:
            shell = Dispatch("WScript.Shell")
            shortcut = shell.CreateShortCut(shortcut_path)
            shortcut.TargetPath = target_path
            shortcut.WorkingDirectory = working_dir or os.path.dirname(target_path)
            shortcut.Save()
            logger.info(f"[快捷方式] win32com 创建成功：{shortcut_path}")
            return True
        finally:
            pythoncom.CoUninitialize()
    except ImportError:
        logger.debug("[快捷方式] pywin32 未安装")
        return False
    except Exception as e:
        logger.error(f"[快捷方式] win32com 创建失败：{e}")
        return False


def set_autostart_shortcut(enable: bool, app_name: str = "WwxAutoSchedule") -> bool:
    """
    通过启动文件夹快捷方式设置开机自启（无需管理员权限，不会被杀毒拦截）
    【7.1 新增】替代原来的注册表方案

    :param enable: True=启用开机自启，False=禁用
    :param app_name: 快捷方式名称（不含 .lnk）
    :return: 是否成功
    """
    startup_folder = os.path.join(
        os.getenv("APPDATA"),
        r"Microsoft\Windows\Start Menu\Programs\Startup"
    )
    shortcut_path = os.path.join(startup_folder, f"{app_name}.lnk")

    if not enable:
        if os.path.exists(shortcut_path):
            try:
                os.remove(shortcut_path)
                logger.info(f"[开机自启] 已删除快捷方式：{shortcut_path}")
                return True
            except Exception as e:
                logger.error(f"[开机自启] 删除快捷方式失败：{e}")
                return False
        logger.debug("[开机自启] 快捷方式不存在，无需删除")
        return True

    # 获取当前程序路径
    if getattr(sys, 'frozen', False):
        exe_path = sys.executable
    else:
        exe_path = os.path.abspath(sys.argv[0])

    working_dir = os.path.dirname(exe_path)

    logger.info(f"[开机自启] 创建快捷方式：目标={exe_path}")

    # 优先使用纯 ctypes 方案（无需额外依赖）
    if _create_shortcut_pure_ctypes(shortcut_path, exe_path, working_dir):
        return True

    # 备用：使用 win32com（如果已安装）
    if _create_shortcut_with_win32com(shortcut_path, exe_path, working_dir):
        return True

    # 如果都失败，尝试注册表方案（作为最终备用）
    logger.warning("[开机自启] 快捷方式创建失败，尝试注册表方案")
    return _set_autostart_registry(enable, app_name, exe_path)


def _set_autostart_registry(enable: bool, app_name: str, exe_path: str) -> bool:
    """注册表方案（备用）"""
    key_path = r"Software\Microsoft\Windows\CurrentVersion\Run"
    key = None
    try:
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_READ | winreg.KEY_WRITE)

        if not enable:
            try:
                winreg.DeleteValue(key, app_name)
                logger.info(f"[开机自启] 已从注册表删除：{app_name}")
                return True
            except FileNotFoundError:
                return True
            except Exception as e:
                logger.error(f"[开机自启] 从注册表删除失败：{e}")
                return False

        try:
            existing_path, _ = winreg.QueryValueEx(key, app_name)
            if existing_path == exe_path:
                logger.debug(f"[开机自启] 注册表已存在且路径一致：{app_name}")
                return True
        except FileNotFoundError:
            pass

        winreg.SetValueEx(key, app_name, 0, winreg.REG_SZ, exe_path)
        logger.info(f"[开机自启] 注册表设置成功：{app_name} -> {exe_path}")
        return True

    except PermissionError:
        logger.error("[开机自启] 权限不足，无法修改注册表")
        return False
    except Exception as e:
        logger.error(f"[开机自启] 注册表操作失败：{e}")
        return False
    finally:
        if key is not None:
            try:
                winreg.CloseKey(key)
            except Exception:
                pass


def check_and_set_startup(app_name: str = "WwxAutoSchedule", exe_path: str = None) -> bool:
    """
    配置开机自启（优先使用启动文件夹快捷方式，备用注册表）
    【7.1 修改】默认使用启动文件夹快捷方式，避免被安全软件拦截

    :param app_name: 应用名称
    :param exe_path: 可执行文件路径（默认自动获取）
    :return: 是否成功
    """
    if exe_path is None:
        if getattr(sys, 'frozen', False):
            exe_path = sys.executable
        else:
            exe_path = os.path.abspath(sys.argv[0])

    return set_autostart_shortcut(True, app_name)


def remove_startup(app_name: str = "WwxAutoSchedule") -> bool:
    """移除开机自启"""
    return set_autostart_shortcut(False, app_name)


def get_idle_seconds() -> float:
    """获取用户闲置秒数（基于 Windows LastInputInfo API）。"""
    class LASTINPUTINFO(ctypes.Structure):
        _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_ulong)]

    info = LASTINPUTINFO()
    info.cbSize = ctypes.sizeof(info)
    try:
        if ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info)):
            millis = ctypes.windll.kernel32.GetTickCount() - info.dwTime
            return millis / 1000.0
    except Exception as e:
        logger.error(f"获取系统空闲时间失败: {e}", exc_info=True)
    return 0.0


def get_default_exam_dates(grade_name: str) -> Dict[str, str]:
    """根据年级字符串推算默认的高考/中考日期。"""
    now = datetime.now()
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


def restart_application():
    """重启当前应用程序（用于切换窗口模式后生效）"""
    python = sys.executable
    script = os.path.abspath(sys.argv[0])
    args = [python, script] + sys.argv[1:]
    logger.info("正在重启程序...")
    subprocess.Popen(args)
    sys.exit(0)


import subprocess  # 放在这里避免循环导入


def get_current_wallpaper_path() -> str:
    """
    获取当前 Windows 桌面壁纸的绝对路径。
    :return: 壁纸文件路径，失败返回空字符串
    """
    try:
        buf = ctypes.create_unicode_buffer(260)
        ctypes.windll.user32.SystemParametersInfoW(0x73, 260, buf, 0)
        path = buf.value
        if path and os.path.exists(path):
            return path
        return ""
    except Exception as e:
        logger.error(f"获取当前壁纸失败: {e}", exc_info=True)
        return ""