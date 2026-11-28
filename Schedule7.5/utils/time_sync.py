"""
utils/time_sync.py - 开机自动校准 Windows 系统时间

为什么需要：
    教室一体机的主板电池没电 / 时间服务没配 NTP 时，开机时间是 2022-01-01。
    这个时间会让所有 HTTPS 请求失败（证书"尚未生效"），
    GitHub 自动更新会直接死在 TLS 握手上。必须先校正时间。

策略（从轻到重，全部失败只记日志，不影响课表主功能）：
    1. 先用明文 HTTP 的 Date 响应头判断偏差（明文不依赖证书，时间错了也能用）；
    2. 偏差 <= 5 分钟且年份正常 → 什么都不做；
    3. 偏差大 → 配 NTP 源（微软优先 + 国内备源）+ 启动 w32time + `w32tm /resync /force`；
    4. 复核：再读一次网络时间，确认真的校正了（w32tm 的退出码不可信）：
       实测 `w32tm /resync /force` 在"没有时间数据"时**也返回 0**；
    5. 没管理员权限时：
       - 启动时**不弹 UAC**（无人值守会卡住），只记日志；
       - 设置里提供「同步系统时间」按钮，点了才走 UAC；
       - 设置里提供「注册开机自动校时」按钮（SYSTEM 计划任务，一次性，最稳）。

实测（2026-11-28，本机）：
    - `time.windows.com` 在本网络 **拿不到时间数据**（UDP 123 大概率被拦）；
    - `ntp.aliyun.com` **可以**（leap=0，源 IP 203.107.6.88）。
    所以默认同时配置两个源，谁通用谁。
"""

import os
import sys
import time
import ctypes
import subprocess
from datetime import datetime
from email.utils import parsedate_to_datetime

from utils.logger import get_logger

logger = get_logger(__name__)

MIN_VALID_YEAR = 2025          # 系统时间早于这一年，基本可以断定没同步
MAX_SKEW_SECONDS = 300         # 偏差超过 5 分钟就认为需要校正
TASK_NAME = "WwxAutoScheduleTimeSync"

# w32tm 的 manualpeerlist：空格分隔，0x9 = 客户端模式 + 单播
PEERS = "time.windows.com,0x9 ntp.aliyun.com,0x9"

# 明文 HTTP 时间源：不依赖 TLS，时间错了也能读 Date 头。
HTTP_TIME_SOURCES = [
    ("www.msftconnecttest.com", "/connecttest.txt"),
    ("www.baidu.com", "/"),
    ("www.qq.com", "/"),
]

_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


# ================= 基础工具 =================
def is_windows() -> bool:
    return sys.platform == "win32"


def is_admin() -> bool:
    if not is_windows():
        return False
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def _run(args, timeout=25):
    """执行命令，返回 (returncode, stdout+stderr)。不弹黑框。"""
    try:
        p = subprocess.run(
            args,
            capture_output=True,
            timeout=timeout,
            creationflags=_CREATE_NO_WINDOW,
        )
        out = (p.stdout or b"") + (p.stderr or b"")
        return p.returncode, out.decode("mbcs", errors="replace")
    except subprocess.TimeoutExpired:
        return -1, "timeout"
    except Exception as e:
        return -2, f"{type(e).__name__}: {e}"


def get_http_time(timeout=4.0):
    """用明文 HTTP 的 Date 头取"现在"的 POSIX 时间戳；全失败返回 (None, "")。"""
    import http.client

    for host, path in HTTP_TIME_SOURCES:
        conn = None
        try:
            conn = http.client.HTTPConnection(host, 80, timeout=timeout)
            conn.request("HEAD", path, headers={"User-Agent": "WwxAutoSchedule-time"})
            resp = conn.getresponse()
            date_header = resp.getheader("Date")
            if not date_header:
                conn.request("GET", path, headers={"User-Agent": "WwxAutoSchedule-time"})
                resp = conn.getresponse()
                date_header = resp.getheader("Date")
            if not date_header:
                continue
            return parsedate_to_datetime(date_header).timestamp(), host
        except Exception as e:
            logger.debug(f"[校时] {host} 取时间失败：{e}")
        finally:
            try:
                if conn is not None:
                    conn.close()
            except Exception:
                pass
    return None, ""


def current_skew(timeout=4.0):
    """
    返回 (偏差秒数, 来源, 网络时间戳)。
    偏差 = 本机时间 - 网络时间；正数表示本机快了。拿不到返回 (None, "", None)。
    """
    net_ts, source = get_http_time(timeout=timeout)
    if net_ts is None:
        return None, "", None
    return time.time() - net_ts, source, net_ts


