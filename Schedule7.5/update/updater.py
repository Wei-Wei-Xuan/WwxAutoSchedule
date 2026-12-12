"""
update/updater.py - 自动升级核心（T4 重写）

旧版在局域网更新上必踩的坑（逐条对应旧代码）：
1. `_is_updating` 只被读、从不置 True → 每 5 秒一条广播就起一个新下载线程，
   多个线程写同一个 .tmp 文件，必然哈希不匹配 / PermissionError。
2. 下载没有断点续传：网差一点就从头再来，200MB 的包在学校网络里几乎不可能一次过。
3. 下载前不检查服务端是否真的在提供服务，失败后立刻置灰，等下一条广播再撞。
4. 打包环境下 `subprocess.Popen([sys.executable, script])` 里的 sys.executable 是
   main.exe，不是 python.exe —— 更新脚本根本不会被执行。
5. 更新脚本只 `sleep(2)` 就开始替换文件；主程序没退出（静默更新时没人 quit）
   → exe/dll 被占用 → 重命名失败 → 回滚 → 表现为"更新失败"。

新版对应修复：
1. `_begin_update()` 原子占位 + `.inflight` 标记 + 失败版本 120s 冷却；
2. `.part` + `Range/If-Range` 断点续传，3 次退避重试，最终 SHA-256 强校验；
3. 下载前用 `Range: bytes=0-0` 探测（兼容旧版文件服务），顺便拿总大小；
4. 打包环境改用 `main.exe --run-updater <script>`（见 main.py 的入口分支）；
5. 更新脚本用 `OpenProcess+WaitForSingleObject` **等父进程真正退出**（上限 90s），
   并区分"原子替换成功"与"失败回滚"，失败时不再做破坏性覆盖。

版本号不再"下载成功就改"：由更新脚本写 `update/applied.json`，
新版本启动时 `apply_pending_version()` 读回，避免"更新失败但版本号已变"导致不再重试。
"""

import hashlib
import json
import os
import shutil
import string
import subprocess
import sys
import threading
import time
import zipfile
from datetime import datetime
from typing import Optional

from PyQt5.QtCore import QObject, pyqtSignal, QThread

from utils.file_utils import FileUtils
from utils.logger import get_logger
from utils.version_utils import (
    parse_version,  # noqa: F401  （对外仍从 update.updater 导出，兼容旧调用）
    is_version_greater,  # noqa: F401
    is_version_greater_or_equal,
)

logger = get_logger(__name__)

# 对外仍然保持 `from update.updater import parse_version` 可用（旧调用/测试在用）
__all__ = [
    "Updater",
    "UpdateWorker",
    "parse_version",
    "is_version_greater",
    "is_version_greater_or_equal",
]

# ---- 下载参数 ----
CHUNK_SIZE = 256 * 1024
CONNECT_TIMEOUT = 5
READ_TIMEOUT = 60
MAX_DOWNLOAD_ATTEMPTS = 3
MIN_FREE_SPACE = 200 * 1024 * 1024
RETRY_COOLDOWN_SECONDS = 120      # 同一版本失败后，多久内不再重试
PARENT_WAIT_SECONDS = 90          # 更新脚本等待主程序退出的上限
# 同一版本最多自动尝试安装几次。安装失败时更新脚本会重启旧版本，
# 旧版本启动后又看到同一个 meta.json 就会再试 —— 没有上限就是"重启→再装"死循环。
MAX_INSTALL_ATTEMPTS = 2


class _HashMismatch(Exception):
    pass


class _DownloadCancelled(Exception):
    pass


class _RangeNotSatisfiable(Exception):
    pass


