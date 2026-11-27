"""An ``HttpClient`` that serves saved bodies by URL and records every request."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

from advisory_runbook.errors import FetchError
from advisory_runbook.http import HttpResponse

Reply = tuple[bytes, Mapping[str, str]]


@dataclass
class ReplayClient:
    """``routes`` maps a predicate on the URL to a reply; the first match wins."""

    routes: list[tuple[Callable[[str], bool], Reply]] = field(default_factory=list)
    requests: list[tuple[str, dict[str, str]]] = field(default_factory=list)

    def serve(
        self, match: Callable[[str], bool], body: bytes, headers: Mapping[str, str] | None = None
    ) -> None:
        self.routes.append((match, (body, dict(headers or {}))))

    def get(self, url: str, *, headers: Mapping[str, str] | None = None) -> HttpResponse:
        self.requests.append((url, dict(headers or {})))
        for match, (body, reply_headers) in self.routes:
            if match(url):
                return HttpResponse(url=url, status=200, headers=reply_headers, body=body)
        raise FetchError(f"{url}: HTTP 404 Not Found (no saved reply)")
