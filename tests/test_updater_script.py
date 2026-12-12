"""
tests/test_updater_script.py - 更新脚本 L2 测试（不打包、不动真程序）

验证由 updater 生成的 `_updater.py`：
1. 原子替换：旧目录 -> _old，新目录 -> 目标目录，旧文件消失、新文件出现；
2. 写 applied.json（新版本启动时据此更新 app_version）；
3. 新目录缺少 main.exe 时**拒绝替换**（保护现场，不做破坏性覆盖）；
4. 替换失败时回滚（用只读/占用文件模拟）。

做法：把 frozen 强制为 True、parent_pid=0（跳过等待），在临时目录里跑真脚本。
`main.exe` 用假文件，脚本最后启动它会失败——这是预期，脚本自己捕获并记日志。

    cd D:\\WwxAutoSchedule
    python tests\\test_updater_script.py -v
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "Schedule7.5"))

_TMP = tempfile.mkdtemp(prefix="wwx-updscript-")
os.environ["APPDATA"] = _TMP

from PyQt5.QtCore import QCoreApplication  # noqa: E402

_app = QCoreApplication.instance() or QCoreApplication([])

from update.updater import Updater  # noqa: E402


class UpdaterScriptTests(unittest.TestCase):
    def setUp(self):
        self.work = tempfile.mkdtemp(prefix="upd-", dir=_TMP)
        self.target = os.path.join(self.work, "app")
        self.new = os.path.join(self.work, "new")
        os.makedirs(self.target)
        os.makedirs(self.new)
        with open(os.path.join(self.target, "main.exe"), "w") as f:
            f.write("old")
        with open(os.path.join(self.target, "old_only.txt"), "w") as f:
            f.write("old")
        with open(os.path.join(self.new, "main.exe"), "w") as f:
            f.write("new")
        with open(os.path.join(self.new, "new_only.txt"), "w") as f:
            f.write("new")
        self.updater = Updater()
        # 同一进程内多个用例共用 UPDATE_DIR，清掉上一用例留下的标记
        for name in ("applied.json", "_updater.py", "updater.log",
                     "meta.json", "install_attempts.json", "last_failure.json"):
            path = os.path.join(self.updater.UPDATE_DIR, name)
            if os.path.exists(path):
                os.remove(path)
        for name in os.listdir(self.updater.UPDATE_DIR):
            if name.startswith("update_v") and ".zip" in name:
                try:
                    os.remove(os.path.join(self.updater.UPDATE_DIR, name))
                except Exception:
                    pass

    def tearDown(self):
        shutil.rmtree(self.work, ignore_errors=True)

    def _run(self, version="9.9.9"):
        script = self.updater._render_updater_script(
            self.target, os.path.join(self.target, "main.exe"), self.new,
            version, parent_pid=0, frozen=True,
        )
        path = os.path.join(self.work, "_updater.py")
        with open(path, "w", encoding="utf-8") as f:
            f.write(script)
        proc = subprocess.run([sys.executable, path], capture_output=True,
                              text=True, timeout=120, encoding="utf-8", errors="replace")
        return proc, self.updater

    def test_atomic_replace_and_applied_json(self):
        proc, _ = self._run()
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

        self.assertTrue(os.path.isfile(os.path.join(self.target, "new_only.txt")))
        self.assertFalse(os.path.exists(os.path.join(self.target, "old_only.txt")))

        applied = os.path.join(self.updater.UPDATE_DIR, "applied.json")
        self.assertTrue(os.path.isfile(applied))
        with open(applied, "r", encoding="utf-8") as f:
            data = json.load(f)
        self.assertEqual(data["version"], "9.9.9")

    def test_cleanup_leftovers(self):
        old_dir = self.target + "_old_20260101120000"
        new_dir = self.target + "_new"
        os.makedirs(old_dir)
        os.makedirs(new_dir)
        # 让 cleanup 以 self.target 为"当前程序目录"
        self.updater._get_exe_dir = lambda: self.target
        removed = self.updater.cleanup_leftovers()
        self.assertGreaterEqual(removed, 2)
        self.assertFalse(os.path.exists(old_dir))
        self.assertFalse(os.path.exists(new_dir))

    def test_missing_main_exe_aborts_without_damage(self):
        os.remove(os.path.join(self.new, "main.exe"))
        proc, _ = self._run("9.9.8")
        self.assertEqual(proc.returncode, 0)
        # 中文日志受控制台代码页影响，这里只断言行为：拒绝替换、目标目录原封不动
        with open(os.path.join(self.updater.UPDATE_DIR, "updater.log"), "rb") as f:
            self.assertIn(b"main.exe", f.read())
        # 目标目录必须原封不动
        self.assertTrue(os.path.isfile(os.path.join(self.target, "old_only.txt")))
        self.assertFalse(os.path.exists(os.path.join(self.target, "new_only.txt")))
        self.assertFalse(os.path.exists(os.path.join(self.updater.UPDATE_DIR, "applied.json")))

    def test_applied_version_readback(self):
        applied = os.path.join(self.updater.UPDATE_DIR, "applied.json")
        with open(applied, "w", encoding="utf-8") as f:
            json.dump({"version": "8.8.8", "ts": "t"}, f)
        version = self.updater.apply_pending_version()
        self.assertEqual(version, "8.8.8")
        self.assertFalse(os.path.exists(applied))
        from core.config_manager import ConfigManager
        self.assertEqual(ConfigManager().get_app_version(), "8.8.8")

    # ---------------- 8.0：无限重启的回归测试 ----------------
    def _write_local_package(self, version="9.9.9"):
        import hashlib
        zip_path = os.path.join(self.updater.UPDATE_DIR, f"update_v{version}.zip")
        with open(zip_path, "wb") as f:
            f.write(b"payload")
        sha = hashlib.sha256(b"payload").hexdigest()
        meta = {
            "version": version,
            "zip_name": os.path.basename(zip_path),
            "sha256": sha,
            "size": 7,
        }
        with open(os.path.join(self.updater.UPDATE_DIR, "meta.json"), "w", encoding="utf-8") as f:
            json.dump(meta, f)
        return zip_path

    def test_attempt_limit_quarantines_package(self):
        """连续失败达到上限后必须停止重试，否则重启→安装→失败会无限循环。"""
        from core.config_manager import ConfigManager
        ConfigManager().set_app_version("0.0.0")
        zip_path = self._write_local_package("9.9.9")
        with open(self.updater._attempts_path, "w", encoding="utf-8") as f:
            json.dump({"version": "9.9.9", "count": 2}, f)

        self.assertFalse(self.updater.check_for_updates_local())
        self.assertFalse(os.path.exists(zip_path))
        self.assertFalse(os.path.exists(os.path.join(self.updater.UPDATE_DIR, "meta.json")))
        names = os.listdir(self.updater.UPDATE_DIR)
        self.assertTrue(any(n.startswith("update_v9.9.9.zip.failed_") for n in names), names)
        self.assertFalse(os.path.exists(self.updater._attempts_path))

    def test_unwritable_install_dir_bumps_attempts(self):
        """Program Files 这类不可写目录：不启动更新线程，记一次失败。"""
        from core.config_manager import ConfigManager
        ConfigManager().set_app_version("0.0.0")
        zip_path = self._write_local_package("9.9.9")
        self.updater.install_dir_writable = lambda: False

        self.assertFalse(self.updater.check_for_updates_local())
        with open(self.updater._attempts_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        self.assertEqual(data["version"], "9.9.9")
        self.assertEqual(data["count"], 1)
        self.assertTrue(os.path.exists(zip_path), "第一次失败应保留包，方便重试")

    def test_apply_pending_cleans_meta_zip_attempts(self):
        """新版本确认生效后必须清掉 meta/更新包/尝试次数，否则下次启动还会再装一次。"""
        from core.config_manager import ConfigManager
        ConfigManager().set_app_version("0.0.0")
        zip_path = self._write_local_package("9.9.9")
        with open(self.updater._attempts_path, "w", encoding="utf-8") as f:
            json.dump({"version": "9.9.9", "count": 1}, f)
        applied = os.path.join(self.updater.UPDATE_DIR, "applied.json")
        with open(applied, "w", encoding="utf-8") as f:
            json.dump({"version": "9.9.9", "ts": "t"}, f)

        self.assertEqual(self.updater.apply_pending_version(), "9.9.9")
        self.assertFalse(os.path.exists(applied))
        self.assertFalse(os.path.exists(zip_path))
        self.assertFalse(os.path.exists(os.path.join(self.updater.UPDATE_DIR, "meta.json")))
        self.assertFalse(os.path.exists(self.updater._attempts_path))
        self.assertEqual(ConfigManager().get_app_version(), "9.9.9")

    def test_failure_notice_roundtrip(self):
        path = os.path.join(self.updater.UPDATE_DIR, "last_failure.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"version": "9.9.9", "reason": "no write"}, f)
        notice = self.updater.consume_failure_notice()
        self.assertEqual(notice["version"], "9.9.9")
        self.assertFalse(os.path.exists(path))
        self.assertIsNone(self.updater.consume_failure_notice())

    def test_install_dir_writable_probe(self):
        self.updater._get_exe_dir = lambda: self.target
        self.assertTrue(self.updater.install_dir_writable())

        blocker = os.path.join(self.work, "iam_a_file")
        with open(blocker, "w") as f:
            f.write("x")
        self.updater._get_exe_dir = lambda: os.path.join(blocker, "app")
        self.assertFalse(self.updater.install_dir_writable())

    def test_script_starts_old_app_with_skip_flag(self):
        script = self.updater._render_updater_script(
            self.target, os.path.join(self.target, "main.exe"), self.new,
            "9.9.9", parent_pid=0, frozen=True,
        )
        self.assertIn("--skip-auto-update", script)
        self.assertIn("write_failure", script)
        self.assertIn("skip_update=True", script)

    def test_replace_failure_writes_notice_and_keeps_target(self):
        """替换失败时必须留现场 + 写失败提示，重启的旧版本才能不再立刻重试。"""
        # 让暂存目录名被一个普通文件占住，stage_new_version 必然失败
        blocker = self.target + "_new"
        with open(blocker, "w") as f:
            f.write("blocker")

        proc, _ = self._run("9.9.7")
        self.assertEqual(proc.returncode, 0)

        # 目标目录原封不动，没有 applied.json
        self.assertTrue(os.path.isfile(os.path.join(self.target, "old_only.txt")))
        self.assertFalse(os.path.exists(os.path.join(self.target, "new_only.txt")))
        self.assertFalse(os.path.exists(os.path.join(self.updater.UPDATE_DIR, "applied.json")))

        notice_path = os.path.join(self.updater.UPDATE_DIR, "last_failure.json")
        self.assertTrue(os.path.isfile(notice_path))
        with open(notice_path, "r", encoding="utf-8") as f:
            notice = json.load(f)
        self.assertEqual(notice["version"], "9.9.7")
        self.assertIn("替换", notice["reason"])


if __name__ == "__main__":
    try:
        unittest.main(verbosity=2)
    finally:
        shutil.rmtree(_TMP, ignore_errors=True)
