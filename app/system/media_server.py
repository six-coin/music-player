"""本地媒体服务。

``<audio>`` 要能拖动进度条，就必须支持 Range 请求；``file://`` 下 Chromium
不给按字节跳转。这里起一个只监听 127.0.0.1 的小服务，端口随机、路径里带
一次性令牌，窗口关闭即停。不做目录列表，只服务 ``assets/music`` 下的文件。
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


CHUNK = 64 * 1024

#: ``serve_forever`` 的轮询间隔。``shutdown()`` 要等这个循环醒过来才返回，
#: 默认的 0.5 秒乘以窗口里同时开着的几个服务（音乐 + 番茄钟三个目录），
#: 关窗时会白白卡住两秒。50 ms 对 Range 请求的响应速度没有影响。
POLL_INTERVAL = 0.05


class _Handler(BaseHTTPRequestHandler):
    server_version = "MusicPlayerMedia/1.0"
    protocol_version = "HTTP/1.1"

    def handle_one_request(self) -> None:  # noqa: N802 —— BaseHTTPRequestHandler 的约定
        """浏览器主动断开（拖动进度条、关窗口）是常态，不要往 stderr 打堆栈。

        读取请求行时连接已经没了，异常会从 ``handle_one_request`` 冒到
        ``socketserver``，由它在控制台打印一整段 traceback；这里就地收掉。
        """
        try:
            super().handle_one_request()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            self.close_connection = True

    def do_GET(self) -> None:  # noqa: N802 —— BaseHTTPRequestHandler 的约定
        server = self.server
        parts = self.path.split("/", 3)
        if len(parts) != 4 or parts[1] != "media" or parts[2] != server.token:
            self.send_error(404)
            return

        root: Path = server.root
        try:
            path = (root / unquote(parts[3])).resolve()
        except OSError:
            self.send_error(404)
            return
        if path.parent != root.resolve() or not path.is_file():
            self.send_error(404)
            return

        size = path.stat().st_size
        start, end, status = 0, size - 1, 200
        header = self.headers.get("Range", "")
        if header.startswith("bytes="):
            spec = header[6:].split(",", 1)[0].strip()
            left, _, right = spec.partition("-")
            try:
                if left:
                    start = int(left)
                    end = int(right) if right else size - 1
                elif right:
                    start = max(0, size - int(right))
                status = 206
            except ValueError:
                start, end, status = 0, size - 1, 200

        if start >= size or end < start:
            # 起点越界，或客户端给了反向区间（如 bytes=100-50）：按 RFC 返回 416，
            # 不能算出负的 Content-Length。
            self.send_response(416)
            self.send_header("Content-Range", f"bytes */{size}")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return

        end = min(end, size - 1)
        length = end - start + 1
        content_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"

        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(length))
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Cache-Control", "no-store")
        if status == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.end_headers()

        try:
            with open(path, "rb") as handle:
                handle.seek(start)
                remaining = length
                while remaining > 0:
                    chunk = handle.read(min(CHUNK, remaining))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    remaining -= len(chunk)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            return  # 用户拖动进度条会主动断开旧请求，属于正常现象

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        return


class MediaServer:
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
            name="media",
            daemon=True,
        )
        self._thread.start()
        logger.info("媒体服务已启动：127.0.0.1:%s", self.port)

    def url(self, name: str) -> str:
        self.start()
        return f"http://127.0.0.1:{self.port}/media/{self.token}/{quote(name)}"

    def stop(self) -> None:
        server = self._server
        if server is None:
            return
        server.shutdown()
        server.server_close()
        self._server = None
        self._thread = None
        logger.info("媒体服务已停止")