def time_looks_sane(max_skew=MAX_SKEW_SECONDS) -> bool:
    """年份正确且与网络时间偏差够小。"""
    if datetime.now().year < MIN_VALID_YEAR:
        return False
    skew, _, _ = current_skew()
    return skew is not None and abs(skew) <= max_skew


def _time_service_running() -> bool:
    code, out = _run(["sc", "query", "w32time"])
    return code == 0 and "RUNNING" in out.upper()


def _resync_once() -> tuple:
    """配源 + 起服务 + 强制同步。返回 (是否已执行, detail)。调用方需管理员。"""
    _run(["w32tm", "/config", f"/manualpeerlist:{PEERS}", "/syncfromflags:manual", "/update"])

    if not _time_service_running():
        _run(["sc", "start", "w32time"])
        time.sleep(1.0)

    code, out = _run(["w32tm", "/resync", "/force"], timeout=30)
    # 注意：没有时间数据时 w32tm 也可能返回 0，所以这里只代表"命令跑完了"
    return True, f"w32tm 退出码 {code}（{out.strip()[:160]}）"


def sync_system_time(allow_uac: bool = False) -> dict:
    """
    校正系统时间。返回 dict(ok, reason, skew_before, skew_after, detail)。
    allow_uac=True 时，无管理员权限会弹一次 UAC（只由用户点击触发）。
    """
    result = {"ok": False, "reason": "", "skew_before": None, "skew_after": None, "detail": ""}
    if not is_windows():
        result["reason"] = "not_windows"
        return result

    skew, source, _ = current_skew()
    result["skew_before"] = skew
    if skew is not None and abs(skew) <= MAX_SKEW_SECONDS and datetime.now().year >= MIN_VALID_YEAR:
        result.update(ok=True, reason="already_ok", detail=f"偏差 {skew:.0f}s（来源 {source}）")
        return result

    if is_admin():
        _, detail = _resync_once()
        time.sleep(1.0)
        skew2, _, _ = current_skew()
        result["skew_after"] = skew2
        result["detail"] = detail
        if skew2 is not None and abs(skew2) <= MAX_SKEW_SECONDS:
            result.update(ok=True, reason="synced")
        else:
            result.update(reason="sync_no_effect",
                          detail=detail + "（同步后偏差仍超限，可能 UDP 123 被拦）")
        return result

    if allow_uac:
        ok = _run_elevated_bat(_ensure_sync_bat())
        time.sleep(1.0)
        skew2, _, _ = current_skew()
        result["skew_after"] = skew2
        if ok and skew2 is not None and abs(skew2) <= MAX_SKEW_SECONDS:
            result.update(ok=True, reason="synced", detail="已通过 UAC 校时")
        else:
            result.update(reason="uac_failed", detail="UAC 校时未生效（可能被取消或 NTP 被拦）")
        return result

    result.update(reason="no_admin",
                  detail="需要管理员权限；可在设置里点「同步系统时间」")
    return result


# ================= 批处理与提权 =================
def _data_dir() -> str:
    from utils.file_utils import get_data_path
    return get_data_path()


def _sync_bat_path() -> str:
    return os.path.join(_data_dir(), "time_sync.bat")


def _install_bat_path() -> str:
    return os.path.join(_data_dir(), "install_time_task.bat")


def _ensure_sync_bat() -> str:
    """生成校时批处理（计划任务和 UAC 提权共用，避免引号地狱）。"""
    path = _sync_bat_path()
    content = (
        "@echo off\r\n"
        "rem 由 Wwx 自动课表生成：校准系统时间\r\n"
        f'w32tm /config /manualpeerlist:"{PEERS}" /syncfromflags:manual /update >nul 2>&1\r\n'
        "sc start w32time >nul 2>&1\r\n"
        "timeout /t 12 /nobreak >nul 2>&1\r\n"
        "w32tm /resync /force >nul 2>&1\r\n"
    )
    return _write_bat(path, content)


def _ensure_install_bat() -> str:
    """生成"注册计划任务"的批处理（供 UAC 一次性使用）。"""
    sync_bat = _ensure_sync_bat()
    if not sync_bat:
        return ""
    path = _install_bat_path()
    content = (
        "@echo off\r\n"
        "rem 由 Wwx 自动课表生成：注册登录后自动校时的计划任务\r\n"
        f'schtasks /create /tn "{TASK_NAME}" /tr "\\"{sync_bat}\\"" '
        "/sc onlogon /delay 0000:20 /ru SYSTEM /rl HIGHEST /f\r\n"
    )
    return _write_bat(path, content)


def _write_bat(path: str, content: str) -> str:
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        # 批处理用系统 ANSI 编码最稳（cmd 不认 UTF-8 BOM）
        with open(path, "w", encoding="mbcs", errors="replace") as f:
            f.write(content)
        return path
    except Exception as e:
        logger.error(f"[校时] 生成批处理失败：{e}")
        return ""


