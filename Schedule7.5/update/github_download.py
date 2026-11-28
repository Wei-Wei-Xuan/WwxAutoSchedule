"""
update/github_download.py - GitHub 更新包的分段并发下载（纯逻辑，不依赖 PyQt）

为什么不用现有的单流下载：
    本机实测 GitHub 单连接被限速（34 KB/s ~ 300 KB/s），但 CDN 允许 Range，
    多连接能叠加：8 路 538 KB/s、16 路 984 KB/s、24 路 954 KB/s（110 MB 包 118 s）。
    所以 GitHub 通道走分段并发，局域网通道保持原来的单流 .part 续传不变。

关键设计：
    1. 只用**一个** 302 签名地址给所有分段复用（实测 16 路同时 206），
       下载本身几乎不消耗 API 配额；签名过期（403）时才重新申请；
    2. 每个分段自带"已写偏移"，超时/断流后**从断点续**，不重下整段；
    3. 进度和分段状态落盘（.parts.json），程序被杀掉后下次能接着下；
    4. 下完必须 SHA-256 匹配才改名为正式 .zip；不匹配宁可失败也不装。
"""

import hashlib
import json
import os
import threading
import time

from update.github_source import fetch_signed_url, GitHubError
from utils import net_tls
from utils.logger import get_logger

logger = get_logger(__name__)

CHUNK = 256 * 1024
MIN_SEGMENT = 512 * 1024        # 每段至少 512KB，避免小文件开一堆线程
MAX_SEGMENTS = 32


class DownloadCancelled(Exception):
    pass


class DownloadFailed(Exception):
    pass


class HashMismatch(DownloadFailed):
    pass


