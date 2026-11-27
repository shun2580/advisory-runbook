"""``UrllibClient`` against a throwaway server on the loopback interface (no internet)."""

from __future__ import annotations

import threading
import time
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import ClassVar

import pytest

from advisory_runbook.errors import FetchError
from advisory_runbook.http import UrllibClient


class _Handler(BaseHTTPRequestHandler):
    seen: ClassVar[list[dict[str, str]]] = []

    def do_GET(self) -> None:
        _Handler.seen.append({k.lower(): v for k, v in self.headers.items()})
        if self.path == "/ok":
            body = b'{"a": 1}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/big":
            body = b"x" * 5000
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/slow":
            time.sleep(1.0)
            self.send_response(200)
            self.send_header("Content-Length", "0")
            self.end_headers()
        elif self.path == "/bad-utf8":
            body = b"\xff\xfe"
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.end_headers()

    def log_message(self, format: str, *args: object) -> None:
        pass


@pytest.fixture
def base() -> Iterator[str]:
    _Handler.seen.clear()
    server = HTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_get_ok_sends_generic_user_agent_and_no_credentials(base: str) -> None:
    resp = UrllibClient().get(base + "/ok", headers={"Accept": "application/json"})
    assert resp.status == 200
    assert resp.text() == '{"a": 1}'
    assert resp.headers["content-type"] == "application/json"
    sent = _Handler.seen[0]
    assert sent["user-agent"] == "advisory-runbook"
    assert sent["accept"] == "application/json"
    assert "authorization" not in sent
    assert "cookie" not in sent


def test_http_error_is_a_fetch_error(base: str) -> None:
    with pytest.raises(FetchError, match="HTTP 404"):
        UrllibClient().get(base + "/missing")


def test_timeout_is_a_fetch_error(base: str) -> None:
    with pytest.raises(FetchError, match=r"timed out|timeout"):
        UrllibClient(timeout=0.2).get(base + "/slow")


def test_oversized_body_is_a_fetch_error(base: str) -> None:
    with pytest.raises(FetchError, match="larger than"):
        UrllibClient(max_body_bytes=1000).get(base + "/big")


def test_connection_refused_is_a_fetch_error() -> None:
    with pytest.raises(FetchError):
        UrllibClient(timeout=2).get("http://127.0.0.1:9/")


def test_only_http_urls(base: str) -> None:
    with pytest.raises(FetchError, match="only http"):
        UrllibClient().get("file:///etc/passwd")


def test_undecodable_body_is_a_fetch_error(base: str) -> None:
    resp = UrllibClient().get(base + "/bad-utf8")
    with pytest.raises(FetchError, match="not valid utf-8"):
        resp.text()
