"""本地界面服务：同源静态文件、令牌校验与越界拒绝。"""

from __future__ import annotations

import http.client
from pathlib import Path

from app.system.ui_server import UiServer


def _get(server: UiServer, path: str):
    server.start()
    connection = http.client.HTTPConnection("127.0.0.1", server.port, timeout=5)
    try:
        connection.request("GET", path)
        response = connection.getresponse()
        return response.status, dict(response.getheaders()), response.read()
    finally:
        connection.close()


def test_ui_server_serves_nested_module_with_javascript_type(tmp_path):
    (tmp_path / "page" / "js").mkdir(parents=True)
    (tmp_path / "page" / "js" / "main.js").write_text("export const x = 1;\n", encoding="utf-8")
    (tmp_path / "shared.js").write_text("export const y = 2;\n", encoding="utf-8")
    server = UiServer(tmp_path)
    try:
        status, headers, body = _get(server, f"/ui/{server.token}/page/js/main.js")
        shared_status, _, shared_body = _get(server, f"/ui/{server.token}/shared.js")
    finally:
        server.stop()

    assert status == 200
    assert body.startswith(b"export const x = 1;")
    assert "javascript" in headers.get("Content-Type", "")
    assert "charset=utf-8" in headers.get("Content-Type", "")
    assert shared_status == 200
    assert shared_body.startswith(b"export const y = 2;")


def test_ui_server_rejects_wrong_token_and_traversal(tmp_path):
    root = tmp_path / "ui"
    (root / "page").mkdir(parents=True)
    (root / "page" / "index.html").write_text("ok", encoding="utf-8")
    (root / "secret.txt").write_text("secret", encoding="utf-8")
    server = UiServer(root)
    try:
        wrong = _get(server, "/ui/not-the-token/page/index.html")
        traversal = _get(server, f"/ui/{server.token}/../secret.txt")
        missing = _get(server, f"/ui/{server.token}/page/nope.js")
    finally:
        server.stop()

    assert wrong[0] == 404
    assert traversal[0] == 404
    assert missing[0] == 404


def test_ui_server_url_encodes_relative_path(tmp_path):
    server = UiServer(tmp_path)
    try:
        url = server.url("manager/index.html", "theme=dark")
    finally:
        server.stop()

    assert url.startswith("http://127.0.0.1:")
    assert f"/ui/{server.token}/manager/index.html?theme=dark" in url
    assert Path(server.root) == tmp_path
