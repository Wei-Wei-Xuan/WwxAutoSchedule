"""
tests/e2e_two_nodes.py - 双进程联调（L2+，不需要第二台电脑）

父进程拉起两个独立 Python 进程，每个进程跑真实的 NetworkManager：
    节点 A（收）：一年一班，监听自己的 HTTP 端口
    节点 B（发）：一年二班，通过 UDP 发现 A，然后 HTTP 投递一条消息

验证链路：UDP 广播发现 -> ClientManager 在线表 -> HTTP POST -> 消息落库/信号

运行：
    cd D:\\WwxAutoSchedule
    python tests\\e2e_two_nodes.py

退出码 0 = 通过。整个过程约 15~25 秒。
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "Schedule7.5")

UDP_PORT = 19455
API_A, API_B = 19456, 19457
FILE_A, FILE_B = 19458, 19459


# ============================================================================
# 子进程：一个真实的网络节点
# ============================================================================
def run_node(args):
    name = args["name"]
    role = args["role"]
    out_path = args["out"]
    peer_class = args.get("peer")
    timeout = float(args.get("timeout", 25))

    appdata = args["appdata"]
    os.environ["APPDATA"] = appdata
    os.environ["WWX_LAN_UDP_PORT"] = str(UDP_PORT)
    os.environ["WWX_LAN_API_PORT"] = str(API_A if role == "recv" else API_B)
    os.environ["WWX_LAN_FILE_PORT"] = str(FILE_A if role == "recv" else FILE_B)

    sys.path.insert(0, SRC)
    from PyQt5.QtCore import QCoreApplication
    app = QCoreApplication([])

    from network.client_manager import ClientManager
    from network.network_manager import NetworkManager
    from network.protocol import Message, MessageType, Protocol
    from core.config_manager import ConfigManager

    ConfigManager().update({"class_name": name})
    cm = ClientManager()
    cm.set_class_name(name)

    nm = NetworkManager()
    my_id = nm.get_my_id()
    peer_id = Protocol.get_local_id(peer_class) if peer_class else ""

    received = []
    nm.message_received.connect(lambda m: received.append(
        {"type": m.type, "sender": m.sender_id, "content": m.content}))

    result = {"role": role, "my_id": my_id, "peer_id": peer_id,
              "peer_found": False, "received": received}

    deadline = time.time() + timeout
    while time.time() < deadline:
        app.processEvents()
        if peer_id:
            peer = cm.get_client(peer_id)
            if peer and peer.is_online:
                result["peer_found"] = True
                break
        else:
            others = [c for c in cm.get_online_clients() if c.id != my_id]
            if others:
                result["peer_found"] = True
                break
        time.sleep(0.1)

    if role == "send" and result["peer_found"]:
        msg = Message.create(MessageType.MESSAGE, my_id, name, peer_id,
                             f"e2e-from-{name}")
        result["send_ok"] = nm.send_message(msg)
        # 给对端 2 秒收包
        end = time.time() + 2.5
        while time.time() < end:
            app.processEvents()
            time.sleep(0.1)
    elif role == "recv":
        # 已发现对端后继续等消息
        end = time.time() + 8
        while time.time() < end and not received:
            app.processEvents()
            time.sleep(0.1)

    result["received"] = received
    nm.stop()
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    return 0


# ============================================================================
# 父进程：编排
# ============================================================================
def main():
    tmp = tempfile.mkdtemp(prefix="wwx-e2e-")
    out_a = os.path.join(tmp, "a.json")
    out_b = os.path.join(tmp, "b.json")
    logs = []

    def env_for(api_port):
        env = dict(os.environ)
        env["PYTHONIOENCODING"] = "utf-8"
        return env

    def spawn(role, name, out, peer=None):
        cmd = [sys.executable, os.path.abspath(__file__), "--node",
               "--name", name, "--role", role, "--out", out,
               "--appdata", tmp,
               "--timeout", "20"]
        if peer:
            cmd += ["--peer", peer]
        log = open(os.path.join(tmp, f"{role}.log"), "w", encoding="utf-8")
        logs.append(log)
        return subprocess.Popen(cmd, cwd=ROOT, env=env_for(API_A),
                                stdout=log, stderr=subprocess.STDOUT)

    try:
        a = spawn("recv", "一年一班", out_a)
        time.sleep(2.0)
        b = spawn("send", "一年二班", out_b, peer="一年一班")

        for proc in (a, b):
            try:
                proc.wait(timeout=45)
            except subprocess.TimeoutExpired:
                proc.kill()

        data_a = _read(out_a)
        data_b = _read(out_b)

        checks = []
        checks.append(("A 节点启动", bool(data_a.get("my_id"))))
        checks.append(("B 节点启动", bool(data_b.get("my_id"))))
        checks.append(("B 通过 UDP 发现 A", bool(data_b.get("peer_found"))))
        checks.append(("A 通过 UDP 发现 B", bool(data_a.get("peer_found"))))
        checks.append(("B 发送成功", bool(data_b.get("send_ok"))))
        recv = data_a.get("received") or []
        checks.append(("A 收到 B 的消息", any(
            r.get("sender", "").startswith("一年二班@") and "e2e-from" in str(r.get("content"))
            for r in recv)))

        failed = []
        for label, ok in checks:
            print(f"[{'PASS' if ok else 'FAIL'}] {label}")
            if not ok:
                failed.append(label)

        if failed:
            print("\n---- 子进程日志 ----")
            for name in ("recv", "send"):
                path = os.path.join(tmp, f"{name}.log")
                if os.path.exists(path):
                    print(f"---- {name}.log ----")
                    with open(path, "r", encoding="utf-8") as f:
                        print(f.read()[-4000:])
            return 1
        print("\nALL PASS")
        return 0
    finally:
        for log in logs:
            try:
                log.close()
            except Exception:
                pass
        shutil.rmtree(tmp, ignore_errors=True)


def _read(path):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


if __name__ == "__main__":
    if "--node" in sys.argv:
        ns = {}
        argv = sys.argv[sys.argv.index("--node") + 1:]
        i = 0
        while i < len(argv):
            key = argv[i].lstrip("-").replace("-", "_")
            val = argv[i + 1]
            ns[key] = val
            i += 2
        sys.exit(run_node(ns))
    sys.exit(main())
