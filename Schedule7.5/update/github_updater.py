"""
update/github_updater.py - GitHub 自动更新的调度层（检查 / 下载 / 安装时机）

职责边界：
    * 本模块只负责"什么时候查、查到了怎么办"，真正的安装仍然交给
      update/updater.py 的 _do_update()（解压/备份/原子替换/applied.json 全复用）。
    * 检查与下载都在后台 QThread 里，绝不阻塞 UI。

交互模式（config.github_update.mode）：
    * download_only（默认）：下载完只写 meta.json，**下次启动**由
      check_for_updates_local() 安装。不打断上课，也不需要人点。
    * install_now：下载完立即安装并重启（只在无人值守场景用）。
"""

import os
import random
import time
from datetime import datetime

from PyQt5.QtCore import QObject, QThread, QTimer, pyqtSignal

from core.config_manager import ConfigManager
from update.github_download import (
    DownloadCancelled,
    DownloadFailed,
    HashMismatch,
    SegmentedDownloader,
)
from update.github_source import (
    GitHubError,
    NotFound,
    RateLimited,
    fetch_latest,
)
from update.updater import Updater
from utils.logger import get_logger
from utils.time_sync import ensure_time_sane
from utils.version_utils import is_version_greater, parse_version
from version import APP_VERSION, GITHUB_REPO

logger = get_logger(__name__)

INITIAL_DELAY_SECONDS = 45          # 启动后先等局域网广播，再查 GitHub
RETRY_SHORT_SECONDS = 10 * 60       # 普通失败 10 分钟后再试
RETRY_MAX_TIMES = 3                 # 连续普通失败 3 次后回到正常间隔
MIN_CHECK_GAP_SECONDS = 10 * 60     # 两次检查至少隔 10 分钟（防重启风暴）


