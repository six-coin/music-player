"""本地界面静态服务。

页面脚本改成 ES Module 后，浏览器不允许从 ``file://`` 跨文件 import（CORS
限制），因此管理器与播放器窗口都从本机一个只监听 127.0.0.1 的小服务加载页面。
服务以 ``app/ui`` 为根，路径里带一次性令牌，只允许读取根目录内的文件；窗口
关闭即停，不提供目录列表。
"""

from __future__ import annotations

import logging
import mimetypes
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote, unquote

logger = logging.getLogger(__name__)

#: ``serve_forever`` 的轮询间隔：关窗时 shutdown 要等它醒过来。
POLL_INTERVAL = 0.05

_TEXT_TYPES = ("text/", "application/javascript", "application/json", "image/svg+xml")


class _Handler(BaseHTTPRequestHandler):
    server_version = "MusicPlayerUI/1.0"
    protocol_version = "HTTP/1.1"

    def handle_one_request(self) -> None:  # noqa: N802 —— BaseHTTPRequestHandler 的约定
        try:
            super().handle_one_request()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            self.close_connection = True

    def do_GET(self) -> None:  # noqa: N802 —— BaseHTTPRequestHandler 的约定
        server = self.server
        prefix = f"/ui/{server.token}/"
        path_only = self.path.split("?", 1)[0]
        if not path_only.startswith(prefix):
            self.send_error(404)
            return

        relative = unquote(path_only[len(prefix) :])
        if not relative or relative.endswith("/"):
            relative += "index.html"
        root: Path = server.root.resolve()
        try:
            path = (root / relative).resolve()
        except OSError:
            self.send_error(404)
            return
        if path != root and root not in path.parents:
            self.send_error(404)
            return
        if not path.is_file():
            self.send_error(404)
            return

        try:
            data = path.read_bytes()
        except OSError:
            self.send_error(404)
            return

        content_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        if content_type.startswith(_TEXT_TYPES):
            content_type += "; charset=utf-8"

        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            return

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        return


class UiServer:
    def __init__(self, root: Path) -> None:
        self.root = Path(root)
        self.token = secrets.token_urlsafe(18)
        self.port = 0
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._server is not None:
            return
        server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        server.daemon_threads = True
        server.root = self.root  # type: ignore[attr-defined]
        server.token = self.token  # type: ignore[attr-defined]
        self._server = server
        self.port = server.server_address[1]
        self._thread = threading.Thread(
            target=server.serve_forever,
            kwargs={"poll_interval": POLL_INTERVAL},
            name="ui",
            daemon=True,
        )
        self._thread.start()
        logger.info("界面服务已启动：127.0.0.1:%s", self.port)

    def url(self, relative: str, query: str = "") -> str:
        self.start()
        base = f"http://127.0.0.1:{self.port}/ui/{self.token}/{quote(relative)}"
        return f"{base}?{query}" if query else base

    def stop(self) -> None:
        server = self._server
        if server is None:
            return
        server.shutdown()
        server.server_close()
        self._server = None
        self._thread = None
        logger.info("界面服务已停止")
