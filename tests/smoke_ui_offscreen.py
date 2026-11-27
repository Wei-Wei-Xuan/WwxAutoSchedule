"""
tests/smoke_ui_offscreen.py - UI 装配冒烟（L2）

用 Qt 的 offscreen 平台把管理员窗口、反馈窗口真正构造出来（不显示、不弹窗），
验证网络重写后 UI 侧的信号连接、消息存储、广播对象引用都还对得上。

    cd D:\\WwxAutoSchedule
    python tests\\smoke_ui_offscreen.py

退出码 0 = 两个窗口都能正常构造与退出。
"""

import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "Schedule7.5"))

os.environ["QT_QPA_PLATFORM"] = "offscreen"
_TMP = tempfile.mkdtemp(prefix="wwx-ui-smoke-")
os.environ["APPDATA"] = _TMP
os.environ["WWX_LAN_UDP_PORT"] = "19465"
os.environ["WWX_LAN_API_PORT"] = "19466"
os.environ["WWX_LAN_FILE_PORT"] = "19467"

from PyQt5.QtCore import QTimer  # noqa: E402
from PyQt5.QtWidgets import QApplication  # noqa: E402

app = QApplication(sys.argv)

failures = []


def check(name, fn):
    try:
        obj = fn()
        print(f"[PASS] {name}")
        return obj
    except Exception as e:
        import traceback
        traceback.print_exc()
        print(f"[FAIL] {name}: {e}")
        failures.append(name)
        return None


def build_admin():
    from ui.admin_window import AdminWindow
    win = AdminWindow(None)
    win.show()
    return win


def build_feedback():
    from ui.feedback_window import FeedbackWindow
    win = FeedbackWindow()
    win.show()
    return win


def main():
    admin = check("管理员窗口构造", build_admin)
    feedback = check("反馈窗口构造", build_feedback)

    # 让事件循环跑 2 秒：处理网络线程的 Qt 排队信号，暴露跨线程问题
    QTimer.singleShot(2000, app.quit)
    app.exec_()

    for win in (admin, feedback):
        if win is not None:
            try:
                win.close()
            except Exception:
                pass

    print()
    if failures:
        print(f"FAILED: {failures}")
        return 1
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    try:
        code = main()
    finally:
        shutil.rmtree(_TMP, ignore_errors=True)
    sys.exit(code)