def _run_elevated_bat(bat_path: str, timeout=90) -> bool:
    """UAC 提权运行批处理（会弹一次 UAC）。"""
    if not bat_path or not os.path.exists(bat_path):
        return False
    ps = (
        "Start-Process -FilePath '{path}' -Verb RunAs -Wait -WindowStyle Hidden"
        .format(path=bat_path.replace("'", "''"))
    )
    code, out = _run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps],
        timeout=timeout,
    )
    if code != 0:
        logger.warning(f"[校时] UAC 提权失败：{code} {out[:200]}")
        return False
    return True


# ================= 计划任务 =================
def task_exists() -> bool:
    if not is_windows():
        return False
    code, _ = _run(["schtasks", "/query", "/tn", TASK_NAME])
    return code == 0


def install_boot_task() -> dict:
    """
    注册"登录后自动校时"的 SYSTEM 计划任务（一次性）。
    有管理员权限直接注册；没有则 UAC 提权（用户点击触发时才会到这里）。
    """
    result = {"ok": False, "detail": ""}
    if not is_windows():
        result["detail"] = "仅支持 Windows"
        return result

    bat = _ensure_sync_bat()
    if not bat:
        result["detail"] = "批处理生成失败"
        return result

    if is_admin():
        code, out = _run([
            "schtasks", "/create", "/tn", TASK_NAME,
            "/tr", f'"{bat}"',
            "/sc", "onlogon", "/delay", "0000:20",
            "/ru", "SYSTEM", "/rl", "HIGHEST", "/f",
        ], timeout=30)
        if code == 0:
            result.update(ok=True, detail="计划任务已注册（登录后 20 秒以 SYSTEM 校时）")
        else:
            result["detail"] = f"schtasks 退出码 {code}：{out.strip()[:200]}"
        return result

    install_bat = _ensure_install_bat()
    if not install_bat:
        result["detail"] = "批处理生成失败"
        return result
    if _run_elevated_bat(install_bat) and task_exists():
        result.update(ok=True, detail="已通过 UAC 注册计划任务")
    else:
        result["detail"] = "注册失败（UAC 被取消，或被安全软件拦截）"
    return result


def remove_boot_task() -> bool:
    if not is_windows():
        return False
    code, _ = _run(["schtasks", "/delete", "/tn", TASK_NAME, "/f"])
    return code == 0


# ================= 启动入口 =================
def ensure_time_sane(allow_uac: bool = False) -> dict:
    """启动时调用：只在时间明显不对时才动系统；失败不抛异常。"""
    try:
        skew, source, _ = current_skew()
        if skew is None:
            return {"ok": False, "reason": "no_network_time",
                    "detail": "连不上任何时间源（不影响课表，但自动更新可能因证书失败）"}
        if abs(skew) <= MAX_SKEW_SECONDS and datetime.now().year >= MIN_VALID_YEAR:
            logger.info(f"[校时] 时间正常（偏差 {skew:.0f}s，来源 {source}）")
            return {"ok": True, "reason": "already_ok", "skew_before": skew, "skew_after": skew}

        logger.warning(f"[校时] 检测到时间偏差 {skew:.0f}s（来源 {source}），开始校正")
        result = sync_system_time(allow_uac=allow_uac)
        if result.get("ok"):
            logger.info(f"[校时] 校正完成：{result.get('detail')}")
        else:
            logger.warning(f"[校时] 校正失败（{result.get('reason')}）：{result.get('detail')}")
            if result.get("reason") == "no_admin":
                logger.warning(
                    "[校时] 当前不是管理员。可在设置里点「同步系统时间」或"
                    "「注册开机自动校时」，否则系统时间错误会导致 GitHub 更新失败。"
                )
        return result
    except Exception as e:
        logger.error(f"[校时] 异常：{e}", exc_info=True)
        return {"ok": False, "reason": "exception", "detail": str(e)}


# ================= Qt 包装（给 UI 用） =================
try:
    from PyQt5.QtCore import QThread, pyqtSignal

    class TimeSyncWorker(QThread):
        done = pyqtSignal(object)

        def __init__(self, allow_uac: bool = False, parent=None):
            super().__init__(parent)
            self.allow_uac = allow_uac

        def run(self):
            self.done.emit(ensure_time_sane(allow_uac=self.allow_uac))

    class TaskInstallWorker(QThread):
        done = pyqtSignal(object)

        def run(self):
            self.done.emit(install_boot_task())

except Exception:  # pragma: no cover
    TimeSyncWorker = None
    TaskInstallWorker = None
