"""
network/http_server.py - 局域网 HTTP 服务（T4 新增）

为什么自己写这一层，而不是继续手搓 TCP 帧：
- Content-Length 天然解决粘包/半包（旧版 recv(8192)+split('\\n') 一遇到拆分就断连）；
- 状态码让"到底发没发出去"变成确定事实（旧版 sendall 成功不等于对端收到）；
- Range/206/416 是断点续传的标准实现（旧版文件服务只有最朴素的 Range）；
- ThreadingHTTPServer 一个连接一个线程，慢客户端不会阻塞全班。

技术选型：标准库 http.server.ThreadingHTTPServer（成熟、零依赖）
+ 按 RFC 7233 实现 Range/If-Range/416（参考 Apache-2.0 的 RangeHTTPServer 思路，
  未复制其代码）。

路由：
    GET  /api/health      健康检查（两个端口都有：12346 消息、12347 文件）
    POST /api/message     投递一条 Message（JSON）
    GET  /files/<name>    下载（支持 Range / If-Range / ETag / HEAD）
    GET  /                目录清单（仅文件服务，便于管理员手工排障）
"""

import json
import mimetypes
import os
import socket
import threading
import time
from email.utils import formatdate
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable, Dict, Optional
from urllib.parse import unquote, urlparse

from utils.logger import get_logger

logger = get_logger(__name__)

# 单条消息体上限（聊天/日志响应都很小，8MB 已非常宽松）
MAX_BODY_BYTES = 8 * 1024 * 1024
# 文件传输块大小
CHUNK_SIZE = 256 * 1024


