"""
tests/test_github_source.py - GitHub 版本查询的 L2 测试（不依赖真网）

覆盖：
    1. 版本解析：v7.6 / 7.5 / release-7.6 / 7.6.1-beta；
    2. 资产选择：只认 update_v<版本>.zip，忽略源码包/其它文件；
    3. 一致性：tag 与资产版本不一致时拒绝（防发布事故）；
    4. digest -> sha256；缺失时为空串（调用方应拒绝更新）；
    5. HTTP 分支：200 / 404 / 403+限流头 / 302 签名地址。

    cd D:\\WwxAutoSchedule
    python tests\\test_github_source.py -v
"""

import json
import os
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "Schedule7.5"))
os.environ["APPDATA"] = tempfile.mkdtemp(prefix="wwx-ghsrc-")

from utils.version_utils import parse_version, normalize_version  # noqa: E402
from update.github_source import (  # noqa: E402
    GitHubError, NotFound, RateLimited, build_release, fetch_latest,
    fetch_signed_url, pick_asset,
)


SAMPLE = {
    "tag_name": "v7.6",
    "published_at": "2026-11-28T00:00:00Z",
    "body": "## 更新内容\n- 自动更新",
    "assets": [
        {
            "id": 123,
            "name": "update_v7.6.zip",
            "size": 1048576,
            "digest": "sha256:" + "a" * 64,
            "url": "https://api.github.com/repos/o/r/releases/assets/123",
            "browser_download_url": "https://github.com/o/r/releases/download/v7.6/update_v7.6.zip",
        },
        {
            "id": 124,
            "name": "latest.json",
            "size": 100,
            "digest": None,
            "url": "https://api.github.com/repos/o/r/releases/assets/124",
            "browser_download_url": "https://github.com/o/r/releases/download/v7.6/latest.json",
        },
    ],
}


class Handler(BaseHTTPRequestHandler):
    routes = {}

    def do_GET(self):
        item = self.routes.get(self.path)
        if item is None:
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        status, body, headers = item
        raw = body if isinstance(body, bytes) else json.dumps(body).encode("utf-8")
        self.send_response(status)
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, *args):
        pass


class VersionTests(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(parse_version("7.5"), (7, 5, 0))
        self.assertEqual(parse_version("v7.6"), (7, 6, 0))
        self.assertEqual(parse_version("V7.6.1"), (7, 6, 1))
        self.assertEqual(parse_version("release-7.6"), (7, 6, 0))
        self.assertEqual(parse_version("7.6.1-beta"), (7, 6, 1))
        self.assertEqual(parse_version(""), (0, 0, 0))
        self.assertEqual(parse_version(None), (0, 0, 0))

    def test_v_prefix_is_newer(self):
        self.assertGreater(parse_version("v7.6"), parse_version("7.5"))
        self.assertEqual(normalize_version("v7.6"), "7.6")
        self.assertEqual(normalize_version("v7.6.1"), "7.6.1")


class BuildReleaseTests(unittest.TestCase):
    def test_pick_asset(self):
        asset, ver = pick_asset(SAMPLE["assets"])
        self.assertEqual(asset["name"], "update_v7.6.zip")
        self.assertEqual(ver, "7.6")
        self.assertIsNone(pick_asset([{"name": "source.zip"}])[0])

    def test_build_ok(self):
        rel = build_release(SAMPLE)
        self.assertEqual(rel.version, "7.6")
        self.assertEqual(rel.tag, "v7.6")
        self.assertEqual(rel.sha256, "a" * 64)
        self.assertEqual(rel.size, 1048576)
        self.assertEqual(rel.asset_id, 123)
        self.assertIn("releases/assets", rel.asset_url)
        self.assertTrue(rel.is_newer_than("7.5"))
        self.assertFalse(rel.is_newer_than("7.6"))

    def test_missing_digest(self):
        data = json.loads(json.dumps(SAMPLE))
        data["assets"][0]["digest"] = None
        self.assertEqual(build_release(data).sha256, "")

    def test_version_mismatch_rejected(self):
        data = json.loads(json.dumps(SAMPLE))
        data["tag_name"] = "v7.7"
        with self.assertRaises(GitHubError):
            build_release(data)

    def test_no_asset_rejected(self):
        data = json.loads(json.dumps(SAMPLE))
        data["assets"] = [{"name": "readme.txt", "size": 10}]
        with self.assertRaises(GitHubError):
            build_release(data)

    def test_zero_size_rejected(self):
        data = json.loads(json.dumps(SAMPLE))
        data["assets"][0]["size"] = 0
        with self.assertRaises(GitHubError):
            build_release(data)


class HttpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        cls.port = cls.server.server_address[1]
        cls.base = f"http://127.0.0.1:{cls.port}"
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def setUp(self):
        Handler.routes = {}

    def test_fetch_200(self):
        Handler.routes["/repos/o/r/releases/latest"] = (200, SAMPLE, {})
        rel = fetch_latest("o/r", api_base=self.base)
        self.assertEqual(rel.version, "7.6")

    def test_fetch_404(self):
        Handler.routes["/repos/o/r/releases/latest"] = (404, {"message": "Not Found"}, {})
        with self.assertRaises(NotFound):
            fetch_latest("o/r", api_base=self.base)

    def test_fetch_403_rate_limit(self):
        Handler.routes["/repos/o/r/releases/latest"] = (
            403, {"message": "API rate limit exceeded"},
            {"X-RateLimit-Reset": "1800000000", "X-RateLimit-Remaining": "0"},
        )
        with self.assertRaises(RateLimited) as ctx:
            fetch_latest("o/r", api_base=self.base)
        self.assertEqual(ctx.exception.reset_at, 1800000000)

    def test_fetch_500(self):
        Handler.routes["/repos/o/r/releases/latest"] = (500, b"boom", {})
        with self.assertRaises(GitHubError):
            fetch_latest("o/r", api_base=self.base)

    def test_signed_url_302(self):
        Handler.routes["/asset"] = (
            302, b"", {"Location": "https://cdn.example.com/blob?sig=1"}
        )
        url = fetch_signed_url(self.base + "/asset")
        self.assertEqual(url, "https://cdn.example.com/blob?sig=1")

    def test_signed_url_unexpected_200(self):
        Handler.routes["/asset"] = (200, b"data", {})
        with self.assertRaises(GitHubError):
            fetch_signed_url(self.base + "/asset")


class ConfigTests(unittest.TestCase):
    def test_github_defaults(self):
        from core.config_manager import ConfigManager
        mgr = ConfigManager()
        cfg = mgr.get_github_update()
        self.assertTrue(cfg["enabled"])
        self.assertEqual(cfg["mode"], "download_only")
        self.assertEqual(cfg["interval_hours"], 0.5)
        self.assertEqual(cfg["segments"], 12)

        mgr.set_github_update(enabled=False, skipped_version="7.6")
        cfg = mgr.get_github_update()
        self.assertFalse(cfg["enabled"])
        self.assertEqual(cfg["skipped_version"], "7.6")
        # 没传的键必须保留
        self.assertEqual(cfg["interval_hours"], 0.5)
        self.assertEqual(cfg["mode"], "download_only")


if __name__ == "__main__":
    unittest.main(verbosity=2)
