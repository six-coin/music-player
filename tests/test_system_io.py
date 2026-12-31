"""系统层小工具的边界行为：媒体服务 Range 与原子写重试。"""

from __future__ import annotations

import http.client
import json

from app.system import atomic
from app.system.media_server import MediaServer


def _request(server: MediaServer, name: str, headers: dict[str, str] | None = None):
    url = server.url(name)
    host_port, _, path = url.split("://", 1)[1].partition("/")
    host, _, port = host_port.partition(":")
    connection = http.client.HTTPConnection(host, int(port), timeout=5)
    try:
        connection.request("GET", "/" + path, headers=headers or {})
        response = connection.getresponse()
        body = response.read()
        return response.status, dict(response.getheaders()), body
    finally:
        connection.close()


def test_media_server_serves_valid_range(tmp_path):
    (tmp_path / "a.mp3").write_bytes(b"0123456789")
    server = MediaServer(tmp_path)
    try:
        status, headers, body = _request(server, "a.mp3", {"Range": "bytes=2-5"})
    finally:
        server.stop()

    assert status == 206
    assert body == b"2345"
    assert headers.get("Content-Range") == "bytes 2-5/10"


def test_media_server_rejects_reversed_range(tmp_path):
    (tmp_path / "a.mp3").write_bytes(b"0123456789")
    server = MediaServer(tmp_path)
    try:
        status, _, _ = _request(server, "a.mp3", {"Range": "bytes=8-2"})
    finally:
        server.stop()

    assert status == 416


def test_atomic_write_retries_transient_replace_failure(tmp_path, monkeypatch):
    target = tmp_path / "x.json"
    real_replace = atomic.os.replace
    calls = {"count": 0}

    def flaky_replace(src, dst):
        calls["count"] += 1
        if calls["count"] <= 2:
            raise PermissionError("sharing violation")
        return real_replace(src, dst)

    monkeypatch.setattr(atomic.os, "replace", flaky_replace)

    atomic.write_json(target, {"ok": True})

    assert calls["count"] == 3
    assert json.loads(target.read_text(encoding="utf-8")) == {"ok": True}
