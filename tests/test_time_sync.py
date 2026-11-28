"""
tests/test_time_sync.py - 开机校时的 L2 测试（不真的改系统时间）

覆盖：
    1. 偏差判断：时间正常 / 偏差过大 / 取不到网络时间；
    2. 无管理员权限时不弹 UAC、返回 no_admin（启动路径必须安静）；
    3. 有权限时调用 w32tm 并在复核后判定成功/无效；
    4. 生成的批处理包含 NTP 源与计划任务名（供人工核对）。

    cd D:\\WwxAutoSchedule
    python tests\\test_time_sync.py -v
"""

import os
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "Schedule7.5"))
os.environ["APPDATA"] = tempfile.mkdtemp(prefix="wwx-timesync-")

import utils.time_sync as ts  # noqa: E402

IS_WIN = sys.platform == "win32"


@unittest.skipUnless(IS_WIN, "仅 Windows")
class TimeSyncTests(unittest.TestCase):
    def test_already_ok(self):
        with mock.patch.object(ts, "current_skew", return_value=(12.0, "x", 0)):
            r = ts.ensure_time_sane()
        self.assertTrue(r["ok"])
        self.assertEqual(r["reason"], "already_ok")

    def test_no_network_time(self):
        with mock.patch.object(ts, "current_skew", return_value=(None, "", None)):
            r = ts.ensure_time_sane()
        self.assertFalse(r["ok"])
        self.assertEqual(r["reason"], "no_network_time")

    def test_no_admin_is_quiet(self):
        with mock.patch.object(ts, "current_skew", return_value=(86400.0, "x", 0)), \
             mock.patch.object(ts, "is_admin", return_value=False):
            r = ts.sync_system_time(allow_uac=False)
        self.assertFalse(r["ok"])
        self.assertEqual(r["reason"], "no_admin")

    def test_admin_sync_ok(self):
        with mock.patch.object(ts, "current_skew", side_effect=[(86400.0, "x", 0), (5.0, "x", 0)]), \
             mock.patch.object(ts, "is_admin", return_value=True), \
             mock.patch.object(ts, "_resync_once", return_value=(True, "ok")), \
             mock.patch.object(ts.time, "sleep", lambda *_: None):
            r = ts.sync_system_time()
        self.assertTrue(r["ok"])
        self.assertEqual(r["reason"], "synced")

    def test_admin_sync_no_effect(self):
        # w32tm 返回 0 但时间没变 —— 必须靠复核判定失败
        with mock.patch.object(ts, "current_skew", side_effect=[(86400.0, "x", 0), (86000.0, "x", 0)]), \
             mock.patch.object(ts, "is_admin", return_value=True), \
             mock.patch.object(ts, "_resync_once", return_value=(True, "exit 0")), \
             mock.patch.object(ts.time, "sleep", lambda *_: None):
            r = ts.sync_system_time()
        self.assertFalse(r["ok"])
        self.assertEqual(r["reason"], "sync_no_effect")

    def test_generated_bat(self):
        path = ts._ensure_sync_bat()
        self.assertTrue(os.path.exists(path))
        with open(path, "r", encoding="mbcs") as f:
            text = f.read()
        self.assertIn("w32tm /resync /force", text)
        self.assertIn("time.windows.com", text)

    def test_generated_install_bat(self):
        path = ts._ensure_install_bat()
        self.assertTrue(os.path.exists(path))
        with open(path, "r", encoding="mbcs") as f:
            text = f.read()
        self.assertIn(ts.TASK_NAME, text)
        self.assertIn("/ru SYSTEM", text)

    def test_shell_quote_smoke(self):
        # 只验证命令拼得出来，不真的执行
        self.assertIsInstance(ts.PEERS, str)
        self.assertIn("0x9", ts.PEERS)


if __name__ == "__main__":
    unittest.main(verbosity=2)
