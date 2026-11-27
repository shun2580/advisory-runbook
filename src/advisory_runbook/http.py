"""A small HTTP layer on the standard library (no third-party client, no token).

Source modules receive an ``HttpClient`` and never call ``urllib`` themselves, so
tests pass a fake client and never touch the network. The real client sends a
generic ``User-Agent`` (no personal or project detail) and no credentials; extra
headers (for example ``Accept``) are passed per call by the source module.
"""

from __future__ import annotations

import urllib.error
import urllib.request
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Protocol

from advisory_runbook.errors import FetchError

DEFAULT_TIMEOUT_SECONDS = 30.0
#: A response larger than this is refused (nginx changes.xml is ~0.9 MB, GHSA ~0.9 MB).
MAX_BODY_BYTES = 32 * 1024 * 1024
USER_AGENT = "advisory-runbook"


@dataclass(frozen=True)
class HttpResponse:
    """A successful (2xx) response."""

    url: str
    status: int
    headers: Mapping[str, str] = field(default_factory=dict)
    body: bytes = b""

    def text(self, encoding: str = "utf-8") -> str:
        """Decode the body; raises ``FetchError`` if it is not valid in ``encoding``."""
        try:
            return self.body.decode(encoding)
        except UnicodeDecodeError as exc:
            raise FetchError(f"{self.url}: body is not valid {encoding}: {exc}") from exc


class HttpClient(Protocol):
    """What a source module needs. ``get`` raises ``FetchError`` on anything but 2xx."""

    def get(self, url: str, *, headers: Mapping[str, str] | None = None) -> HttpResponse: ...


class UrllibClient:
    """The real client: ``urllib.request`` with a timeout, a size cap and a generic User-Agent."""

    def __init__(
        self,
        *,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        user_agent: str = USER_AGENT,
        max_body_bytes: int = MAX_BODY_BYTES,
    ) -> None:
        self._timeout = timeout
        self._user_agent = user_agent
        self._max_body_bytes = max_body_bytes

    def get(self, url: str, *, headers: Mapping[str, str] | None = None) -> HttpResponse:
        if not url.startswith(("https://", "http://")):
            raise FetchError(f"{url}: only http(s) URLs are fetched")
        req_headers = {"User-Agent": self._user_agent}
        if headers:
            req_headers.update(headers)
        request = urllib.request.Request(url, headers=req_headers, method="GET")
        try:
            with urllib.request.urlopen(request, timeout=self._timeout) as resp:
                body = resp.read(self._max_body_bytes + 1)
                status = int(resp.status)
                resp_headers = {k.lower(): v for k, v in resp.headers.items()}
        except urllib.error.HTTPError as exc:
            raise FetchError(f"{url}: HTTP {exc.code} {exc.reason}") from exc
        except urllib.error.URLError as exc:
            raise FetchError(f"{url}: {exc.reason}") from exc
        except TimeoutError as exc:
            raise FetchError(f"{url}: timed out after {self._timeout}s") from exc
        except OSError as exc:
            raise FetchError(f"{url}: {exc}") from exc
        if len(body) > self._max_body_bytes:
            raise FetchError(f"{url}: response larger than {self._max_body_bytes} bytes")
        if not 200 <= status < 300:
            raise FetchError(f"{url}: HTTP {status}")
        return HttpResponse(url=url, status=status, headers=resp_headers, body=body)
