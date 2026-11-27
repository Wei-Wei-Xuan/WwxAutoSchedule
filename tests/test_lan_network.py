"""
tests/test_lan_network.py - T4 局域网通信模块 L2 无头测试

覆盖：
1. HTTP 服务：健康检查、消息投递、404、路径穿越；
2. 文件服务：Range（a-b / a- / -n / 越界）、ETag/304、HEAD；
3. 断点续传：.part 续传、哈希强校验、416 越界自愈；
4. 发件箱：落盘/重载、退避、成功出队；
5. 消息层：投递成功、去重、离线入队后补发；
6. 发现层：ANNOUNCE 上下线、管理员配置同步/清除；
7. 更新器：并发去重、版本冷却、zip 展平、zip-slip 拒绝。

运行（注意：会占用 19345/19346/19347 与随机高位端口）：
    cd D:\\WwxAutoSchedule
    python tests\\test_lan_network.py -v
"""

import hashlib
import json
import os
import random
import shutil
import socket
import sys
import tempfile
import time
import unittest
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "Schedule7.5")
sys.path.insert(0, SRC)

# 测试隔离：必须在 import 项目模块之前设置
_TMP = tempfile.mkdtemp(prefix="wwx-lan-test-")
os.environ["APPDATA"] = _TMP
os.environ.setdefault("WWX_LAN_UDP_PORT", "19345")
os.environ.setdefault("WWX_LAN_API_PORT", "19346")
os.environ.setdefault("WWX_LAN_FILE_PORT", "19347")

from PyQt5.QtCore import QCoreApplication  # noqa: E402

_app = QCoreApplication.instance() or QCoreApplication([])

import requests  # noqa: E402

from network import netinfo  # noqa: E402
from network.client_manager import ClientManager  # noqa: E402
from network.http_server import LanHttpServer  # noqa: E402
from network.outbox import Outbox  # noqa: E402
from network.protocol import Message, MessageType  # noqa: E402


def _sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _free_port() -> int:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


class FakeWorker:
    """替身：只实现 updater 用到的两个信号与取消标志"""

    def __init__(self):
        self.progress_values = []
        self.statuses = []
        self._cancel = False
        outer = self

        class _Sig:
            def emit(self, *args):
                pass

        self.progress = _Sig()
        self.status = _Sig()
        self.progress.emit = lambda a, b: outer.progress_values.append((a, b))
        self.status.emit = lambda msg: outer.statuses.append(msg)


class HttpServerTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="http-")
        self.payload = os.urandom(300 * 1024)
        self.file_path = os.path.join(self.dir, "pkg.bin")
        with open(self.file_path, "wb") as f:
            f.write(self.payload)
        self.received = []
        self.server = LanHttpServer(
            0, "test",
            file_root=self.dir,
            message_handler=self._on_message,
            health_provider=lambda: {"ok": True, "marker": "hello"},
        )
        self.assertTrue(self.server.start())
        self.base = f"http://127.0.0.1:{self.server.port}"

    def tearDown(self):
        self.server.stop()
        shutil.rmtree(self.dir, ignore_errors=True)

    def _on_message(self, data, ip):
        self.received.append(data)
        return {"ok": True, "id": data.get("message_id")}

    def test_health(self):
        resp = requests.get(f"{self.base}/api/health", timeout=5)
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.json()["ok"])
        self.assertEqual(resp.json()["marker"], "hello")

    def test_post_message(self):
        body = {"type": "message", "sender_id": "a@pc", "sender_name": "A",
                "target_id": "b@pc", "content": "hi", "timestamp": "t", "message_id": "m1"}
        resp = requests.post(f"{self.base}/api/message", json=body, timeout=5)
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.json()["ok"])
        self.assertEqual(len(self.received), 1)
        self.assertEqual(self.received[0]["message_id"], "m1")

    def test_bad_json(self):
        resp = requests.post(f"{self.base}/api/message", data=b"{not json", timeout=5)
        self.assertEqual(resp.status_code, 400)

    def test_404(self):
        self.assertEqual(requests.get(f"{self.base}/nope", timeout=5).status_code, 404)
        self.assertEqual(requests.get(f"{self.base}/files/missing.bin", timeout=5).status_code, 404)

    def test_path_traversal(self):
        secret = os.path.join(_TMP, "secret.txt")
        with open(secret, "w") as f:
            f.write("secret")
        resp = requests.get(f"{self.base}/files/..%2Fsecret.txt", timeout=5)
        self.assertIn(resp.status_code, (403, 404))

    def test_range_a_b(self):
        resp = requests.get(f"{self.base}/files/pkg.bin",
                            headers={"Range": "bytes=100-199"}, timeout=5)
        self.assertEqual(resp.status_code, 206)
        self.assertEqual(resp.content, self.payload[100:200])
        self.assertEqual(resp.headers["Content-Range"], f"bytes 100-199/{len(self.payload)}")
        self.assertEqual(resp.headers["Accept-Ranges"], "bytes")

    def test_range_open_ended(self):
        start = len(self.payload) - 500
        resp = requests.get(f"{self.base}/files/pkg.bin",
                            headers={"Range": f"bytes={start}-"}, timeout=5)
        self.assertEqual(resp.status_code, 206)
        self.assertEqual(resp.content, self.payload[start:])

    def test_range_suffix(self):
        resp = requests.get(f"{self.base}/files/pkg.bin",
                            headers={"Range": "bytes=-400"}, timeout=5)
        self.assertEqual(resp.status_code, 206)
        self.assertEqual(resp.content, self.payload[-400:])

    def test_range_out_of_bounds(self):
        resp = requests.get(f"{self.base}/files/pkg.bin",
                            headers={"Range": f"bytes={len(self.payload)}-"}, timeout=5)
        self.assertEqual(resp.status_code, 416)
        self.assertIn("bytes */", resp.headers.get("Content-Range", ""))

    def test_head(self):
        resp = requests.head(f"{self.base}/files/pkg.bin", timeout=5)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(int(resp.headers["Content-Length"]), len(self.payload))
        self.assertEqual(resp.content, b"")

    def test_etag_304(self):
        first = requests.get(f"{self.base}/files/pkg.bin", timeout=5)
        etag = first.headers["ETag"]
        second = requests.get(f"{self.base}/files/pkg.bin",
                              headers={"If-None-Match": etag}, timeout=5)
        self.assertEqual(second.status_code, 304)

    def test_index(self):
        resp = requests.get(f"{self.base}/", timeout=5)
        self.assertEqual(resp.status_code, 200)
        names = [f["name"] for f in resp.json()["files"]]
        self.assertIn("pkg.bin", names)

    def test_legacy_root_file_route(self):
        """旧版客户端下载 URL 是 /<zip_name>，没有 /files/ 前缀"""
        resp = requests.get(f"{self.base}/pkg.bin", timeout=5)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.content, self.payload)

        ranged = requests.get(f"{self.base}/pkg.bin",
                              headers={"Range": "bytes=0-9"}, timeout=5)
        self.assertEqual(ranged.status_code, 206)
        self.assertEqual(ranged.content, self.payload[:10])


class NetinfoTests(unittest.TestCase):
    def test_compute_broadcast(self):
        self.assertEqual(netinfo.compute_broadcast("192.168.1.10", "255.255.255.0"),
                         "192.168.1.255")
        self.assertEqual(netinfo.compute_broadcast("10.1.2.3", "255.255.0.0"),
                         "10.1.255.255")
        self.assertEqual(netinfo.compute_broadcast("172.16.5.4", "255.255.240.0"),
                         "172.16.15.255")

    def test_prefix_roundtrip(self):
        for prefix in (8, 16, 22, 24, 25):
            self.assertEqual(netinfo.mask_to_prefix(netinfo.prefix_to_mask(prefix)), prefix)

    def test_primary_ip(self):
        ip = netinfo.get_primary_ip()
        self.assertEqual(ip.count("."), 3)

    def test_targets(self):
        targets = netinfo.get_broadcast_targets()
        self.assertIn("255.255.255.255", targets)
        self.assertTrue(all(t.count(".") == 3 for t in targets))

    def test_ip_for_peer(self):
        # 任意对端都应返回本机某个可用地址，不能是空
        self.assertTrue(netinfo.get_ip_for_peer("10.0.0.1"))


class OutboxTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="outbox-")
        self.path = os.path.join(self.dir, "outbox.json")

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def _msg(self, mid="m1"):
        return {"type": "message", "sender_id": "a", "sender_name": "A",
                "target_id": "b", "content": "x", "timestamp": "t", "message_id": mid}

    def test_enqueue_persist_reload(self):
        box = Outbox(self.path)
        self.assertTrue(box.enqueue(self._msg(), "b@pc"))
        self.assertEqual(box.size(), 1)
        again = Outbox(self.path)
        self.assertEqual(again.size(), 1)

    def test_dedup_same_key(self):
        box = Outbox(self.path)
        box.enqueue(self._msg(), "b@pc")
        box.enqueue(self._msg(), "b@pc")
        self.assertEqual(box.size(), 1)

    def test_due_and_mark_sent(self):
        box = Outbox(self.path)
        box.enqueue(self._msg(), "b@pc", delay=0)
        due = box.due()
        self.assertEqual(len(due), 1)
        box.mark_sent(due[0])
        self.assertEqual(box.size(), 0)
        self.assertEqual(box.due(), [])

    def test_backoff_delays(self):
        box = Outbox(self.path)
        box.enqueue(self._msg(), "b@pc", delay=0)
        entry = box.due()[0]
        box.mark_failed(entry)
        self.assertEqual(box.size(), 1)
        self.assertEqual(box.due(), [])       # 退避中，不该立刻到期
        entry.next_try = 0
        self.assertEqual(len(box.due()), 1)

    def test_corrupt_file_recovers(self):
        with open(self.path, "w", encoding="utf-8") as f:
            f.write("{broken")
        box = Outbox(self.path)
        self.assertEqual(box.size(), 0)
        box.enqueue(self._msg(), "b@pc")
        self.assertEqual(Outbox(self.path).size(), 1)


class DiscoveryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from network.broadcast_server import BroadcastServer
        cls.bs = BroadcastServer()
        cls.bs.HEARTBEAT_INTERVAL = 3600  # 测试期间不要真的往教室网络里发包
        cls.cm = ClientManager()

    @classmethod
    def tearDownClass(cls):
        cls.bs.stop()

    def _announce(self, sender, status="online", mid=None):
        msg = Message.create(
            MessageType.ANNOUNCE, sender, "班级", "all",
            {"status": status, "ip": "127.0.0.1", "port": netinfo.API_PORT,
             "is_admin": False},
            message_id=mid,
        )
        self.bs._process_broadcast(msg.to_json().encode("utf-8"), ("127.0.0.1", 1))

    def test_online_offline(self):
        sender = "发现班级@PC-DISCOVERY"
        self._announce(sender)
        client = self.cm.get_client(sender)
        self.assertIsNotNone(client)
        self.assertTrue(client.is_online)

        self._announce(sender, status="offline")
        self.assertFalse(self.cm.get_client(sender).is_online)

    def test_admin_confirm_syncs_config(self):
        admin_id = "管理班级@PC-ADMIN"
        content = {"admin_id": admin_id, "admin_ip": "192.168.1.9", "config_version": 7}
        msg = Message.create(MessageType.ADMIN_SET_CONFIRM, admin_id, "管理班级", "all", content)
        self.bs._process_broadcast(msg.to_json().encode("utf-8"), ("192.168.1.9", 1))

        self.assertEqual(self.cm.get_primary_admin().id, admin_id)
        from core.config_manager import ConfigManager
        manual = ConfigManager().get_manual_admin()
        self.assertTrue(manual.get("is_set"))
        self.assertEqual(manual.get("admin_id"), admin_id)

    def test_admin_status_older_version_ignored(self):
        admin_id = "管理班级@PC-ADMIN2"
        old = {"admin_id": admin_id, "admin_ip": "192.168.1.10", "config_version": 1}
        msg = Message.create(MessageType.ADMIN_STATUS, admin_id, "管理班级", "all", old)
        self.bs._process_broadcast(msg.to_json().encode("utf-8"), ("192.168.1.10", 1))
        from core.config_manager import ConfigManager
        self.assertNotEqual(ConfigManager().get_manual_admin().get("admin_id"), admin_id)

    def test_admin_unset(self):
        from core.config_manager import ConfigManager
        admin_id = ConfigManager().get_manual_admin().get("admin_id")
        msg = Message.create(MessageType.ADMIN_UNSET, admin_id, "管理班级", "all", {})
        self.bs._process_broadcast(msg.to_json().encode("utf-8"), ("192.168.1.9", 1))
        self.assertIsNone(self.cm.get_primary_admin())
        self.assertFalse(ConfigManager().get_manual_admin().get("is_set"))

    def test_send_announce_does_not_raise(self):
        self.bs._send_announce("online")
        self.assertTrue(self.bs._broadcast_targets())


class MessagingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from network.message_server import MessageServer
        cls.cm = ClientManager()
        cls.ms = MessageServer()

    @classmethod
    def tearDownClass(cls):
        cls.ms.stop()

    def setUp(self):
        self.received = []
        self.receiver = LanHttpServer(
            0, "receiver",
            message_handler=lambda data, ip: (self.received.append(data) or {"ok": True}),
        )
        self.assertTrue(self.receiver.start())
        self.target_id = "接收班级@PC-RX"
        self.cm.update_client(self.target_id, "127.0.0.1", self.receiver.port, False)

    def tearDown(self):
        self.receiver.stop()

    def test_deliver(self):
        msg = Message.create(MessageType.MESSAGE, self.cm.get_my_id(), "我",
                             self.target_id, "hello")
        self.assertTrue(self.ms.send_message(msg))
        self.assertEqual(len(self.received), 1)
        self.assertEqual(self.received[0]["content"], "hello")

    def test_dedupe(self):
        msg = Message.create(MessageType.MESSAGE, "别人@PC-X", "别人", "all", "dup")
        first = self.ms._on_http_message(msg.to_dict(), "127.0.0.1")
        second = self.ms._on_http_message(msg.to_dict(), "127.0.0.1")
        self.assertFalse(first.get("duplicate"))
        self.assertTrue(second.get("duplicate"))

    def test_offline_then_retry(self):
        # 先指向一个死端口：消息应进入发件箱
        dead_port = _free_port()
        self.cm.update_client(self.target_id, "127.0.0.1", dead_port, False)
        msg = Message.create(MessageType.MESSAGE, self.cm.get_my_id(), "我",
                             self.target_id, "offline-payload")
        before = self.ms.outbox_size()
        self.assertTrue(self.ms.send_message(msg))
        self.assertEqual(self.ms.outbox_size(), before + 1)

        # 客户端"回到"真实端口，强制到期后重试一次
        self.cm.update_client(self.target_id, "127.0.0.1", self.receiver.port, False)
        for entry in self.ms._outbox._items.values():
            entry.next_try = 0
        self.ms._retry_once()
        self.assertEqual(len(self.received), 1)
        self.assertEqual(self.received[0]["content"], "offline-payload")
        self.assertEqual(self.ms.outbox_size(), before)


class UpdaterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp(prefix="updater-")
        cls.big = os.path.join(cls.dir, "big.bin")
        with open(cls.big, "wb") as f:
            f.write(os.urandom(2 * 1024 * 1024))
        cls.sha = _sha256(cls.big)
        cls.server = LanHttpServer(0, "files", file_root=cls.dir)
        assert cls.server.start()
        cls.base = f"http://127.0.0.1:{cls.server.port}"
        cls.url = f"{cls.base}/files/big.bin"

        from update.updater import Updater
        cls.updater = Updater()
        cls.work = tempfile.mkdtemp(prefix="updater-work-")

    @classmethod
    def tearDownClass(cls):
        cls.server.stop()
        shutil.rmtree(cls.dir, ignore_errors=True)
        shutil.rmtree(cls.work, ignore_errors=True)

    def setUp(self):
        self.worker = FakeWorker()

    def test_probe(self):
        ready, total = self.updater._probe_server(self.url)
        self.assertTrue(ready)
        self.assertEqual(total, os.path.getsize(self.big))

    def test_full_download_and_hash(self):
        save = os.path.join(self.work, "full.zip")
        ok = self.updater._download_with_resume(self.url, self.sha, save, self.worker)
        self.assertTrue(ok)
        self.assertEqual(_sha256(save), self.sha)
        self.assertFalse(os.path.exists(save + ".part"))

    def test_resume_from_partial(self):
        save = os.path.join(self.work, "resume.zip")
        part = save + ".part"
        cut = 700 * 1024
        with open(self.big, "rb") as src, open(part, "wb") as dst:
            dst.write(src.read(cut))

        ok = self.updater._download_with_resume(self.url, self.sha, save, self.worker)
        self.assertTrue(ok)
        self.assertEqual(_sha256(save), self.sha)
        # 第一个进度点必须 >= 断点，证明确实是续传而不是重下
        first_downloaded = self.worker.progress_values[0][0]
        self.assertGreaterEqual(first_downloaded, cut)

    def test_oversized_part_self_heals(self):
        save = os.path.join(self.work, "oversize.zip")
        with open(save + ".part", "wb") as f:
            f.write(b"x" * (3 * 1024 * 1024))
        ok = self.updater._download_with_resume(self.url, self.sha, save, self.worker)
        self.assertTrue(ok)
        self.assertEqual(_sha256(save), self.sha)

    def test_wrong_hash_fails(self):
        import update.updater as updater_mod
        old_attempts = updater_mod.MAX_DOWNLOAD_ATTEMPTS
        updater_mod.MAX_DOWNLOAD_ATTEMPTS = 1
        try:
            save = os.path.join(self.work, "bad.zip")
            ok = self.updater._download_with_resume(self.url, "0" * 64, save, self.worker)
            self.assertFalse(ok)
            self.assertFalse(os.path.exists(save))
        finally:
            updater_mod.MAX_DOWNLOAD_ATTEMPTS = old_attempts

    def test_update_lock_and_cooldown(self):
        self.assertTrue(self.updater._begin_update("9.9.1"))
        self.assertFalse(self.updater._begin_update("9.9.1"))
        self.updater._end_update(False)
        self.assertFalse(self.updater._begin_update("9.9.1"))  # 冷却期内
        self.assertTrue(self.updater._begin_update("9.9.2"))
        self.updater._end_update(True)

    def test_extract_flattens_top_dir(self):
        zip_path = os.path.join(self.work, "flat.zip")
        with zipfile.ZipFile(zip_path, "w") as zf:
            zf.writestr("main.dist/main.exe", b"MZ")
            zf.writestr("main.dist/data.txt", b"data")
        dest = os.path.join(self.work, "flat_out")
        self.assertTrue(self.updater._extract_zip(zip_path, dest, self.worker))
        self.assertTrue(os.path.isfile(os.path.join(dest, "main.exe")))
        self.assertTrue(os.path.isfile(os.path.join(dest, "data.txt")))

    def test_extract_rejects_zip_slip(self):
        zip_path = os.path.join(self.work, "slip.zip")
        with zipfile.ZipFile(zip_path, "w") as zf:
            zf.writestr("../evil.txt", b"evil")
            zf.writestr("main.exe", b"MZ")
        dest = os.path.join(self.work, "slip_out")
        self.assertFalse(self.updater._extract_zip(zip_path, dest, self.worker))
        self.assertFalse(os.path.exists(os.path.join(self.work, "evil.txt")))


def tearDownModule():
    shutil.rmtree(_TMP, ignore_errors=True)


if __name__ == "__main__":
    unittest.main(verbosity=2)