class _Handler(BaseHTTPRequestHandler):
    server_version = "WwxLan/2.0"
    sys_version = ""
    # 短连接：一个请求一条连接。局域网消息量很小，省掉长连接与超时的坑。
    protocol_version = "HTTP/1.0"
    timeout = 30

    # 这些是 BaseHTTPRequestHandler 不会自动吞的客户端断连异常
    _CLIENT_GONE = (BrokenPipeError, ConnectionAbortedError, ConnectionResetError, socket.timeout)

    # ---------- 基础工具 ----------
    def log_message(self, fmt, *args):
        logger.debug(f"[HTTP:{self.server.node_name}] {self.address_string()} {fmt % args}")

    def _send_json(self, status: int, payload: Dict[str, Any], extra_headers: Optional[dict] = None):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        try:
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            for key, value in (extra_headers or {}).items():
                self.send_header(key, value)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)
        except self._CLIENT_GONE:
            logger.debug("[HTTP] 客户端提前断开（JSON 响应）")
        except Exception as e:
            logger.warning(f"[HTTP] 写响应失败：{e}")

    def _send_empty(self, status: int, extra_headers: Optional[dict] = None):
        try:
            self.send_response(status)
            self.send_header("Content-Length", "0")
            for key, value in (extra_headers or {}).items():
                self.send_header(key, value)
            self.end_headers()
        except self._CLIENT_GONE:
            pass

    # ---------- 路由 ----------
    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/api/health":
            self._handle_health()
            return
        if path.startswith("/files/"):
            self._handle_file(unquote(path[len("/files/"):]))
            return
        if path in ("/", ""):
            self._handle_index()
            return
        # 兼容旧版 7.5 客户端：它下载的 URL 是 http://ip:12347/<zip_name>，
        # 没有 /files/ 前缀。这里直接按根目录下的文件名处理，保证滚动升级可用。
        rel_name = unquote(path.lstrip("/"))
        if rel_name and self._resolve_file(rel_name):
            self._handle_file(rel_name)
            return
        self._send_json(404, {"ok": False, "error": "not found", "path": path})

    def do_HEAD(self):
        # 与 GET 同样的头部，但不发 body
        self.do_GET()

    def do_POST(self):
        path = urlparse(self.path).path
        if path != "/api/message":
            self._send_json(404, {"ok": False, "error": "not found"})
            return
        self._handle_message()

    def do_OPTIONS(self):
        self._send_empty(204, {"Allow": "GET, HEAD, POST, OPTIONS"})

    # ---------- /api/health ----------
    def _handle_health(self):
        try:
            payload = self.server.health_provider() if self.server.health_provider else {}
        except Exception as e:
            logger.error(f"[HTTP] 健康检查回调失败：{e}", exc_info=True)
            payload = {"ok": False, "error": str(e)}
        payload.setdefault("ok", True)
        payload["node"] = self.server.node_name
        payload["port"] = self.server.server_port
        payload["uptime"] = round(time.time() - self.server.started_at, 1)
        self._send_json(200, payload)

    # ---------- POST /api/message ----------
    def _read_body(self) -> Optional[bytes]:
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self._send_json(400, {"ok": False, "error": "invalid Content-Length"})
            return None
        if length <= 0:
            self._send_json(411, {"ok": False, "error": "Content-Length required"})
            return None
        if length > MAX_BODY_BYTES:
            self._send_json(413, {"ok": False, "error": "body too large"})
            return None
        try:
            return self.rfile.read(length)
        except self._CLIENT_GONE as e:
            logger.debug(f"[HTTP] 读请求体时客户端断开：{e}")
            return None

    def _handle_message(self):
        raw = self._read_body()
        if raw is None:
            return
        try:
            data = json.loads(raw.decode("utf-8"))
        except Exception as e:
            self._send_json(400, {"ok": False, "error": f"invalid json: {e}"})
            return

        try:
            result = self.server.message_handler(data, self.client_address[0]) if self.server.message_handler else None
        except Exception as e:
            logger.error(f"[HTTP] 消息处理回调异常：{e}", exc_info=True)
            self._send_json(500, {"ok": False, "error": str(e)})
            return

        if not isinstance(result, dict):
            result = {"ok": True}
        self._send_json(200, result)

    # ---------- 文件 ----------
    def _resolve_file(self, rel_name: str) -> Optional[str]:
        root = self.server.file_root
        if not root:
            return None
        root_abs = os.path.abspath(root)
        full = os.path.abspath(os.path.join(root_abs, rel_name.replace("\\", "/")))
        # 防目录穿越（同时兼容 Windows 大小写）
        if full != root_abs and not full.lower().startswith(root_abs.lower() + os.sep):
            return None
        return full

    def _handle_index(self):
        root = self.server.file_root
        if not root:
            self._send_json(200, {"ok": True, "node": self.server.node_name,
                                  "hint": "file server not configured"})
            return
        try:
            files = []
            for name in sorted(os.listdir(root)):
                full = os.path.join(root, name)
                if os.path.isfile(full):
                    files.append({"name": name, "size": os.path.getsize(full),
                                  "url": f"/files/{name}"})
                elif os.path.isdir(full):
                    files.append({"name": name, "type": "dir"})
            self._send_json(200, {"ok": True, "files": files})
        except Exception as e:
            self._send_json(500, {"ok": False, "error": str(e)})

    def _handle_file(self, rel_name: str):
        if not rel_name:
            self._send_json(400, {"ok": False, "error": "missing file name"})
            return
        full = self._resolve_file(rel_name)
        if not full:
            self._send_json(403, {"ok": False, "error": "forbidden"})
            return
        if not os.path.isfile(full):
            self._send_json(404, {"ok": False, "error": "file not found", "name": rel_name})
            return
        self._serve_file(full)

    def _serve_file(self, full_path: str):
        try:
            stat = os.stat(full_path)
        except OSError as e:
            self._send_json(404, {"ok": False, "error": f"stat failed: {e}"})
            return

        size = stat.st_size
        mtime = stat.st_mtime
        etag = f'"{size:x}-{int(mtime):x}"'
        last_modified = formatdate(mtime, usegmt=True)
        ctype = mimetypes.guess_type(full_path)[0] or "application/octet-stream"

        headers = {
            "Accept-Ranges": "bytes",
            "ETag": etag,
            "Last-Modified": last_modified,
            "Content-Type": ctype,
        }

        # 条件请求：没变化直接 304，省流量
        if_none_match = self.headers.get("If-None-Match")
        if if_none_match and etag in [v.strip() for v in if_none_match.split(",")]:
            self._send_empty(304, headers)
            return

        range_header = self.headers.get("Range")
        if_range = self.headers.get("If-Range")
        if range_header and if_range and if_range.strip() not in (etag, last_modified):
            range_header = None  # 资源变了，忽略 Range，回 200 全量

        start, end = 0, size - 1
        partial = False
        if range_header:
            parsed = self._parse_range(range_header, size)
            if parsed is None:
                self._send_empty(416, {**headers, "Content-Range": f"bytes */{size}"})
                return
            start, end = parsed
            partial = True

        length = max(0, end - start + 1)
        try:
            f = open(full_path, "rb")
        except OSError as e:
            self._send_json(500, {"ok": False, "error": f"open failed: {e}"})
            return

        remaining = length
        try:
            self.send_response(206 if partial else 200)
            for key, value in headers.items():
                self.send_header(key, value)
            self.send_header("Content-Length", str(length))
            if partial:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.end_headers()

            if self.command == "HEAD":
                return

            f.seek(start)
            while remaining > 0:
                chunk = f.read(min(CHUNK_SIZE, remaining))
                if not chunk:
                    break
                self.wfile.write(chunk)
                remaining -= len(chunk)
        except self._CLIENT_GONE:
            logger.info(f"[HTTP] 客户端中断下载：{os.path.basename(full_path)}（已发 {length - max(0, remaining)}/{length} 字节）")
        except Exception as e:
            logger.warning(f"[HTTP] 发送文件失败：{e}")
        finally:
            try:
                f.close()
            except Exception:
                pass

    @staticmethod
    def _parse_range(header: str, size: int):
        """
        解析 Range: bytes=a-b / bytes=a- / bytes=-n
        返回 (start, end)；非法返回 None。
        多段 Range 不支持（忽略，调用方按 200 全量处理更简单可靠）。
        """
        if not header.startswith("bytes="):
            return None
        spec = header[len("bytes="):].strip()
        if "," in spec:
            return None
        if "-" not in spec:
            return None
        start_s, end_s = spec.split("-", 1)
        start_s, end_s = start_s.strip(), end_s.strip()
        try:
            if not start_s:  # 后缀：最后 N 字节
                n = int(end_s)
                if n <= 0:
                    return None
                start = max(0, size - n)
                end = size - 1
            else:
                start = int(start_s)
                end = int(end_s) if end_s else size - 1
        except ValueError:
            return None

        if size <= 0 or start < 0 or start >= size or start > end:
            return None
        return start, min(end, size - 1)


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True
    request_queue_size = 64

    def __init__(self, addr, handler, node_name: str):
        self.node_name = node_name
        self.file_root: Optional[str] = None
        self.health_provider: Optional[Callable[[], dict]] = None
        self.message_handler: Optional[Callable[[dict], dict]] = None
        self.started_at = time.time()
        super().__init__(addr, handler)

    def handle_error(self, request, client_address):
        # 默认实现会往 stderr 打一堆 traceback；局域网里客户端断连是常态
        import sys
        exc = sys.exc_info()[1]
        if isinstance(exc, (BrokenPipeError, ConnectionAbortedError, ConnectionResetError, socket.timeout)):
            logger.debug(f"[HTTP] 客户端 {client_address} 断开：{exc}")
            return
        logger.error(f"[HTTP] 处理 {client_address} 请求异常：{exc}", exc_info=True)


