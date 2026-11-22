"""
network/file_server.py - HTTP 文件服务
【7.4 改进】stop() 等待线程结束并取消自动关闭定时器；异常处理增强
"""

import os
import json
import socket
import threading
import socketserver
import http.server
from datetime import datetime
from urllib.parse import urlparse, unquote
from typing import Optional

from PyQt5.QtCore import QObject, pyqtSignal

from utils.file_utils import FileUtils
from utils.logger import get_logger

logger = get_logger(__name__)


class FileServerHandler(http.server.BaseHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        self.base_dir = os.path.join(FileUtils().get_data_path(), "update")
        super().__init__(*args, **kwargs)

    def do_GET(self):
        try:
            parsed = urlparse(self.path)
            path = unquote(parsed.path)
            if path.startswith('/'):
                path = path[1:]

            full = os.path.join(self.base_dir, path)
            full = os.path.abspath(full)
            base_abs = os.path.abspath(self.base_dir)
            if not full.startswith(base_abs):
                self.send_error(403)
                return

            if os.path.isdir(full):
                self._list_directory(full)
                return
            if os.path.isfile(full):
                self._serve_file_with_range(full)
                return
            self.send_error(404)
        except Exception as e:
            self.send_error(500, str(e))

    def _list_directory(self, dir_path):
        try:
            files = []
            for name in os.listdir(dir_path):
                full = os.path.join(dir_path, name)
                if os.path.isfile(full):
                    files.append({"name": name, "size": os.path.getsize(full), "type": "file"})
                else:
                    files.append({"name": name, "type": "dir"})
            resp = json.dumps({"files": files})
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Accept-Ranges", "bytes")
            self.end_headers()
            self.wfile.write(resp.encode('utf-8'))
        except Exception:
            self.send_error(500)

    def _serve_file_with_range(self, file_path):
        try:
            size = os.path.getsize(file_path)
            range_header = self.headers.get('Range')
            if not range_header:
                with open(file_path, 'rb') as f:
                    content = f.read()
                self.send_response(200)
                self.send_header("Content-Length", str(len(content)))
                self.send_header("Accept-Ranges", "bytes")
                self.end_headers()
                self.wfile.write(content)
                return

            start, end = 0, size - 1
            parts = range_header.replace('bytes=', '').split('-')
            if parts[0]:
                start = int(parts[0])
            if parts[1]:
                end = int(parts[1])
            if start >= size or end >= size or start > end:
                self.send_error(416)
                return

            length = end - start + 1
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.send_header("Content-Length", str(length))
            self.send_header("Accept-Ranges", "bytes")
            self.end_headers()

            with open(file_path, 'rb') as f:
                f.seek(start)
                remaining = length
                while remaining:
                    chunk = f.read(min(8192, remaining))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    remaining -= len(chunk)
        except Exception:
            self.send_error(500)

    def log_message(self, format, *args):
        pass


class FileServer(QObject):
    _instance = None

    server_started = pyqtSignal()
    server_stopped = pyqtSignal()
    HTTP_PORT = 12347

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._initialized = False
        return cls._instance

    def __init__(self):
        if self._initialized:
            return
        super().__init__()
        self._initialized = True

        self._running = False
        self._server: Optional[socketserver.TCPServer] = None
        self._server_thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._last_request_time = datetime.now()
        self._auto_shutdown_timer: Optional[threading.Timer] = None

        logger.info("HTTP文件服务器初始化完成")

    def start(self) -> bool:
        if self._running:
            return True
        try:
            update_dir = os.path.join(FileUtils().get_data_path(), "update")
            os.makedirs(update_dir, exist_ok=True)

            self._server = socketserver.TCPServer(('0.0.0.0', self.HTTP_PORT), FileServerHandler)
            self._server.timeout = 1.0
            self._running = True
            self._server_thread = threading.Thread(target=self._serve_loop, daemon=True)
            self._server_thread.start()
            self.server_started.emit()
            self._start_auto_shutdown_timer()
            logger.info(f"HTTP文件服务器已启动，端口 {self.HTTP_PORT}，监听 0.0.0.0")
            return True
        except OSError as e:
            if "Address already in use" in str(e):
                logger.error(f"端口 {self.HTTP_PORT} 已被占用，请检查是否有其他实例运行")
            else:
                logger.error(f"启动HTTP服务器失败：{e}", exc_info=True)
            return False
        except Exception as e:
            logger.error(f"启动HTTP服务器失败：{e}", exc_info=True)
            return False

    def stop(self):
        if not self._running:
            return
        self._running = False
        self._stop_event.set()

        # 取消自动关闭定时器
        if self._auto_shutdown_timer:
            self._auto_shutdown_timer.cancel()
            self._auto_shutdown_timer = None

        if self._server:
            try:
                self._server.shutdown()
                self._server.server_close()
            except Exception as e:
                logger.warning(f"[文件服务器] 关闭服务异常：{e}")

        # 等待服务器线程结束
        if self._server_thread and self._server_thread.is_alive():
            logger.debug("[文件服务器] 等待服务器线程结束...")
            self._server_thread.join(timeout=3.0)
            if self._server_thread.is_alive():
                logger.warning("[文件服务器] 线程未能在3秒内结束")

        self.server_stopped.emit()
        logger.info("HTTP文件服务器已停止")

    def _serve_loop(self):
        while self._running and not self._stop_event.is_set():
            try:
                self._server.handle_request()
                self._last_request_time = datetime.now()
            except socket.timeout:
                continue
            except Exception as e:
                if self._running:
                    logger.error(f"[文件服务器] 处理请求异常：{e}", exc_info=True)

    def _start_auto_shutdown_timer(self):
        def check():
            if not self._running:
                return
            if (datetime.now() - self._last_request_time).total_seconds() > 600:
                logger.info("HTTP文件服务器空闲超时，自动关闭")
                self.stop()
            else:
                self._auto_shutdown_timer = threading.Timer(30, check)
                self._auto_shutdown_timer.daemon = True
                self._auto_shutdown_timer.start()
        self._auto_shutdown_timer = threading.Timer(30, check)
        self._auto_shutdown_timer.daemon = True
        self._auto_shutdown_timer.start()

    def is_running(self) -> bool:
        return self._running

    def get_server_url(self) -> str:
        try:
            ip = socket.gethostbyname(socket.gethostname())
            return f"http://{ip}:{self.HTTP_PORT}/"
        except Exception:
            return f"http://127.0.0.1:{self.HTTP_PORT}/"