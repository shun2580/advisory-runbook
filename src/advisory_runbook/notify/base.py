"""What every notification part shares: the notice, the common interface, one HTTP POST.

A part (``slack.py``, ``webhook.py``) turns a ``Notice`` into one request to its own
destination. Nothing here knows about Slack or about the generic webhook.

Rules that hold for every part (they are checked by ``tests/test_notify_errors.py``):

* A destination is used only when its secret is set. No secret means no request and no
  failure (``notifiers_from_env`` simply leaves the part out).
* The URL and the signing key never appear in a log line or in an exception message.
  The exception is raised ``from None`` so the library's own exception (which may carry
  the URL) is not chained to it.
* The request has a time limit, is sent once (no retry) and is never redirected.
* Anything but a 2xx answer, a refused connection, a time-out or a bad URL is a
  ``NotifyError`` with a one-line message.
"""

from __future__ import annotations

import http.client
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Mapping
from dataclasses import dataclass
from typing import IO, Literal, Protocol

from pydantic import AwareDatetime

Lang = Literal["ja", "en"]
NoticeKind = Literal["issue_created", "update_commented", "failure_issue", "failure_renotify"]

#: How long one request may take (connect and read, each). The caller may pass another value.
DEFAULT_TIMEOUT_SECONDS = 10.0
#: Only the start of an answer is read; it is only ever looked at to name a known error.
MAX_RESPONSE_BYTES = 4096
#: Plain ``http`` is accepted only for these hosts (the fake receiver of the tests).
_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


@dataclass(frozen=True)
class Notice:
    """One thing to tell. Short on purpose: a summary and the Issue's URL, never the runbook."""

    kind: NoticeKind
    event_key: str | None
    product: str | None
    #: ``new_cve`` and ``advisory_update`` carry their subject here.
    version: str | None
    #: One line, made by the script (not by Claude).
    title: str
    #: ``(CVE id, the source's own severity word or None)``.
    cves: tuple[tuple[str, str | None], ...]
    needs_review: bool
    issue_url: str
    generated_at: AwareDatetime
    #: The language of the Slack wording (the title arrives already written in it).
    lang: Lang

    def __post_init__(self) -> None:
        if self.generated_at.tzinfo is None:
            raise ValueError("Notice.generated_at must be timezone-aware")


class NotifyError(Exception):
    """A notice could not be delivered. One line; never the URL or a key."""


class Notifier(Protocol):
    """One destination. ``send`` raises ``NotifyError`` on any failure."""

    name: str

    def send(self, notice: Notice) -> None: ...


@dataclass(frozen=True)
class PostResult:
    status: int
    body: bytes


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Never follow a redirect: the body (and its signature) must go to the configured URL only."""

    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: IO[bytes],
        code: int,
        msg: str,
        headers: http.client.HTTPMessage,
        newurl: str,
    ) -> urllib.request.Request | None:
        return None


def check_url(target: str, url: str) -> str:
    """Return ``url`` if it may be posted to, else raise (without echoing it)."""
    try:
        parts = urllib.parse.urlsplit(url)
        host = parts.hostname
    except ValueError:
        raise NotifyError(f"{target}: the webhook URL is not a valid URL") from None
    if host and (parts.scheme == "https" or (parts.scheme == "http" and host in _LOOPBACK_HOSTS)):
        return url
    raise NotifyError(f"{target}: the webhook URL must be an https URL")


def post(
    *,
    target: str,
    url: str,
    body: bytes,
    headers: Mapping[str, str],
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
) -> PostResult:
    """POST ``body`` once. Raises ``NotifyError`` if no answer came; the caller reads the status."""
    check_url(target, url)
    host = urllib.parse.urlsplit(url).hostname
    handlers: list[urllib.request.BaseHandler] = [_NoRedirect()]
    if host in _LOOPBACK_HOSTS:
        handlers.append(urllib.request.ProxyHandler({}))  # a local receiver is never proxied
    opener = urllib.request.build_opener(*handlers)
    request = urllib.request.Request(url, data=body, headers=dict(headers), method="POST")
    try:
        with opener.open(request, timeout=timeout) as resp:
            return PostResult(int(resp.status), resp.read(MAX_RESPONSE_BYTES))
    except urllib.error.HTTPError as exc:
        # An error status is an answer, not a transport failure; the caller decides.
        try:
            return PostResult(exc.code, exc.read(MAX_RESPONSE_BYTES))
        finally:
            exc.close()
    except urllib.error.URLError as exc:
        reason = exc.reason
        if isinstance(reason, TimeoutError):
            raise NotifyError(f"{target}: timed out after {timeout:g}s") from None
        raise NotifyError(f"{target}: request failed ({type(reason).__name__})") from None
    except TimeoutError:
        raise NotifyError(f"{target}: timed out after {timeout:g}s") from None
    except (OSError, http.client.HTTPException) as exc:
        raise NotifyError(f"{target}: request failed ({type(exc).__name__})") from None