class LanHttpServer:
    """
    一个最小但完整的局域网 HTTP 服务。

    参数：
        port            监听端口（0 表示随机，测试用）
        node_name       日志标识（api / files）
        file_root       若提供，则开放 /files/* 与目录清单
        message_handler POST /api/message 的回调，返回 dict
        health_provider  GET /api/health 的回调，返回 dict
    """

    def __init__(self, port: int, node_name: str = "api", file_root: Optional[str] = None,
                 message_handler: Optional[Callable[[dict], dict]] = None,
                 health_provider: Optional[Callable[[], dict]] = None):
        self._port = int(port)
        self._node_name = node_name
        self._file_root = file_root
        self._message_handler = message_handler
        self._health_provider = health_provider
        self._server: Optional[_Server] = None
        self._thread: Optional[threading.Thread] = None
        self._lock = threading.Lock()

    # ---------- 生命周期 ----------
    def start(self) -> bool:
        with self._lock:
            if self._server is not None:
                return True
            try:
                server = _Server(("", self._port), _Handler, self._node_name)
                server.file_root = self._file_root
                server.message_handler = self._message_handler
                server.health_provider = self._health_provider
                self._server = server
                self._port = server.server_port
                self._thread = threading.Thread(
                    target=server.serve_forever, kwargs={"poll_interval": 0.3},
                    name=f"lan-http-{self._node_name}", daemon=True
                )
                self._thread.start()
                logger.info(f"[HTTP:{self._node_name}] 已监听 0.0.0.0:{self._port}")
                return True
            except OSError as e:
                self._server = None
                hint = "端口被占用（是否已有另一个实例在运行？）" if getattr(e, "winerror", None) == 10048 or e.errno == 98 else ""
                logger.error(f"[HTTP:{self._node_name}] 启动失败：{e} {hint}")
                return False
            except Exception as e:
                self._server = None
                logger.error(f"[HTTP:{self._node_name}] 启动异常：{e}", exc_info=True)
                return False

    def stop(self):
        with self._lock:
            server, thread = self._server, self._thread
            self._server, self._thread = None, None
        if server is None:
            return
        try:
            server.shutdown()
        except Exception as e:
            logger.debug(f"[HTTP:{self._node_name}] shutdown 异常：{e}")
        try:
            server.server_close()
        except Exception as e:
            logger.debug(f"[HTTP:{self._node_name}] server_close 异常：{e}")
        if thread and thread.is_alive():
            thread.join(timeout=3.0)
            if thread.is_alive():
                logger.warning(f"[HTTP:{self._node_name}] 线程未在 3 秒内结束")
        logger.info(f"[HTTP:{self._node_name}] 已停止")

    def is_running(self) -> bool:
        return self._server is not None

    @property
    def port(self) -> int:
        return self._port

    def set_file_root(self, root: Optional[str]):
        self._file_root = root
        if self._server is not None:
            self._server.file_root = root

    def set_message_handler(self, handler):
        self._message_handler = handler
        if self._server is not None:
            self._server.message_handler = handler

    def set_health_provider(self, provider):
        self._health_provider = provider
        if self._server is not None:
            self._server.health_provider = provider

    # ---------- 自检 ----------
    def self_check(self, timeout: float = 2.0) -> bool:
        """用真实的 HTTP 请求验证"客户端能拿到结果"（不只是端口占用）"""
        import requests
        try:
            resp = requests.get(f"http://127.0.0.1:{self._port}/api/health", timeout=timeout)
            return resp.status_code == 200 and bool(resp.json().get("ok"))
        except Exception as e:
            logger.warning(f"[HTTP:{self._node_name}] 自检失败：{e}")
            return False
