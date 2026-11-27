"""
tests/smoke_network_manager.py - 装配层冒烟测试（L2）

比 test_lan_network.py 更接近真实启动：直接构造 NetworkManager 单例，
验证 BroadcastServer / MessageServer / FileServer 三条服务能在同一进程里装配起来，
消息能落库（messages.db），文件服务能自检，URL 拼接正确。

不启动 Qt 窗口；使用独立端口（19355-19357）与临时 APPDATA，避免影响正在运行的程序。

    cd D:\\WwxAutoSchedule
    python tests\\smoke_network_manager.py
"""

import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "Schedule7.5"))

_TMP = tempfile.mkdtemp(prefix="wwx-net-smoke-")
os.environ["APPDATA"] = _TMP
os.environ["WWX_LAN_UDP_PORT"] = "19355"
os.environ["WWX_LAN_API_PORT"] = "19356"
os.environ["WWX_LAN_FILE_PORT"] = "19357"

from PyQt5.QtCore import QCoreApplication  # noqa: E402

app = QCoreApplication.instance() or QCoreApplication([])

from network.network_manager import NetworkManager  # noqa: E402
from network.protocol import Message, MessageType  # noqa: E402

failures = []


def check(name, condition, detail=""):
    status = "PASS" if condition else "FAIL"
    print(f"[{status}] {name}" + (f"  ({detail})" if detail else ""))
    if not condition:
        failures.append(name)


def main():
    nm = NetworkManager()

    status = nm.get_status()
    print("网络状态：", status)
    check("UDP 广播在运行", status["broadcast_running"])
    check("消息服务在运行", status["message_running"])
    check("本机 ID 合法", "@" in status["my_id"], status["my_id"])
    check("本机 IP 可用", status["ip"] != "127.0.0.1", status["ip"])

    check("文件服务按需启动 + 自检", nm.ensure_file_server())
    url = nm.get_file_server_url()
    check("下载 URL 使用正确端口", ":19357/" in url, url)

    # 发给自己：走 send_message -> message_received -> 自动落库
    msg = Message.create(MessageType.MESSAGE, nm.get_my_id(), nm.get_my_name(),
                         nm.get_my_id(), "smoke-payload")
    check("自发消息返回 True", nm.send_message(msg) is True)

    from admin.message_store import MessageStore
    rows = MessageStore().get_messages(nm.get_my_id(), nm.get_my_id(), limit=10)
    check("消息已落库", any(r["message_id"] == msg.message_id for r in rows),
          f"{len(rows)} 条")

    # 离线目标：应进入发件箱而不是丢掉
    before = nm.message_server.outbox_size()
    offline = Message.create(MessageType.MESSAGE, nm.get_my_id(), nm.get_my_name(),
                             "不存在的班级@NOBODY", "queued")
    nm.send_message(offline)
    check("离线消息进入发件箱", nm.message_server.outbox_size() == before + 1,
          f"{nm.message_server.outbox_size()} 条")

    # 管理员配置同步：管理员窗口走 send_message(HTTP)，接收端必须应用
    # （这里直接喂给接收路径，等价于另一台机器 POST 过来）
    my_id = nm.get_my_id()
    admin_id = "管理班级@PC-ADMIN"
    confirm = Message.create(MessageType.ADMIN_SET_CONFIRM, admin_id, "管理班级", "all",
                             {"admin_id": admin_id, "admin_ip": "192.168.1.200",
                              "config_version": 1})
    nm.message_server._on_http_message(confirm.to_dict(), "192.168.1.200")
    check("设置管理员经消息路径生效",
          nm.client_mgr.get_primary_admin() is not None
          and nm.client_mgr.get_primary_admin().id == admin_id)

    from core.config_manager import ConfigManager
    check("管理员配置已落盘",
          ConfigManager().get_manual_admin().get("admin_id") == admin_id)

    unset = Message.create(MessageType.ADMIN_UNSET, admin_id, "管理班级", "all", {})
    nm.message_server._on_http_message(unset.to_dict(), "192.168.1.200")
    check("取消管理员经消息路径生效", nm.client_mgr.get_primary_admin() is None)
    check("管理员配置已清除", not ConfigManager().get_manual_admin().get("is_set"))

    nm.stop()
    check("停止后消息服务关闭", not nm.message_server.is_running())
    check("停止后文件服务关闭", not nm.file_server.is_running())

    print()
    if failures:
        print(f"FAILED: {len(failures)} 项 -> {failures}")
        return 1
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    try:
        code = main()
    finally:
        shutil.rmtree(_TMP, ignore_errors=True)
    sys.exit(code)
