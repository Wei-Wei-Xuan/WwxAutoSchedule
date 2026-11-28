"""
tests/smoke_github_updater.py - GitHub 调度层的无头冒烟（真 QThread，假网络）

它验证的是接线，不是网络：
    1. GitHubUpdater 能在 QCoreApplication 里构造、start_auto 能挂定时器；
    2. check_now(manual=True) 会真的开线程、走信号回到主线程；
    3. 发现新版本 → 占位 _begin_update → 起下载线程；
    4. 下载失败（假地址）不会把状态卡死（is_updating 回到 False）。

    cd D:\\WwxAutoSchedule
    python tests\\smoke_github_updater.py
"""

import os
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "Schedule7.5"))
os.environ["APPDATA"] = tempfile.mkdtemp(prefix="wwx-ghsmoke-")

from PyQt5.QtCore import QCoreApplication  # noqa: E402

import update.github_updater as gu  # noqa: E402
from core.config_manager import ConfigManager  # noqa: E402
from update.github_source import ReleaseInfo  # noqa: E402
from update.updater import Updater  # noqa: E402

FAILED = []


def check(name, cond, detail=""):
    if cond:
        print(f"[PASS] {name}")
    else:
        print(f"[FAIL] {name} {detail}")
        FAILED.append(name)


def main():
    app = QCoreApplication.instance() or QCoreApplication([])
    cfg = ConfigManager()
    cfg.set_github_update(enabled=True, mode="download_only", segments=2,
                          last_check_at="", skipped_version="")

    fake = ReleaseInfo(
        version="99.9", tag="v99.9", asset_name="update_v99.9.zip", asset_id=1,
        asset_url="http://127.0.0.1:1/repos/o/r/releases/assets/1",
        browser_url="", sha256="a" * 64, size=4096, notes="", published_at="",
    )

    # 假网络：查版本成功；校时直接返回正常
    gu.fetch_latest = lambda repo, **kw: fake
    gu.ensure_time_sane = lambda **kw: {"ok": True, "reason": "already_ok"}

    updater = Updater()
    gh = gu.GitHubUpdater(updater, cfg)

    events = {"check": [], "failed": []}
    gh.check_finished.connect(lambda ok, msg: events["check"].append((ok, msg)))
    gh.failed.connect(lambda msg: events["failed"].append(msg))

    gh.start_auto()
    check("start_auto 挂上定时器", gh._timer.isActive())

    gh.check_now(manual=True)
    deadline = time.time() + 20
    while time.time() < deadline and not events["check"]:
        app.processEvents()
        time.sleep(0.05)

    check("检查结果通过信号回到主线程", bool(events["check"]), str(events))
    if events["check"]:
        ok, msg = events["check"][0]
        check("识别为发现新版本", ok is True, msg)

    # 等下载线程启动并失败（假地址会连接失败）
    deadline = time.time() + 25
    while time.time() < deadline:
        app.processEvents()
        time.sleep(0.05)
        if events["failed"] and not updater.is_updating():
            break

    check("下载失败有回调", bool(events["failed"]), str(events))
    check("失败后状态复位（is_updating=False）", updater.is_updating() is False)
    check("失败后仍会安排下一次检查", gh._timer.isActive())

    gh.stop()
    print()
    if FAILED:
        print("FAILED:", FAILED)
        sys.exit(1)
    print("ALL PASS")


if __name__ == "__main__":
    main()
