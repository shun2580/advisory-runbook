"""A fake webhook receiver for tests (127.0.0.1, a free port, no network beyond this machine).

Use::

    with FakeWebhook() as hook:
        slack_url = hook.url("/slack")          # http://127.0.0.1:<port>/slack
        generic_url = hook.url("/generic")
        ...                                     # run the code under test with these URLs
        [req] = hook.requests_to("/generic")    # what arrived, in order
        req.body                                # the raw bytes of the body
        req.json()                              # the body parsed as JSON
        req.headers["x-advisory-runbook-signature"]   # header names are lower case

Failure injection (the answers are consumed in order; once the queue is empty the receiver
answers with the default, which is ``200 ok``)::

    hook.respond(500)                           # the next request gets 500
    hook.respond(500, times=3)                  # the next three
    hook.respond(403, body="no_service")        # a Slack-like error word
    hook.respond(200, delay=2.0)                # answer after 2 s (to test a time limit)
    hook.respond(302, headers={"Location": "http://127.0.0.1:1/x"})
    hook.set_default(500)                       # every request from now on

Nothing is checked or rejected by the receiver itself: it only remembers and answers.
The server runs in a thread and is stopped on leaving the ``with`` block.
"""

from __future__ import annotations

import json
import threading
import time
from collections import deque
from collections.abc import Mapping
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import TracebackType
from typing import Any

__all__ = ["FakeWebhook", "ReceivedRequest"]


@dataclass(frozen=True)
class ReceivedRequest:
    method: str
    path: str
    #: Header names in lower case.
    headers: Mapping[str, str]
    body: bytes

    def json(self) -> Any:
        return json.loads(self.body.decode("utf-8"))


@dataclass
class _Answer:
    status: int = 200
    body: bytes = b"ok"
    delay: float = 0.0
    headers: Mapping[str, str] = field(default_factory=dict)


class FakeWebhook:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._requests: list[ReceivedRequest] = []
        self._queue: deque[_Answer] = deque()
        self._default = _Answer()
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length", "0"))
                body = self.rfile.read(length) if length else b""
                headers = {k.lower(): v for k, v in self.headers.items()}
                answer = outer._take(ReceivedRequest("POST", self.path, headers, body))
                if answer.delay:
                    time.sleep(answer.delay)
                try:
                    self.send_response(answer.status)
                    for name, value in answer.headers.items():
                        self.send_header(name, value)
                    self.send_header("Content-Type", "text/plain; charset=utf-8")
                    self.send_header("Content-Length", str(len(answer.body)))
                    self.end_headers()
                    self.wfile.write(answer.body)
                except (BrokenPipeError, ConnectionResetError):
                    pass  # the client gave up (a time-out test)

            def log_message(self, format: str, *args: Any) -> None:
                pass  # keep test output quiet

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._server.daemon_threads = True
        self._thread = threading.Thread(
            target=self._server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True
        )

    def _take(self, request: ReceivedRequest) -> _Answer:
        with self._lock:
            self._requests.append(request)
            return self._queue.popleft() if self._queue else self._default

    # -- lifecycle ---------------------------------------------------------------------

    def start(self) -> FakeWebhook:
        self._thread.start()
        return self

    def stop(self) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=5)

    def __enter__(self) -> FakeWebhook:
        return self.start()

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.stop()

    # -- addresses ---------------------------------------------------------------------

    @property
    def port(self) -> int:
        return int(self._server.server_address[1])

    def url(self, path: str = "/") -> str:
        return f"http://127.0.0.1:{self.port}{path}"

    # -- what the test can do ----------------------------------------------------------

    @property
    def requests(self) -> list[ReceivedRequest]:
        """Everything received so far, in order (a copy)."""
        with self._lock:
            return list(self._requests)

    def requests_to(self, path: str) -> list[ReceivedRequest]:
        return [r for r in self.requests if r.path == path]

    def respond(
        self,
        status: int,
        *,
        body: str | bytes = b"",
        times: int = 1,
        delay: float = 0.0,
        headers: Mapping[str, str] | None = None,
    ) -> None:
        """Queue ``times`` answers for the next requests."""
        raw = body.encode("utf-8") if isinstance(body, str) else body
        with self._lock:
            for _ in range(times):
                self._queue.append(_Answer(status, raw, delay, dict(headers or {})))

    def set_default(self, status: int, *, body: str | bytes = b"") -> None:
        """Answer every request after the queue is empty with this."""
        raw = body.encode("utf-8") if isinstance(body, str) else body
        with self._lock:
            self._default = _Answer(status, raw)

    def reset(self) -> None:
        """Forget the received requests and the queued answers; the default is ``200 ok``."""
        with self._lock:
            self._requests.clear()
            self._queue.clear()
            self._default = _Answer()