def _human_size(num: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if num < 1024 or unit == "GB":
            return f"{num:.1f}{unit}"
        num /= 1024
    return f"{num:.1f}GB"


def _parse_iso(text):
    try:
        return datetime.strptime(str(text), "%Y-%m-%d %H:%M:%S")
    except Exception:
        return None


def _safe_slot(func):
    """PyQt5 的 slot 里抛未捕获异常会导致 qFatal 闪退；统一兜底记日志。"""
    def wrapper(self, *args, **kwargs):
        try:
            return func(self, *args, **kwargs)
        except Exception as e:
            logger.error(f"[GitHub] {func.__name__} 异常：{e}", exc_info=True)
            try:
                if func.__name__ in ("_on_check_result", "_tick"):
                    self.check_finished.emit(False, f"检查更新异常：{e}")
            except Exception:
                pass
            return None
    wrapper.__name__ = func.__name__
    return wrapper


class GitHubCheckWorker(QThread):
    """后台查最新 release；结果统一用 dict 回传，避免多种信号。"""

    result = pyqtSignal(object)

    def __init__(self, repo: str, local_version: str, parent=None):
        super().__init__(parent)
        self.repo = repo
        self.local_version = local_version

    def run(self):
        # 时间不对的话 HTTPS 会直接失败，先尽力校正（不弹 UAC）
        try:
            time_result = ensure_time_sane(allow_uac=False)
            if time_result.get("reason") == "no_network_time":
                logger.warning("[GitHub检查] 无法校时，继续尝试（可能因证书失败）")
        except Exception as e:
            logger.debug(f"[GitHub检查] 校时异常（忽略）：{e}")

        try:
            release = fetch_latest(self.repo)
        except RateLimited as e:
            self.result.emit({"type": "rate", "message": str(e), "reset_at": e.reset_at})
            return
        except NotFound as e:
            self.result.emit({"type": "not_found", "message": str(e)})
            return
        except GitHubError as e:
            self.result.emit({"type": "error", "message": str(e)})
            return
        except Exception as e:
            logger.error(f"[GitHub检查] 未预期异常：{e}", exc_info=True)
            self.result.emit({"type": "error", "message": f"{type(e).__name__}: {e}"})
            return

        newer = is_version_greater(release.version, self.local_version)
        self.result.emit({
            "type": "found" if newer else "up_to_date",
            "release": release,
            "message": (
                f"发现新版本 {release.version}（本地 {self.local_version}）"
                if newer else f"已是最新版本（{self.local_version}）"
            ),
        })


class GitHubDownloadWorker(QThread):
    """分段并发下载；成功后按 mode 决定"只下载"还是"立即安装"。"""

    progress = pyqtSignal(int, int)
    status = pyqtSignal(str)
    complete = pyqtSignal(bool, str)     # install_now 走 updater._do_update 时用
    ready = pyqtSignal(str, str)         # download_only：版本号, 提示语
    failed = pyqtSignal(str)

    def __init__(self, updater: Updater, release, mode: str, segments: int, parent=None):
        super().__init__(parent)
        self.updater = updater
        self.release = release
        self.mode = mode
        self.segments = segments
        self._cancel = False
        self._cancel_event = None

    def cancel(self):
        self._cancel = True
        if self._cancel_event is not None:
            self._cancel_event.set()

    def run(self):
        import threading

        rel = self.release
        dest = os.path.join(self.updater.UPDATE_DIR, f"update_v{rel.version}.zip")
        zip_name = os.path.basename(dest)

        if not rel.sha256:
            self.failed.emit("发布方没有提供 SHA-256，拒绝安装（无法校验完整性）")
            return

        try:
            free = self.updater.get_free_space()
            need = int(rel.size * 2.5) + 50 * 1024 * 1024   # 压缩包 + 解压后
            if free and free < need:
                self.failed.emit(
                    f"磁盘空间不足：需要约 {_human_size(need)}，剩余 {_human_size(free)}"
                )
                return
        except Exception:
            pass

        self._cancel_event = threading.Event()
        downloader = SegmentedDownloader(
            asset_url=rel.asset_url,
            size=rel.size,
            dest_path=dest,
            segments=self.segments,
            sha256=rel.sha256,
            progress_cb=lambda d, t: self.progress.emit(int(d), int(t)),
            status_cb=lambda s: self.status.emit(s),
            cancel_event=self._cancel_event,
        )
        try:
            logger.info(
                f"[GitHub下载] 开始：{rel.asset_name} "
                f"{_human_size(rel.size)}，{self.segments} 段，模式 {self.mode}"
            )
            sha = downloader.run()
        except DownloadCancelled:
            self.failed.emit("更新已取消")
            return
        except HashMismatch as e:
            logger.error(f"[GitHub下载] 校验失败：{e}")
            self.failed.emit(f"更新包校验失败：{e}")
            return
        except DownloadFailed as e:
            self.failed.emit(f"下载失败：{e}")
            return
        except Exception as e:
            logger.error(f"[GitHub下载] 未预期异常：{e}", exc_info=True)
            self.failed.emit(f"下载异常：{type(e).__name__}: {e}")
            return

        if self.mode == "install_now":
            self.status.emit("下载完成，开始安装…")
            try:
                # 复用现有安装流程：解压 → 备份 → 原子替换 → 退出重启
                self.updater.install_local_package(rel.version, sha, self)
            except Exception as e:
                logger.error(f"[GitHub安装] 失败：{e}", exc_info=True)
                self.complete.emit(False, f"安装失败：{e}")
            return

        # download_only：写待安装标记，下次启动由 check_for_updates_local() 接管
        ok = self.updater.write_update_meta(rel.version, zip_name, sha, rel.size, source="github")
        if ok:
            self.ready.emit(rel.version, "新版本已下载，下次启动时自动安装")
        else:
            self.failed.emit("写入待安装标记失败，请查看日志")


class GitHubUpdater(QObject):
    """对外只暴露 start_auto / check_now / stop 和几个信号。"""

    check_finished = pyqtSignal(bool, str)     # 手动检查用：是否发现新版本, 说明
    status = pyqtSignal(str)                    # 状态栏/日志用
    ready = pyqtSignal(str, str)                # 下载完成待安装：版本, 说明
    progress = pyqtSignal(int, int)
    failed = pyqtSignal(str)

    def __init__(self, updater: Updater, config_mgr: ConfigManager = None, parent=None):
        super().__init__(parent)
        self.updater = updater
        self.config_mgr = config_mgr or ConfigManager()
        self._check_worker = None
        self._download_worker = None
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._tick)
        self._retry_count = 0
        self._stopped = False

    # ---------- 配置 ----------
    def _cfg(self) -> dict:
        return self.config_mgr.get_github_update()

    def repo(self) -> str:
        return (self._cfg().get("repo") or "").strip() or GITHUB_REPO

    def local_version(self) -> str:
        return self.config_mgr.get_app_version() or APP_VERSION

    def is_busy(self) -> bool:
        return bool(
            (self._check_worker and self._check_worker.isRunning())
            or (self._download_worker and self._download_worker.isRunning())
        )

    # ---------- 调度 ----------
    def start_auto(self):
        cfg = self._cfg()
        if not cfg.get("enabled", True):
            logger.info("[GitHub] 自动检查已关闭（config.github_update.enabled=false）")
            return
        delay = self._seconds_until_next_check()
        logger.info(f"[GitHub] 自动检查已启用，{delay / 60:.0f} 分钟后首次检查（仓库 {self.repo()}）")
        self._arm(delay)

    def _seconds_until_next_check(self) -> int:
        cfg = self._cfg()
        interval = max(5, int(float(cfg.get("interval_hours") or 0.5) * 3600))
        last = _parse_iso(cfg.get("last_check_at"))
        if last:
            elapsed = (datetime.now() - last).total_seconds()
            remaining = interval - elapsed
            if remaining < MIN_CHECK_GAP_SECONDS:
                remaining = MIN_CHECK_GAP_SECONDS
            if remaining > 0:
                return int(remaining)
        return INITIAL_DELAY_SECONDS

    def _arm(self, seconds: float):
        if self._stopped:
            return
        ms = max(5, int(seconds * 1000))
        self._timer.start(ms)

    @_safe_slot
    def _tick(self):
        if self._stopped:
            return
        if not self._cfg().get("enabled", True):
            return
        if self.is_busy():
            logger.info("[GitHub] 上一轮还没结束，跳过本次检查")
            self._arm(RETRY_SHORT_SECONDS)
            return
        self.check_now(manual=False)

    def _schedule_normal(self):
        cfg = self._cfg()
        interval = max(5, int(float(cfg.get("interval_hours") or 0.5) * 3600))
        jitter_min = max(0, int(cfg.get("jitter_minutes") or 5))
        seconds = max(120, interval + random.uniform(-jitter_min, jitter_min) * 60)
        self._retry_count = 0
        self._arm(seconds)

    # ---------- 检查 ----------
    def check_now(self, manual: bool = False):
        if self._stopped:
            return False
        if self.is_busy():
            if manual:
                self.check_finished.emit(False, "正在检查或下载中，请稍候")
            return False
        if self.updater.is_updating():
            if manual:
                self.check_finished.emit(False, "局域网更新正在进行，稍后再试")
            self._arm(RETRY_SHORT_SECONDS)
            return False

        repo = self.repo()
        if "/" not in repo:
            msg = f"发布仓库地址无效：{repo!r}（请在 version.py 里配置 owner/repo）"
            logger.warning(f"[GitHub] {msg}")
            if manual:
                self.check_finished.emit(False, msg)
            self._schedule_normal()
            return False

        self.status.emit("正在检查 GitHub 上的新版本…")
        logger.info(f"[GitHub] 检查最新版本（仓库 {repo}，本地 {self.local_version()}）")
        self._check_worker = GitHubCheckWorker(repo, self.local_version())
        self._check_worker.result.connect(self._on_check_result)
        self._check_worker.finished.connect(self._on_check_thread_finished)
        self._check_worker.start()
        return True

    @_safe_slot
    def _on_check_thread_finished(self):
        self._check_worker = None

    @_safe_slot
    def _on_check_result(self, res: dict):
        kind = res.get("type")
        message = res.get("message") or ""
        now_text = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        if kind == "rate":
            self.config_mgr.set_github_update(last_check_at=now_text, last_error=message)
            reset_at = res.get("reset_at")
            wait = RETRY_SHORT_SECONDS
            if reset_at:
                try:
                    wait = max(600, int(reset_at) - int(time.time()) + 60)
                except Exception:
                    pass
            wait = min(wait, 4 * 3600)
            logger.warning(f"[GitHub] 被限流，{wait / 60:.0f} 分钟后再试")
            self.status.emit("GitHub 接口限流，稍后自动重试")
            self.check_finished.emit(False, message)
            self._arm(wait)
            return

        if kind in ("error", "not_found"):
            self.config_mgr.set_github_update(last_check_at=now_text, last_error=message)
            logger.warning(f"[GitHub] 检查失败：{message}")
            self.status.emit("检查更新失败（详见日志）")
            self.check_finished.emit(False, message)
            self._retry_count += 1
            if self._retry_count <= RETRY_MAX_TIMES:
                self._arm(RETRY_SHORT_SECONDS)
            else:
                self._schedule_normal()
            return

        # 成功拿到 release
        self.config_mgr.set_github_update(last_check_at=now_text, last_error="")
        release = res.get("release")
        if kind == "up_to_date":
            logger.info(f"[GitHub] {message}")
            self.status.emit(message)
            self.check_finished.emit(False, message)
            self._schedule_normal()
            return

        if kind != "found" or release is None:
            self._schedule_normal()
            return

        logger.info(f"[GitHub] {message}")
        self.check_finished.emit(True, message)

        skipped = (self._cfg().get("skipped_version") or "").strip()
        if skipped and parse_version(skipped) == parse_version(release.version):
            logger.info(f"[GitHub] {release.version} 已被用户跳过")
            self._schedule_normal()
            return

        if not release.sha256:
            msg = "发布资产缺少 SHA-256（digest），为保证安全已拒绝自动更新"
            logger.error(f"[GitHub] {msg}")
            self.failed.emit(msg)
            self._schedule_normal()
            return

        # 已经下载好、只等下次启动安装的版本，不要重复下载
        pending = (self._cfg().get("pending_version") or "").strip()
        if pending and parse_version(pending) == parse_version(release.version):
            zip_path = os.path.join(
                self.updater.UPDATE_DIR, f"update_v{release.version}.zip"
            )
            if os.path.exists(zip_path):
                msg = f"v{release.version} 已下载，等待下次启动时安装"
                logger.info(f"[GitHub] {msg}")
                self.check_finished.emit(True, msg)
                self._schedule_normal()
                return

        # 安装目录不可写（Program Files 下的普通用户）：先别下 117 MB，
        # 下了也装不进去，只会让下次启动再失败一次。
        if not self.updater.install_dir_writable():
            msg = ("自动更新无法写入程序目录（可能装在 Program Files）。"
                   "请运行新版安装包重新安装一次，8.0 起会装到可自动更新的位置。")
            logger.error(f"[GitHub] {msg}")
            self.failed.emit(msg)
            self._schedule_normal()
            return

        self._start_download(release)

    # ---------- 下载 ----------
    def _start_download(self, release):
        if self.updater.is_updating():
            self._schedule_normal()
            return
        if not self.updater._begin_update(release.version):
            logger.info("[GitHub] 更新占位失败（可能有其它更新在进行）")
            self._schedule_normal()
            return

        mode = self._cfg().get("mode") or "download_only"
        segments = int(self._cfg().get("segments") or 12)
        self.status.emit(
            f"发现新版本 {release.version}（{_human_size(release.size)}），开始后台下载…"
        )
        self._download_worker = GitHubDownloadWorker(
            self.updater, release, mode, segments
        )
        self._download_worker.progress.connect(self.progress)
        self._download_worker.status.connect(self.status)
        self._download_worker.ready.connect(self._on_download_ready)
        self._download_worker.failed.connect(self._on_download_failed)
        self._download_worker.complete.connect(self._on_install_complete)
        self._download_worker.finished.connect(self._on_download_thread_finished)
        self._download_worker.start()

    @_safe_slot
    def _on_install_complete(self, success: bool, message: str):
        """install_now 模式：_do_update 结束后走与局域网更新相同的收尾。"""
        self.updater._end_update(bool(success))
        self.updater.update_complete.emit(bool(success), message)

    @_safe_slot
    def _on_download_thread_finished(self):
        self._download_worker = None

    @_safe_slot
    def _on_download_ready(self, version: str, message: str):
        self.config_mgr.set_github_update(pending_version=version)
        self.updater._end_update(True)
        logger.info(f"[GitHub] 新版本 {version} 已下载：{message}")
        self.status.emit(message)
        self.ready.emit(version, message)
        self._schedule_normal()

    @_safe_slot
    def _on_download_failed(self, message: str):
        self.updater._end_update(False)
        self.config_mgr.set_github_update(last_error=message)
        logger.warning(f"[GitHub] 下载失败：{message}")
        self.status.emit(message)
        self.failed.emit(message)
        self._schedule_normal()

    # ---------- 生命周期 ----------
    def stop(self):
        self._stopped = True
        try:
            self._timer.stop()
        except Exception:
            pass
        for worker in (self._check_worker, self._download_worker):
            try:
                if worker and worker.isRunning():
                    worker.wait(1500)
            except Exception:
                pass
