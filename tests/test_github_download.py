"""
tests/test_github_download.py - 分段并发下载器的 L2 测试（本地 HTTP，不依赖真网）

覆盖：
    1. 分段规划：区间连续、无重叠、覆盖全文件；
    2. 正常下载：4 段并发 → 内容一致 → SHA-256 通过 → .part 改名为正式文件；
    3. 校验失败：错误 sha → HashMismatch，且不留下"可安装"的 zip；
    4. 断点续传：已有 .part + .parts.json → 只下载剩余部分；
    5. 签名过期：CDN 返回 403 → 重新申请地址后继续。

    cd D:\\WwxAutoSchedule
    python tests\\test_github_download.py -v
"""

import hashlib
import json
import os
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "Schedule7.5"))
os.environ["APPDATA"] = tempfile.mkdtemp(prefix="wwx-ghdl-")

import update.github_download as gd  # noqa: E402
from update.github_download import (  # noqa: E402
    HashMismatch, SegmentedDownloader, plan_segments,
)

SIZE = 2 * 1024 * 1024
DATA = bytes(range(256)) * (SIZE // 256)
SHA = hashlib.sha256(DATA).hexdigest()


class RangeHandler(BaseHTTPRequestHandler):
    expire_first = 0
    served = 0
    requests = 0
    lock = threading.Lock()

    def do_GET(self):
        if self.path.startswith("/asset"):
            self.send_response(302)
            self.send_header("Location", f"http://127.0.0.1:{self.server.server_address[1]}/cdn")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if not self.path.startswith("/cdn"):
            self.send_error(404)
            return

        with RangeHandler.lock:
            RangeHandler.requests += 1
            n = RangeHandler.requests
        if n <= RangeHandler.expire_first:
            self.send_response(403)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return

        rng = self.headers.get("Range", "")
        start, end = 0, SIZE - 1
        if rng.startswith("bytes="):
            a, _, b = rng[len("bytes="):].partition("-")
            try:
                start = int(a)
                end = int(b) if b else SIZE - 1
            except ValueError:
                self.send_error(400)
                return
        if start > SIZE - 1:
            self.send_response(416)
            self.send_header("Content-Range", f"bytes */{SIZE}")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        end = min(end, SIZE - 1)
        body = DATA[start:end + 1]
        self.send_response(206)
        self.send_header("Content-Range", f"bytes {start}-{end}/{SIZE}")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
        with RangeHandler.lock:
            RangeHandler.served += len(body)

    def log_message(self, *args):
        pass


class DownloadTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), RangeHandler)
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def setUp(self):
        self.work = tempfile.mkdtemp(prefix="dl-")
        self.dest = os.path.join(self.work, "update_v7.6.zip")
        RangeHandler.served = 0
        RangeHandler.requests = 0
        RangeHandler.expire_first = 0
        gd.fetch_signed_url = lambda asset_url, **kw: self.base + "/cdn"

    def _downloader(self, **kw):
        return SegmentedDownloader(
            asset_url=self.base + "/asset",
            size=SIZE,
            dest_path=self.dest,
            segments=4,
            sha256=SHA,
            **kw
        )

    def test_plan_segments(self):
        ranges = plan_segments(SIZE, 4)
        self.assertEqual(ranges[0][0], 0)
        self.assertEqual(ranges[-1][1], SIZE - 1)
        for i in range(1, len(ranges)):
            self.assertEqual(ranges[i][0], ranges[i - 1][1] + 1)
        self.assertEqual(sum(e - s + 1 for s, e in ranges), SIZE)

    def test_download_ok(self):
        sha = self._downloader().run()
        self.assertEqual(sha, SHA)
        with open(self.dest, "rb") as f:
            self.assertEqual(hashlib.sha256(f.read()).hexdigest(), SHA)
        self.assertFalse(os.path.exists(self.dest + ".part"))
        self.assertFalse(os.path.exists(self.dest + ".parts.json"))

    def test_hash_mismatch(self):
        dl = SegmentedDownloader(
            asset_url=self.base + "/asset", size=SIZE, dest_path=self.dest,
            segments=4, sha256="0" * 64,
        )
        with self.assertRaises(HashMismatch):
            dl.run()
        self.assertFalse(os.path.exists(self.dest))
        self.assertFalse(os.path.exists(self.dest + ".part"))

    def test_resume_from_state(self):
        ranges = plan_segments(SIZE, 4)
        start, end = ranges[0]
        done = end - start + 1
        os.makedirs(self.work, exist_ok=True)
        with open(self.dest + ".part", "wb") as f:
            f.truncate(SIZE)
            f.seek(start)
            f.write(DATA[start:end + 1])
        state = {
            "size": SIZE,
            "asset_url": self.base + "/asset",
            "segments": [[s, e, (e - s + 1) if i == 0 else 0]
                         for i, (s, e) in enumerate(ranges)],
        }
        with open(self.dest + ".parts.json", "w", encoding="utf-8") as f:
            json.dump(state, f)

        sha = self._downloader().run()
        self.assertEqual(sha, SHA)
        self.assertEqual(RangeHandler.served, SIZE - done)

    def test_refresh_on_403(self):
        RangeHandler.expire_first = 1
        calls = {"n": 0}

        def fake_signed(asset_url, **kw):
            calls["n"] += 1
            return self.base + "/cdn"

        gd.fetch_signed_url = fake_signed
        sha = self._downloader().run()
        self.assertEqual(sha, SHA)
        self.assertGreaterEqual(calls["n"], 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