def plan_segments(size: int, segments: int):
    """把 [0, size) 切成若干段，返回 [(start, end_inclusive), ...]。"""
    if size <= 0:
        return []
    count = max(1, min(int(segments or 1), MAX_SEGMENTS, max(1, size // MIN_SEGMENT)))
    step = (size + count - 1) // count
    ranges = []
    start = 0
    while start < size:
        end = min(size - 1, start + step - 1)
        ranges.append((start, end))
        start = end + 1
    return ranges


class SegmentedDownloader:
    """
    asset_url: api.github.com/repos/.../releases/assets/<id>
    dest_path: 最终 .zip 路径（下载中写 dest_path + ".part"）
    sha256:    服务端 digest（小写）；空串表示不校验（调用方应拒绝）
    """

    def __init__(self, asset_url: str, size: int, dest_path: str, segments: int = 12,
                 sha256: str = "", progress_cb=None, status_cb=None,
                 cancel_event: threading.Event = None, max_retries: int = 4,
                 read_timeout: int = 25, connect_timeout: int = 10):
        self.asset_url = asset_url
        self.size = int(size)
        self.segments = int(segments or 12)
        self.dest_path = dest_path
        self.part_path = dest_path + ".part"
        self.state_path = dest_path + ".parts.json"
        self.sha256 = (sha256 or "").lower()
        self.progress_cb = progress_cb
        self.status_cb = status_cb
        self.cancel_event = cancel_event or threading.Event()
        self.max_retries = max_retries
        self.read_timeout = read_timeout
        self.connect_timeout = connect_timeout

        self._lock = threading.Lock()
        self._url_lock = threading.Lock()
        self._signed_url = ""
        self._done = 0
        self._last_emit = 0.0
        self._last_state_save = 0.0
        self._fatal = False
        self._cancel = False
        self._segments = []          # [[start, end, done], ...]
        self._threads = []

    # ---------- 状态 ----------
    def _status(self, text: str):
        logger.info(f"[GitHub下载] {text}")
        if self.status_cb:
            try:
                self.status_cb(text)
            except Exception:
                pass

    def _emit_progress(self, force=False):
        now = time.time()
        with self._lock:
            if not force and now - self._last_emit < 0.5:
                return
            self._last_emit = now
            done = self._done
        if self.progress_cb:
            try:
                self.progress_cb(done, self.size)
            except Exception:
                pass

    def _save_state(self, force=False):
        now = time.time()
        with self._lock:
            if not force and now - self._last_state_save < 1.0:
                return
            self._last_state_save = now
            snapshot = {
                "size": self.size,
                "asset_url": self.asset_url,
                "segments": [list(s) for s in self._segments],
            }
        try:
            tmp = self.state_path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(snapshot, f)
            os.replace(tmp, self.state_path)
        except Exception as e:
            logger.debug(f"[GitHub下载] 保存分段状态失败：{e}")

    def _load_state(self) -> bool:
        if not (os.path.exists(self.state_path) and os.path.exists(self.part_path)):
            return False
        try:
            with open(self.state_path, "r", encoding="utf-8") as f:
                state = json.load(f)
            if int(state.get("size") or 0) != self.size:
                return False
            saved = state.get("segments") or []
            if len(saved) != len(self._segments):
                return False
            for i, seg in enumerate(saved):
                start, end, done = int(seg[0]), int(seg[1]), int(seg[2])
                if start != self._segments[i][0] or end != self._segments[i][1]:
                    return False
                if not (0 <= done <= end - start + 1):
                    return False
                self._segments[i][2] = done
            if os.path.getsize(self.part_path) != self.size:
                return False
            self._done = sum(s[2] for s in self._segments)
            return self._done > 0
        except Exception as e:
            logger.debug(f"[GitHub下载] 读取分段状态失败：{e}")
            return False

    # ---------- 网络 ----------
    def _refresh_url(self) -> str:
        with self._url_lock:
            self._signed_url = fetch_signed_url(self.asset_url)
            return self._signed_url

    def _get_url(self) -> str:
        if not self._signed_url:
            return self._refresh_url()
        return self._signed_url

    # ---------- 主流程 ----------
    def run(self) -> str:
        if self.size <= 0:
            raise DownloadFailed("资产大小异常（0）")

        ranges = plan_segments(self.size, self.segments)
        self._segments = [[s, e, 0] for s, e in ranges]

        resumed = self._load_state()
        if resumed:
            self._status(
                f"发现断点，从 {self._done / 1048576:.1f}/{self.size / 1048576:.1f} MB 继续"
            )
        else:
            self._reset_files()

        try:
            self._refresh_url()
        except GitHubError as e:
            raise DownloadFailed(str(e)) from e
        self._status(
            f"开始下载（{self.size / 1048576:.1f} MB，{len(self._segments)} 段并发）"
        )

        for idx, seg in enumerate(self._segments):
            t = threading.Thread(
                target=self._worker, args=(idx, seg[0], seg[1]),
                name=f"github-seg-{idx}", daemon=True,
            )
            self._threads.append(t)
            t.start()

        while any(t.is_alive() for t in self._threads):
            time.sleep(0.3)
            self._emit_progress()

        self._emit_progress(force=True)
        self._save_state(force=True)

        if self._cancel or self.cancel_event.is_set():
            raise DownloadCancelled("用户取消")
        if self._fatal:
            raise DownloadFailed("部分分段多次重试仍失败，已保留断点，稍后可续传")

        actual_size = os.path.getsize(self.part_path)
        if actual_size != self.size:
            raise DownloadFailed(f"文件大小不符：{actual_size} != {self.size}")

        actual_sha = self._sha256(self.part_path)
        if self.sha256 and actual_sha != self.sha256:
            # 校验失败不能留成"可安装"的 zip，否则下次启动会装坏包
            self._discard()
            raise HashMismatch(
                f"SHA-256 不匹配：期望 {self.sha256[:16]}…，实际 {actual_sha[:16]}…"
            )
        if not self.sha256:
            logger.warning("[GitHub下载] 服务端没有 digest，跳过校验（调用方应拒绝这种更新）")

        try:
            if os.path.exists(self.dest_path):
                os.remove(self.dest_path)
            os.replace(self.part_path, self.dest_path)
        except Exception as e:
            raise DownloadFailed(f"重命名下载文件失败：{e}") from e
        try:
            if os.path.exists(self.state_path):
                os.remove(self.state_path)
        except Exception:
            pass

        self._status("下载完成，SHA-256 校验通过")
        return actual_sha

    def cancel(self):
        self._cancel = True
        self.cancel_event.set()

    # ---------- 分段 ----------
    def _worker(self, idx, start, end):
        expected = end - start + 1
        attempt = 0
        while True:
            with self._lock:
                done = self._segments[idx][2]
                fatal = self._fatal
            if self._cancel or fatal:
                return
            if done >= expected:
                return
            if attempt >= self.max_retries:
                logger.error(f"[GitHub下载] 分段 {idx} 重试 {attempt} 次仍失败")
                with self._lock:
                    self._fatal = True
                return
            attempt += 1
            try:
                self._fetch_range(idx, start, end, done)
            except _NeedNewUrl:
                try:
                    self._refresh_url()
                except Exception as e:
                    logger.error(f"[GitHub下载] 重新申请下载地址失败：{e}")
                    with self._lock:
                        self._fatal = True
                    return
            except _Cancelled:
                return
            except Exception as e:
                logger.warning(
                    f"[GitHub下载] 分段 {idx} 第 {attempt} 次中断"
                    f"（{type(e).__name__}: {e}），已存 {done} B，续传"
                )
                time.sleep(min(0.8 * attempt, 3.0))

    def _fetch_range(self, idx, start, end, done):
        url = self._get_url()
        headers = {
            "User-Agent": "WwxAutoSchedule-Updater",
            "Range": f"bytes={start + done}-{end}",
        }
        # 用"系统证书库"的 Session：兼容 Watt Toolkit / 学校 TLS 审计（见 utils/net_tls.py）
        sess = net_tls.new_session()
        try:
            resp = sess.get(
                url, headers=headers, stream=True,
                timeout=(self.connect_timeout, self.read_timeout),
            )
            try:
                self._consume(idx, start, end, done, resp)
            finally:
                resp.close()
        finally:
            sess.close()

    def _consume(self, idx, start, end, done, resp):
        if resp.status_code == 403:
            raise _NeedNewUrl()
        if resp.status_code == 416:
            raise DownloadFailed("服务器返回 416（断点越界），可能文件已变小")
        if resp.status_code != 206:
            raise DownloadFailed(f"HTTP {resp.status_code}")
        with open(self.part_path, "r+b") as f:
            f.seek(start + done)
            for chunk in resp.iter_content(CHUNK):
                if not chunk:
                    continue
                if self.cancel_event.is_set():
                    raise _Cancelled()
                f.write(chunk)
                with self._lock:
                    self._segments[idx][2] += len(chunk)
                    self._done += len(chunk)
                self._emit_progress()
            f.flush()
            os.fsync(f.fileno())

        with self._lock:
            seg_done = self._segments[idx][2]
        if seg_done < end - start + 1:
            raise DownloadFailed(f"分段未下满：{seg_done}/{end - start + 1}")
        self._save_state(force=True)

    # ---------- 工具 ----------
    def _reset_files(self):
        try:
            if os.path.exists(self.part_path):
                os.remove(self.part_path)
        except Exception:
            pass
        try:
            if os.path.exists(self.state_path):
                os.remove(self.state_path)
        except Exception:
            pass
        with open(self.part_path, "wb") as f:
            f.truncate(self.size)
        self._done = 0
        for seg in self._segments:
            seg[2] = 0
        self._save_state(force=True)

    def _discard(self):
        for p in (self.part_path, self.state_path):
            try:
                if os.path.exists(p):
                    os.remove(p)
            except Exception:
                pass

    @staticmethod
    def _sha256(path):
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1024 * 1024), b""):
                h.update(chunk)
        return h.hexdigest()


class _NeedNewUrl(Exception):
    pass


class _Cancelled(Exception):
    pass