def _human_size(num: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if num < 1024 or unit == "GB":
            return f"{num:.1f}{unit}"
        num /= 1024
    return f"{num:.1f}GB"


class UpdateWorker(QThread):
    progress = pyqtSignal(int, int)
    status = pyqtSignal(str)
    complete = pyqtSignal(bool, str)

    def __init__(self, version, zip_url, sha256, updater_instance, expected_size: int = 0,
                 alt_urls=None):
        super().__init__()
        self.version = version
        self.zip_url = zip_url
        self.sha256 = sha256
        self.updater = updater_instance
        self.expected_size = int(expected_size or 0)
        self.alt_urls = list(alt_urls or [])
        self._cancel = False

    def cancel(self):
        self._cancel = True

    def run(self):
        try:
            self.updater._do_update(self.version, self.zip_url, self.sha256, self,
                                    expected_size=self.expected_size, alt_urls=self.alt_urls)
        except Exception as e:
            logger.critical(f"更新线程崩溃：{e}", exc_info=True)
            self.complete.emit(False, f"更新线程异常：{e}")


class Updater(QObject):
    _instance = None

    update_progress = pyqtSignal(int, int)
    update_status = pyqtSignal(str)
    update_complete = pyqtSignal(bool, str)

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._initialized = False
        return cls._instance

    def __init__(self):
        if getattr(self, "_initialized", False):
            return
        super().__init__()
        self._initialized = True

        self._is_updating = False
        self._update_lock = threading.Lock()
        self._worker: Optional[UpdateWorker] = None
        self._current_version: Optional[str] = None
        self._last_fail_version: Optional[str] = None
        self._last_fail_at = 0.0

        data_dir = FileUtils().get_data_path()
        self.UPDATE_DIR = os.path.join(data_dir, "update")
        self.DOWNLOAD_DIR = os.path.join(self.UPDATE_DIR, "download")
        self.BACKUP_DIR = os.path.join(self.UPDATE_DIR, "backup")
        self._inflight_path = os.path.join(self.UPDATE_DIR, ".inflight")
        self._applied_path = os.path.join(self.UPDATE_DIR, "applied.json")
        self._attempts_path = os.path.join(self.UPDATE_DIR, "install_attempts.json")

        os.makedirs(self.DOWNLOAD_DIR, exist_ok=True)
        os.makedirs(self.BACKUP_DIR, exist_ok=True)

        self._config_mgr = None
        logger.info("更新器初始化完成（T4：断点续传 / 并发去重 / 等父进程退出）")

    # ================= 配置 =================
    def _get_config_mgr(self):
        if self._config_mgr is None:
            from core.config_manager import ConfigManager
            self._config_mgr = ConfigManager()
        return self._config_mgr

    # ================= 并发占位 =================
    def _begin_update(self, version: str) -> bool:
        with self._update_lock:
            if self._is_updating:
                logger.info(f"[更新] 已有更新在进行（{self._current_version}），忽略 {version}")
                return False
            if (self._last_fail_version == version and
                    time.time() - self._last_fail_at < RETRY_COOLDOWN_SECONDS):
                logger.info(f"[更新] {version} 刚失败过，{RETRY_COOLDOWN_SECONDS}s 内不重试")
                return False
            self._is_updating = True
            self._current_version = version
        self._write_inflight(version)
        return True

    def _end_update(self, success: bool):
        with self._update_lock:
            version = self._current_version
            self._is_updating = False
            self._current_version = None
            if not success and version:
                self._last_fail_version = version
                self._last_fail_at = time.time()
        try:
            if os.path.exists(self._inflight_path):
                os.remove(self._inflight_path)
        except Exception:
            pass

    def _write_inflight(self, version: str):
        try:
            with open(self._inflight_path, "w", encoding="utf-8") as f:
                json.dump({"pid": os.getpid(), "version": version,
                           "ts": datetime.now().strftime("%Y-%m-%d %H:%M:%S")},
                          f, ensure_ascii=False)
        except Exception as e:
            logger.debug(f"[更新] 写 .inflight 失败：{e}")

    def is_updating(self) -> bool:
        return self._is_updating

    # ================= 安装尝试次数 / 安装目录可写性 =================
    def _read_attempts(self) -> dict:
        try:
            with open(self._attempts_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def _attempt_count(self, version: str) -> int:
        data = self._read_attempts()
        if str(data.get("version") or "") != str(version):
            return 0
        try:
            return int(data.get("count") or 0)
        except (TypeError, ValueError):
            return 0

    def _bump_attempts(self, version: str) -> int:
        count = self._attempt_count(version) + 1
        data = {
            "version": str(version),
            "count": count,
            "last": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }
        try:
            with open(self._attempts_path, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
        except Exception as e:
            logger.warning(f"[更新] 记录安装尝试次数失败：{e}")
        return count

    def _clear_attempts(self):
        try:
            if os.path.exists(self._attempts_path):
                os.remove(self._attempts_path)
        except Exception as e:
            logger.debug(f"[更新] 清除安装尝试次数失败：{e}")

    def install_dir_writable(self) -> bool:
        """
        自动更新要"重命名整个程序目录 + 拷入新版本"，因此父目录和程序目录都必须可写。
        Program Files 下的非提权进程两者都没有权限 —— 这是旧版无限重启的根因。
        """
        try:
            exe_dir = self._get_exe_dir().rstrip("\\/")
            parent = os.path.dirname(exe_dir)
            for where in (parent, exe_dir):
                if not where or not os.path.isdir(where):
                    return False
                probe = os.path.join(where, f".wwx_probe_{os.getpid()}_{int(time.time())}")
                os.makedirs(probe)
                os.rmdir(probe)
            return True
        except Exception as e:
            logger.warning(f"[更新] 程序目录不可写：{e}")
            return False

    def _quarantine_package(self, zip_path: str, meta_path: str, version: str, reason: str):
        """连续失败后把包改名留档并删掉 meta.json，避免每次启动都再试一遍。"""
        try:
            stamp = datetime.now().strftime("%Y%m%d%H%M%S")
            failed_path = f"{zip_path}.failed_{stamp}"
            os.replace(zip_path, failed_path)
            logger.error(f"[更新] {version} 自动安装已暂停（{reason}）；更新包已改名：{failed_path}")
        except Exception as e:
            logger.error(f"[更新] 隔离更新包失败：{e}")
        try:
            if os.path.exists(meta_path):
                os.remove(meta_path)
        except Exception:
            pass
        self._clear_attempts()
        # 让 GitHub 通道也别再反复下同一个坏版本
        try:
            self._get_config_mgr().set_github_update(skipped_version=str(version))
        except Exception as e:
            logger.debug(f"[更新] 记录跳过的版本失败：{e}")

    def consume_failure_notice(self) -> Optional[dict]:
        """取走更新脚本写的 last_failure.json（用于启动后提示用户）。"""
        path = os.path.join(self.UPDATE_DIR, "last_failure.json")
        if not os.path.exists(path):
            return None
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            os.remove(path)
            return data if isinstance(data, dict) else None
        except Exception as e:
            logger.debug(f"[更新] 读取失败提示失败：{e}")
            return None

    def _notify_install_problem(self, message: str):
        logger.error(f"[更新] {message}")
        try:
            self.update_status.emit(message)
        except Exception:
            pass
        try:
            # 主程序在跑就直接弹托盘气泡，不打断上课
            from PyQt5.QtWidgets import QApplication
            app = QApplication.instance()
            window = getattr(app, "_main_window", None) if app else None
            tray = getattr(window, "tray_icon", None) if window else None
            if tray is not None:
                from PyQt5.QtWidgets import QSystemTrayIcon
                tray.showMessage("自动更新未完成", message, QSystemTrayIcon.Warning, 10000)
        except Exception:
            pass


    # ================= 入口：收到广播 =================
    def on_update_available(self, msg):
        content = msg.content
        if not isinstance(content, dict):
            return

        version = str(content.get("update_version") or "").strip()
        server_ip = content.get("server_ip")
        zip_name = content.get("update_zip_name")
        sha256 = str(content.get("update_sha256") or "").strip().lower()
        port = int(content.get("server_port") or 12347)

        if not all([version, server_ip, zip_name, sha256]):
            self.update_status.emit("更新通知信息不完整，缺少必要字段")
            logger.warning(f"更新通知信息不完整：{content}")
            return

        local_version = self._get_config_mgr().get_app_version()
        if is_version_greater_or_equal(local_version, version):
            logger.debug(f"本地版本 {local_version} 不低于远程版本 {version}，跳过")
            return

        if not self._begin_update(version):
            return

        zip_url = content.get("update_file_url") or f"http://{server_ip}:{port}/{zip_name}"
        alt_urls = []
        for ip in (content.get("server_ips") or []):
            candidate = f"http://{ip}:{port}/{zip_name}"
            if candidate != zip_url:
                alt_urls.append(candidate)
        logger.info(f"[更新] 发现新版本 {version}（本地 {local_version}），源：{zip_url}")
        self.update_status.emit(f"发现新版本 {version}，正在连接更新服务器…")

        self._worker = UpdateWorker(version, zip_url, sha256, self,
                                    expected_size=int(content.get("update_size") or 0),
                                    alt_urls=alt_urls)
        self._worker.progress.connect(self.update_progress)
        self._worker.status.connect(self.update_status)
        self._worker.complete.connect(self._on_worker_complete)
        self._worker.start()

    # ================= 入口：启动自检 =================
    def check_for_updates_local(self) -> bool:
        """检查本机是否已有下载好的更新包（管理员自己发布后重启的场景）"""
        meta_path = os.path.join(self.UPDATE_DIR, "meta.json")
        if not os.path.exists(meta_path):
            return False

        try:
            with open(meta_path, "r", encoding="utf-8") as f:
                meta = json.load(f)

            version = meta.get("version")
            sha256_expected = meta.get("sha256")
            zip_name = meta.get("zip_name")
            if not all([version, sha256_expected, zip_name]):
                logger.warning("[启动自检] meta.json 不完整，删除残留")
                os.remove(meta_path)
                return False

            zip_path = os.path.join(self.UPDATE_DIR, zip_name)
            if not os.path.exists(zip_path):
                logger.warning(f"[启动自检] 本地 ZIP 不存在：{zip_path}，删除 meta.json")
                os.remove(meta_path)
                return False

            local_version = self._get_config_mgr().get_app_version()
            if is_version_greater_or_equal(local_version, version):
                logger.info(f"[启动自检] 本地版本 {local_version} 不低于 {version}，清理残留")
                self._force_delete_file(zip_path)
                os.remove(meta_path)
                return False

            logger.info(f"[启动自检] 验证本地 ZIP：{zip_name}")
            if self._calculate_file_sha256(zip_path) != str(sha256_expected).lower():
                logger.warning("[启动自检] ZIP 哈希不匹配，删除损坏文件")
                self._force_delete_file(zip_path)
                os.remove(meta_path)
                return False

            attempts = self._attempt_count(version)
            if attempts >= MAX_INSTALL_ATTEMPTS:
                self._quarantine_package(
                    zip_path, meta_path, version, f"已连续失败 {attempts} 次"
                )
                self._notify_install_problem(
                    f"自动更新 {version} 连续失败 {attempts} 次，已暂停自动安装。"
                    "请运行新版本安装包手动升级。"
                )
                return False

            if not self.install_dir_writable():
                attempts = self._bump_attempts(version)
                message = (
                    "自动更新无法写入程序目录（程序可能装在 Program Files 等受保护位置）。"
                    "请运行新版安装包重新安装一次；8.0 起安装器会把程序放到可自动更新的位置。"
                )
                self._notify_install_problem(message)
                if attempts >= MAX_INSTALL_ATTEMPTS:
                    self._quarantine_package(zip_path, meta_path, version, "程序目录不可写")
                return False

            if not self._begin_update(version):
                return False
            self._bump_attempts(version)

            logger.info(f"[启动自检] 发现待应用更新 {version}，开始安装")
            self.update_status.emit(f"发现待应用更新 {version}，正在安装…")
            self._worker = UpdateWorker(version, None, sha256_expected, self)
            self._worker.progress.connect(self.update_progress)
            self._worker.status.connect(self.update_status)
            self._worker.complete.connect(self._on_worker_complete)
            self._worker.start()
            return True

        except json.JSONDecodeError as e:
            logger.warning(f"[启动自检] meta.json 解析失败：{e}，删除残留")
            try:
                os.remove(meta_path)
            except Exception:
                pass
            return False
        except Exception as e:
            logger.error(f"[启动自检] 检查失败：{e}", exc_info=True)
            return False

    def apply_pending_version(self) -> Optional[str]:
        """
        新版本首次启动时调用：读回更新脚本写的 applied.json，更新 app_version。
        返回应用到的版本号（没有则 None）。
        """
        if not os.path.exists(self._applied_path):
            return None
        try:
            with open(self._applied_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            version = str(data.get("version") or "").strip()
            if version:
                ok = self._get_config_mgr().set_app_version(version)
                logger.info(f"[更新] 已确认新版本生效：{version}（{data.get('ts', '')}）")
                if ok:
                    # 关键：新版本一旦确认生效，必须把 meta.json / 更新包 / 尝试次数
                    # 全部清掉。否则下次启动的"启动自检"还会把同一个包装一遍，
                    # 表现就是"打开→替换→再打开"永远停不下来。
                    self.mark_update_processed()
                    self._clear_attempts()
            os.remove(self._applied_path)
            return version or None
        except Exception as e:
            logger.warning(f"[更新] 读取 applied.json 失败：{e}")
            return None

    def _on_worker_complete(self, success, message):
        self._end_update(bool(success))
        self.update_complete.emit(success, message)
        self._worker = None

    def mark_update_processed(self):
        try:
            meta_path = os.path.join(self.UPDATE_DIR, "meta.json")
            if os.path.exists(meta_path):
                os.remove(meta_path)
            for name in os.listdir(self.UPDATE_DIR):
                if name.startswith("update_v") and name.endswith(".zip"):
                    self._force_delete_file(os.path.join(self.UPDATE_DIR, name))
        except Exception as e:
            logger.warning(f"[启动自检] 清理残留失败：{e}")

    # ================= GitHub 通道共用 =================
    def write_update_meta(self, version: str, zip_name: str, sha256: str,
                          size: int, source: str = "github") -> bool:
        """
        下载完成后写 meta.json。
        之后**下次启动**时 check_for_updates_local() 会据此安装——
        这就是 download_only 模式的落地点：不在上课时重启，下次开机自动装。
        """
        meta = {
            "version": version,
            "zip_name": zip_name,
            "sha256": str(sha256).lower(),
            "size": int(size or 0),
            "source": source,
            "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }
        meta_path = os.path.join(self.UPDATE_DIR, "meta.json")
        meta_tmp = meta_path + ".tmp"
        try:
            with open(meta_tmp, "w", encoding="utf-8") as f:
                json.dump(meta, f, ensure_ascii=False, indent=2)
                f.flush()
                os.fsync(f.fileno())
            os.replace(meta_tmp, meta_path)
            logger.info(f"[更新] 已写待安装标记：{meta_path}（版本 {version}）")
            return True
        except Exception as e:
            logger.error(f"[更新] 写 meta.json 失败：{e}", exc_info=True)
            return False

    def install_local_package(self, version: str, sha256: str, worker):
        """
        GitHub 通道下载完成后，复用现有安装流程（解压/备份/原子替换/重启）。
        worker 需要提供 progress / status / complete 三个信号和 _cancel 属性。
        """
        self._do_update(version, None, sha256, worker)

    # ================= 主流程（工作线程） =================
    def _do_update(self, version: str, zip_url: Optional[str], sha256: str, worker,
                   expected_size: int = 0, alt_urls=None):
        try:
            # 先确认装得进去，再决定下不下载。Program Files 下的非提权进程
            # 既不能重命名安装目录也不能写父目录，硬装只会重启后继续失败。
            if not self.install_dir_writable():
                worker.complete.emit(
                    False,
                    "程序目录不可写，无法自动安装更新；请运行新版安装包重新安装一次",
                )
                return

            zip_path = os.path.join(self.UPDATE_DIR, f"update_v{version}.zip")

            if zip_url:
                self._check_disk_space(expected_size)

                worker.status.emit("正在检查更新服务器…")
                candidates = [zip_url] + [u for u in (alt_urls or []) if u != zip_url]
                ready_url, total = self._pick_server(candidates)
                if not ready_url:
                    worker.complete.emit(False, "更新服务器暂不可达，稍后会自动重试")
                    return
                zip_url = ready_url
                if total and not expected_size:
                    expected_size = total
                if expected_size:
                    self._check_disk_space(expected_size)

                worker.status.emit(f"正在下载更新包（{_human_size(expected_size) if expected_size else '大小未知'}）…")
                logger.info(f"[更新] 开始下载：{zip_url} → {zip_path}")
                if not self._download_with_resume(zip_url, sha256, zip_path, worker):
                    worker.complete.emit(False, "下载失败，已保留断点，稍后重试")
                    return
                logger.info(f"[更新] 下载完成：{zip_path}")
            else:
                if not os.path.exists(zip_path):
                    worker.complete.emit(False, "本地更新包不存在")
                    return
                logger.info(f"[更新] 使用本地 ZIP：{zip_path}")

            worker.status.emit("正在解压更新包…")
            extract_dir = os.path.join(self.DOWNLOAD_DIR, "new_version")
            if not self._extract_zip(zip_path, extract_dir, worker):
                worker.complete.emit(False, "解压失败，请检查磁盘空间或更新包完整性")
                return
            logger.info(f"[更新] 解压完成：{extract_dir}")

            worker.status.emit("正在备份当前版本…")
            if not self._backup_current_version():
                logger.warning("[更新] 备份失败，继续（原子替换仍可回滚）")

            worker.status.emit("正在安装更新，程序即将重启…")
            if self.apply_update(worker, extract_dir, version):
                worker.complete.emit(True, "更新已安装，程序即将重启")
            else:
                worker.complete.emit(False, "启动更新程序失败，请检查杀毒软件拦截")

        except _HashMismatch as e:
            logger.error(f"[更新] 哈希校验失败：{e}")
            worker.complete.emit(False, "更新包校验失败（文件损坏），已清理，请重试")
        except Exception as e:
            logger.error(f"[更新] 流程异常：{e}", exc_info=True)
            worker.complete.emit(False, f"更新异常：{e}")

    # ---------- 磁盘 ----------
    def get_free_space(self) -> int:
        """返回更新目录所在磁盘的剩余空间（字节）；取不到返回 0。"""
        try:
            return shutil.disk_usage(self.UPDATE_DIR).free
        except Exception:
            return 0

    def _check_disk_space(self, payload_size: int):
        if payload_size <= 0:
            return
        try:
            free = shutil.disk_usage(self.UPDATE_DIR).free
        except Exception:
            return
        need = int(payload_size * 1.3) + MIN_FREE_SPACE
        if free < need:
            raise OSError(
                f"磁盘空间不足：需要约 {_human_size(need)}，剩余 {_human_size(free)}"
            )

    # ---------- 服务端探测 ----------
    def _pick_server(self, urls):
        """
        多网卡场景：管理员可能同时有有线/无线地址，客户端逐个探测，
        用第一个真的能下载的地址。返回 (url, total_size)，全失败返回 (None, 0)。
        """
        seen = set()
        for url in urls:
            if not url or url in seen:
                continue
            seen.add(url)
            ready, total = self._probe_server(url)
            if ready:
                if url != urls[0]:
                    logger.info(f"[更新] 主地址不可达，改用备用地址：{url}")
                return url, total
        return None, 0

    def _probe_server(self, url: str):
        """
        用 `Range: bytes=0-0` 探测：兼容旧版文件服务（只实现 do_GET），
        同时验证"文件真的存在"（404 就不算就绪）。
        返回 (ready, total_size)
        """
        import requests
        last_error = None
        for attempt in range(4):
            try:
                with requests.get(url, headers={"Range": "bytes=0-0"},
                                  stream=True, timeout=(3, 8)) as resp:
                    if resp.status_code in (200, 206):
                        total = 0
                        content_range = resp.headers.get("Content-Range", "")
                        if "/" in content_range:
                            try:
                                total = int(content_range.rsplit("/", 1)[1])
                            except ValueError:
                                total = 0
                        if not total:
                            total = int(resp.headers.get("Content-Length", "0") or 0)
                        logger.info(f"[更新] 服务器就绪，包大小 {total} 字节")
                        return True, total
                    if resp.status_code == 404:
                        logger.error("[更新] 服务器上没有这个文件（404），等待下次广播")
                        return False, 0
                    last_error = f"HTTP {resp.status_code}"
            except Exception as e:
                last_error = str(e)
            time.sleep(0.5 * (2 ** attempt))
        logger.warning(f"[更新] 服务器探测失败：{last_error}")
        return False, 0

    # ---------- 下载 ----------
    def _download_with_resume(self, url: str, expected_sha256: str, save_path: str, worker) -> bool:
        part_path = save_path + ".part"
        expected_sha256 = (expected_sha256 or "").lower()

        for attempt in range(1, MAX_DOWNLOAD_ATTEMPTS + 1):
            if worker._cancel:
                logger.warning("[下载] 用户取消，清理断点")
                self._force_delete_file(part_path)
                return False
            try:
                self._download_once(url, expected_sha256, save_path, part_path, worker)
                return True
            except _DownloadCancelled:
                logger.warning("[下载] 用户取消，清理断点")
                self._force_delete_file(part_path)
                return False
            except _HashMismatch as e:
                logger.error(f"[下载] 第 {attempt} 次校验失败：{e}")
                self._force_delete_file(part_path)
                if attempt < MAX_DOWNLOAD_ATTEMPTS:
                    time.sleep(2.0)
            except _RangeNotSatisfiable:
                logger.warning("[下载] 断点越界（服务器上的文件变小了？），从头下载")
                self._force_delete_file(part_path)
            except Exception as e:
                logger.error(f"[下载] 第 {attempt} 次失败：{e}")
                if attempt < MAX_DOWNLOAD_ATTEMPTS:
                    delay = 3.0 * attempt
                    worker.status.emit(f"下载中断，{delay:.0f} 秒后继续（断点保留）…")
                    time.sleep(delay)

        return False

    def _download_once(self, url, expected_sha256, save_path, part_path, worker):
        import requests

        offset = os.path.getsize(part_path) if os.path.exists(part_path) else 0

        if offset > 0:
            logger.info(f"[下载] 发现断点 {offset} 字节，尝试续传")
            hasher = hashlib.sha256()
            with open(part_path, "rb") as f:
                for chunk in iter(lambda: f.read(CHUNK_SIZE), b""):
                    hasher.update(chunk)
        else:
            hasher = hashlib.sha256()

        headers = {}
        if offset > 0:
            headers["Range"] = f"bytes={offset}-"

        with requests.get(url, headers=headers, stream=True,
                          timeout=(CONNECT_TIMEOUT, READ_TIMEOUT)) as resp:
            if resp.status_code == 416 and offset > 0:
                raise _RangeNotSatisfiable()

            if resp.status_code not in (200, 206):
                raise IOError(f"HTTP {resp.status_code}")

            if resp.status_code == 200 and offset > 0:
                logger.warning("[下载] 服务器不支持 Range，丢弃断点，从头下载")
                offset = 0
                hasher = hashlib.sha256()

            total = int(resp.headers.get("Content-Length", "0") or 0)
            if resp.status_code == 206:
                content_range = resp.headers.get("Content-Range", "")
                if "/" in content_range:
                    try:
                        total = int(content_range.rsplit("/", 1)[1])
                    except ValueError:
                        pass
                elif offset:
                    total += offset
            else:
                total = total or 0

            downloaded = offset
            mode = "ab" if offset else "wb"
            with open(part_path, mode) as f:
                for chunk in resp.iter_content(chunk_size=CHUNK_SIZE):
                    if worker._cancel:
                        logger.warning("[下载] 用户取消")
                        raise _DownloadCancelled("cancelled")
                    if not chunk:
                        continue
                    f.write(chunk)
                    hasher.update(chunk)
                    downloaded += len(chunk)
                    if total > 0:
                        worker.progress.emit(downloaded, total)
                f.flush()
                os.fsync(f.fileno())

        actual = hasher.hexdigest()
        if expected_sha256 and actual != expected_sha256:
            raise _HashMismatch(f"期望 {expected_sha256[:16]}…，实际 {actual[:16]}…")

        if os.path.exists(save_path):
            self._force_delete_file(save_path)
        os.replace(part_path, save_path)
        logger.info(f"[下载] 完成并校验通过：{save_path}（{_human_size(os.path.getsize(save_path))}）")

    def _download_full_zip(self, url: str, expected_sha256: str, save_path: str, worker) -> bool:
        """兼容旧接口名"""
        return self._download_with_resume(url, expected_sha256, save_path, worker)

    # ---------- 清理 ----------
    def _force_delete_file(self, path: str, max_retries: int = 3):
        if not path:
            return
        for attempt in range(max_retries):
            try:
                if os.path.exists(path):
                    os.remove(path)
                return
            except PermissionError as e:
                logger.warning(f"[清理] 删除失败 ({attempt + 1}/{max_retries})：{e}")
                time.sleep(0.5 * (attempt + 1))
            except Exception as e:
                logger.warning(f"[清理] 删除异常：{e}")
                time.sleep(0.5)
        logger.error(f"[清理] 最终删除失败：{path}")

    def _cleanup_zip(self, zip_path: str):
        self._force_delete_file(zip_path)

    def _calculate_file_sha256(self, file_path: str) -> str:
        sha256 = hashlib.sha256()
        with open(file_path, "rb") as f:
            for chunk in iter(lambda: f.read(CHUNK_SIZE), b""):
                sha256.update(chunk)
        return sha256.hexdigest()

    # ---------- 解压 ----------
    def _extract_zip(self, zip_path: str, dest_dir: str, worker) -> bool:
        try:
            if os.path.exists(dest_dir):
                shutil.rmtree(dest_dir, ignore_errors=True)
            os.makedirs(dest_dir, exist_ok=True)

            with zipfile.ZipFile(zip_path, "r") as zf:
                members = [m for m in zf.infolist() if not m.is_dir()]
                total = len(members)
                dest_abs = os.path.abspath(dest_dir)
                for idx, info in enumerate(members):
                    if worker._cancel:
                        logger.warning("[解压] 用户取消")
                        shutil.rmtree(dest_dir, ignore_errors=True)
                        return False
                    # 路径统一用 /，再防 zip-slip：解压后逃出目标目录的条目直接拒绝
                    info.filename = info.filename.replace("\\", "/")
                    target = os.path.abspath(os.path.join(dest_dir, info.filename))
                    if not (target == dest_abs or target.lower().startswith(dest_abs.lower() + os.sep)):
                        logger.error(f"[解压] 非法路径，拒绝：{info.filename}")
                        shutil.rmtree(dest_dir, ignore_errors=True)
                        return False
                    zf.extract(info, dest_dir)
                    if total:
                        worker.progress.emit(idx + 1, total)

            if not self._normalize_extract_dir(dest_dir):
                logger.error(f"[解压] 未找到 main.exe：{dest_dir}")
                shutil.rmtree(dest_dir, ignore_errors=True)
                return False

            logger.info(f"[解压] 成功，文件数 {total}，根目录 {dest_dir}")
            return True

        except zipfile.BadZipFile:
            logger.error("[解压] ZIP 文件损坏")
            self._cleanup_zip(zip_path)
            shutil.rmtree(dest_dir, ignore_errors=True)
            return False
        except Exception as e:
            logger.error(f"[解压] 失败：{e}", exc_info=True)
            shutil.rmtree(dest_dir, ignore_errors=True)
            return False

    def _normalize_extract_dir(self, dest_dir: str) -> bool:
        """兼容"ZIP 里多套了一层文件夹"的常见情况（更新包里恒为 main.exe）"""
        main_name = "main.exe"
        if os.path.isfile(os.path.join(dest_dir, main_name)):
            return True
        try:
            entries = os.listdir(dest_dir)
        except OSError:
            return False
        if len(entries) != 1:
            return False
        inner = os.path.join(dest_dir, entries[0])
        if not (os.path.isdir(inner) and os.path.isfile(os.path.join(inner, main_name))):
            return False
        logger.info(f"[解压] 检测到多套一层目录 {entries[0]}，自动展平")
        for name in os.listdir(inner):
            os.replace(os.path.join(inner, name), os.path.join(dest_dir, name))
        try:
            os.rmdir(inner)
        except OSError:
            pass
        return True

    # ---------- 残留清理 ----------
    def cleanup_leftovers(self) -> int:
        """
        更新后旧版本目录/<name>_new 会留在程序目录旁边（更新进程当时还在运行，删不掉）。
        新版本启动几秒后调用这里清理，避免占磁盘、也避免下次替换时目录冲突。
        """
        exe_dir = self._get_exe_dir().rstrip("\\/")
        if not exe_dir:
            return 0
        parent = os.path.dirname(exe_dir)
        base = os.path.basename(exe_dir)
        if not parent or not base or not os.path.isdir(parent):
            return 0

        removed = 0
        for name in os.listdir(parent):
            if name == base:
                continue
            if not (name.startswith(base + "_old") or name == base + "_new"):
                continue
            path = os.path.join(parent, name)
            if not os.path.isdir(path):
                continue
            try:
                shutil.rmtree(path)
                removed += 1
                logger.info(f"[更新] 已清理残留目录：{path}")
            except Exception as e:
                logger.debug(f"[更新] 残留目录暂未清理（可能仍被占用）：{path}：{e}")
        return removed

    # ---------- 备份 ----------
    def _backup_current_version(self) -> bool:
        exe_dir = self._get_exe_dir()
        if not exe_dir:
            return False
        try:
            free = shutil.disk_usage(exe_dir).free
            if free < MIN_FREE_SPACE:
                logger.error(f"[备份] 磁盘剩余空间不足 {_human_size(free)}，跳过备份")
                return False
        except Exception:
            pass

        try:
            backup_dirs = [d for d in os.listdir(self.BACKUP_DIR)
                           if os.path.isdir(os.path.join(self.BACKUP_DIR, d))]
            backup_dirs.sort(key=lambda d: os.path.getmtime(os.path.join(self.BACKUP_DIR, d)))
            while len(backup_dirs) > 2:
                old = backup_dirs.pop(0)
                shutil.rmtree(os.path.join(self.BACKUP_DIR, old), ignore_errors=True)
                logger.info(f"[备份] 删除旧备份：{old}")
        except Exception as e:
            logger.warning(f"[备份] 清理旧备份失败：{e}")

        try:
            new_backup = os.path.join(self.BACKUP_DIR, datetime.now().strftime("%Y%m%d_%H%M%S"))
            shutil.copytree(exe_dir, new_backup,
                            ignore=shutil.ignore_patterns("logs", "*.log", "messages.db",
                                                          "wallpaper_cache"))
            logger.info(f"[备份] 已备份到：{new_backup}")
            return True
        except Exception as e:
            logger.error(f"[备份] 失败：{e}")
            return False

    # ---------- 启动更新子进程 ----------
    def apply_update(self, worker, new_version_dir: str, version: str = "") -> bool:
        exe_dir = self._get_exe_dir()
        if not exe_dir:
            logger.error("[应用更新] 无法获取程序目录")
            return False

        if getattr(sys, "frozen", False):
            main_exe = sys.executable
        else:
            main_exe = os.path.abspath(sys.argv[0])

        logger.info(f"[应用更新] 程序目录：{exe_dir}")
        logger.info(f"[应用更新] 主程序：{main_exe}")
        logger.info(f"[应用更新] 新版本目录：{new_version_dir}")

        script = self._create_updater_script(exe_dir, main_exe, new_version_dir,
                                             version or (worker.version if worker else ""))
        if not script:
            return False

        log_file = os.path.join(self.UPDATE_DIR, "updater.log")
        try:
            with open(log_file, "a", encoding="utf-8") as f:
                f.write(f"\n=== 更新子进程启动于 {datetime.now():%Y-%m-%d %H:%M:%S} ===\n")
            log_handle = open(log_file, "a", encoding="utf-8")

            # 关键修复：打包后 sys.executable 是 main.exe，不是 python.exe。
            # 用 `main.exe --run-updater <script>` 让同一个 exe 跑脚本（main.py 有入口分支）。
            if getattr(sys, "frozen", False):
                cmd = [sys.executable, "--run-updater", script]
            else:
                cmd = [sys.executable, script]

            creationflags = 0
            if sys.platform == "win32":
                creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
                creationflags |= getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)

            subprocess.Popen(
                cmd,
                cwd=os.environ.get("TEMP", exe_dir),
                stdin=subprocess.DEVNULL,
                stdout=log_handle,
                stderr=subprocess.STDOUT,
                creationflags=creationflags,
                close_fds=True,
            )
            logger.info(f"[应用更新] 更新子进程已启动：{cmd}（日志：{log_file}）")
            return True
        except Exception as e:
            logger.error(f"[应用更新] 启动子进程失败：{e}", exc_info=True)
            return False

    def _main_exe_name(self) -> str:
        if getattr(sys, "frozen", False):
            return os.path.basename(sys.executable)
        return os.path.basename(os.path.abspath(sys.argv[0]))

    def _create_updater_script(self, target_dir: str, main_exe: str,
                               new_version_dir: str, version: str) -> str:
        script = self._render_updater_script(target_dir, main_exe, new_version_dir, version)
        path = os.path.join(self.UPDATE_DIR, "_updater.py")
        with open(path, "w", encoding="utf-8") as f:
            f.write(script)
        logger.info(f"[更新脚本] 已生成：{path}")
        return path

    def _render_updater_script(self, target_dir: str, main_exe: str, new_version_dir: str,
                               version: str, parent_pid: Optional[int] = None,
                               frozen: Optional[bool] = None) -> str:
        """渲染脚本文本（单独抽出，便于 L2 测试直接执行它）"""
        if parent_pid is None:
            parent_pid = os.getpid()
        if frozen is None:
            frozen = bool(getattr(sys, "frozen", False))
        template = string.Template(_UPDATER_SCRIPT_TEMPLATE)
        return template.substitute(
            update_dir=repr(self.UPDATE_DIR),
            target_dir=repr(target_dir),
            main_exe=repr(main_exe),
            new_dir=repr(new_version_dir),
            main_name=repr(os.path.basename(main_exe)),
            version=repr(version or ""),
            parent_pid=repr(int(parent_pid)),
            wait_seconds=PARENT_WAIT_SECONDS,
            frozen=repr(bool(frozen)),
        )

    # ---------- 其它 ----------
    def _get_exe_dir(self) -> str:
        if getattr(sys, "frozen", False):
            return os.path.dirname(os.path.abspath(sys.executable))
        return os.path.dirname(os.path.abspath(sys.argv[0]))

    def cancel(self):
        if self._worker:
            self._worker.cancel()


# ============================================================================
# 由主程序生成、由更新子进程执行的脚本。
# 只能用标准库；不能 import 本项目任何模块（那时旧文件可能已被移走）。
# ============================================================================
_UPDATER_SCRIPT_TEMPLATE = r'''
"""自动更新执行脚本（由 update/updater.py 生成，勿手改）"""
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime

UPDATE_DIR = $update_dir
TARGET_DIR = $target_dir
MAIN_EXE = $main_exe
NEW_DIR = $new_dir
MAIN_NAME = $main_name
VERSION = $version
PARENT_PID = $parent_pid
WAIT_SECONDS = $wait_seconds
IS_FROZEN = $frozen

LOG_FILE = os.path.join(UPDATE_DIR, "updater.log")


def log(msg):
    line = "[%s] %s" % (datetime.now().strftime("%Y-%m-%d %H:%M:%S"), msg)
    try:
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass
    try:
        print(line)
    except Exception:
        pass


def wait_parent_exit(pid, timeout):
    """等主程序真正退出，否则 exe/dll 被占用，替换必然失败"""
    if not pid or pid <= 0:
        return
    if os.name == "nt":
        import ctypes
        SYNCHRONIZE = 0x00100000
        try:
            handle = ctypes.windll.kernel32.OpenProcess(SYNCHRONIZE, False, int(pid))
            if handle:
                try:
                    log("等待主进程 %d 退出（最多 %d 秒）..." % (pid, timeout))
                    ctypes.windll.kernel32.WaitForSingleObject(handle, int(timeout * 1000))
                finally:
                    ctypes.windll.kernel32.CloseHandle(handle)
                time.sleep(0.5)
                return
        except Exception as e:
            log("等待进程失败：%s" % e)
    # 兜底：按时间等待
    log("无法等待进程句柄，固定等待 3 秒")
    time.sleep(3)


def rename_with_retry(src, dst, max_retries=5, delay=1.0):
    for attempt in range(max_retries):
        try:
            os.rename(src, dst)
            return True
        except Exception as e:
            log("  重命名失败 (%d/%d)：%s -> %s：%s" % (attempt + 1, max_retries, src, dst, e))
            if attempt < max_retries - 1:
                time.sleep(delay)
    return False


def start_app(skip_update=False):
    try:
        if os.path.exists(MAIN_EXE):
            args = [MAIN_EXE]
            if skip_update:
                # 关键：安装失败后必须让重启的旧版本"这次别再自动装"，
                # 否则它一起动又看到 meta.json，立刻再走一遍更新 → 无限重启。
                args.append("--skip-auto-update")
            subprocess.Popen(args, cwd=os.path.dirname(MAIN_EXE))
            log("已启动程序：%s%s" % (MAIN_EXE, "（本次跳过自动更新）" if skip_update else ""))
        else:
            log("错误：主程序不存在 %s" % MAIN_EXE)
    except Exception as e:
        log("启动程序失败：%s" % e)


def write_failure(reason):
    try:
        path = os.path.join(UPDATE_DIR, "last_failure.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"version": VERSION,
                       "reason": reason,
                       "ts": datetime.now().strftime("%Y-%m-%d %H:%M:%S")},
                      f, ensure_ascii=False)
        log("已写 last_failure.json：%s" % reason)
    except Exception as e:
        log("写 last_failure.json 失败：%s" % e)


def clear_failure():
    try:
        path = os.path.join(UPDATE_DIR, "last_failure.json")
        if os.path.exists(path):
            os.remove(path)
    except Exception:
        pass


def write_applied():
    try:
        path = os.path.join(UPDATE_DIR, "applied.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"version": VERSION,
                       "ts": datetime.now().strftime("%Y-%m-%d %H:%M:%S")}, f, ensure_ascii=False)
        log("已写入 applied.json（版本 %s）" % VERSION)
    except Exception as e:
        log("写 applied.json 失败：%s" % e)


def stage_new_version():
    """
    把新版本放到"与目标同盘"的暂存目录。
    同盘 rename 是原子的；跨盘（%APPDATA% 在 C:、程序装在 D:）rename 会失败，
    必须先复制过去再替换，否则更新 100% 失败。
    """
    staging = TARGET_DIR + "_new"
    if os.path.exists(staging):
        shutil.rmtree(staging, ignore_errors=True)
    try:
        os.rename(NEW_DIR, staging)
        log("新版本已暂存（同盘重命名，零拷贝）")
        return staging
    except OSError as e:
        log("同盘重命名不可用（%s），改为复制到目标盘..." % e)
    try:
        shutil.copytree(NEW_DIR, staging)
        shutil.rmtree(NEW_DIR, ignore_errors=True)
        log("新版本已复制到目标盘：%s" % staging)
        return staging
    except Exception as e:
        log("复制新版本到目标盘失败：%s" % e)
        return None


def atomic_replace(staging_dir):
    # 用带时间戳的备份名：更新进程本身还在 _old 里运行，Windows 删不掉正在运行的 exe。
    # 若固定叫 _old，下次更新时目录已存在会导致 rename 失败；交给新版本启动后清理。
    old_dir = TARGET_DIR + "_old_" + time.strftime("%Y%m%d%H%M%S")
    if os.path.exists(old_dir):
        shutil.rmtree(old_dir, ignore_errors=True)
    if not rename_with_retry(TARGET_DIR, old_dir):
        log("严重错误：无法移走旧目录，取消更新（不做破坏性覆盖）")
        return False
    if not rename_with_retry(staging_dir, TARGET_DIR):
        log("移入新版本失败，回滚...")
        rename_with_retry(old_dir, TARGET_DIR)
        return False
    log("原子替换成功（旧版本保留在 %s，下次启动清理）" % old_dir)
    return True


def main():
    log("=" * 60)
    log("更新子进程启动，版本 %s" % VERSION)
    log("目标目录：%s" % TARGET_DIR)
    log("新版本目录：%s" % NEW_DIR)

    if not os.path.exists(TARGET_DIR):
        log("错误：目标目录不存在")
        return
    if not os.path.exists(NEW_DIR):
        log("错误：新版本目录不存在")
        return
    if not os.path.exists(os.path.join(NEW_DIR, MAIN_NAME)):
        log("错误：新版本缺少 %s" % MAIN_NAME)
        return

    wait_parent_exit(PARENT_PID, WAIT_SECONDS)

    if IS_FROZEN:
        staging = stage_new_version()
        if staging and atomic_replace(staging):
            write_applied()
            clear_failure()
            start_app()
        else:
            write_failure("无法替换程序目录（常见原因：程序装在 Program Files，当前用户没有写权限）")
            log("更新失败，启动原版本（本次跳过自动更新）")
            start_app(skip_update=True)
        log("更新子进程结束")
        log("=" * 60)
        return

    # 开发环境：覆盖模式（仅在源码目录跑测试时用到）
    log("开发环境，使用覆盖模式")
    try:
        for item in os.listdir(TARGET_DIR):
            if item in ("logs", "wallpaper_cache", "messages.db", ".git"):
                continue
            full = os.path.join(TARGET_DIR, item)
            try:
                shutil.rmtree(full) if os.path.isdir(full) else os.remove(full)
            except Exception as e:
                log("  删除失败：%s（%s）" % (item, e))
        for item in os.listdir(NEW_DIR):
            src = os.path.join(NEW_DIR, item)
            dst = os.path.join(TARGET_DIR, item)
            if os.path.isdir(src):
                shutil.copytree(src, dst, dirs_exist_ok=True)
            else:
                shutil.copy2(src, dst)
        shutil.rmtree(NEW_DIR, ignore_errors=True)
        write_applied()
    except Exception as e:
        log("覆盖模式失败：%s" % e)
    start_app()
    log("更新子进程结束")
    log("=" * 60)


if __name__ == "__main__":
    main()
'''
