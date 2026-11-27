"""The real GitHub Issues client: the REST API over ``urllib`` (no new dependency).

``RestClient`` implements ``GitHubApi`` (see ``api.py``). It is built from the environment
(``RestClient.from_env``): ``GITHUB_TOKEN``, ``GITHUB_REPOSITORY`` (``owner/repo``) and
``GITHUB_API_URL`` (default ``https://api.github.com``; tests point it at a local fake).

The paths, methods, headers and paging below were checked against the official GitHub REST
documentation on 2026-11-27 (JST, before 16:30):

- Request headers (``Accept: application/vnd.github+json``, ``X-GitHub-Api-Version``,
  ``Authorization: Bearer <token>``, a ``User-Agent`` on every request):
  <https://docs.github.com/en/rest/using-the-rest-api/getting-started-with-the-rest-api>
- Paging (``per_page`` at most 100, follow the ``rel="next"`` URL of the ``Link`` header):
  <https://docs.github.com/en/rest/using-the-rest-api/using-pagination-in-the-rest-api>
- ``GET /repos/{owner}/{repo}/issues`` (``labels``, ``state``, ``per_page``, ``page``; the
  endpoint also returns pull requests, which carry a ``pull_request`` key),
  ``POST /repos/{owner}/{repo}/issues`` (201), ``PATCH /repos/{owner}/{repo}/issues/{n}`` (200):
  <https://docs.github.com/en/rest/issues/issues>
- ``GET`` and ``POST /repos/{owner}/{repo}/issues/{n}/comments`` (200, 201):
  <https://docs.github.com/en/rest/issues/comments>
- ``GET /repos/{owner}/{repo}/labels/{name}`` (200, 404) and
  ``POST /repos/{owner}/{repo}/labels`` (201; 422 for a failed validation):
  <https://docs.github.com/en/rest/issues/labels>
- Spacing of writes: "If you are making a large number of ``POST``, ``PATCH``, ``PUT``, or
  ``DELETE`` requests, wait at least one second between each request."
  <https://docs.github.com/en/rest/using-the-rest-api/best-practices-for-using-the-rest-api>
  (the secondary rate limits: <https://docs.github.com/en/rest/using-the-rest-api/rate-limits-for-the-rest-api>).
  Read in ``docs/ci.md`` section 3 ("Rate limits").

Behaviour worth knowing:

- Every error is a ``GitHubError`` of one line: the HTTP status, the call and GitHub's own
  ``message``. The token and the ``Authorization`` header are never in it.
- Two write requests (create, edit, comment, label) are at least ``WRITE_INTERVAL_SECONDS``
  (one second) apart, counted from the end of the earlier one; reads are not held back. The wait
  is skipped for a loopback address (the tests' fake server is not GitHub) and can be set with
  ``write_interval``. A 403 or 429 is an error like any other: it is not retried.
- A request has a time limit. Nothing is retried: a create whose answer was lost is found again
  by the marks in the Issue text, not by sending it twice.
- Redirects are not followed (a moved repository is an error, and the token never leaves the
  host it was meant for). A ``Link`` URL on another host is refused for the same reason.
- The token is sent over ``https`` only; plain ``http`` is accepted for a loopback address (the
  tests' fake server) and nothing else.
"""

from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping, Sequence
from typing import Any, Literal

from advisory_runbook.github.api import Comment, GitHubError, Issue

DEFAULT_API_URL = "https://api.github.com"
DEFAULT_TIMEOUT_SECONDS = 30.0
#: The version the reference pages of the Issues, comments and labels endpoints name.
API_VERSION = "2026-03-10"
USER_AGENT = "advisory-runbook"
#: The most GitHub returns in one page.
PER_PAGE = 100
#: A guard against a server that never stops giving a next page (100 items each).
MAX_PAGES = 1000
#: A response larger than this is refused.
MAX_BODY_BYTES = 16 * 1024 * 1024
#: The least time between two write requests (``POST``, ``PATCH``, ``PUT``, ``DELETE``).
WRITE_INTERVAL_SECONDS = 1.0
_WRITE_METHODS = frozenset({"POST", "PATCH", "PUT", "DELETE"})
#: The colour of a label this client creates (hex, no ``#``; GitHub's own default grey).
LABEL_COLOR = "ededed"
_MAX_REASON_CHARS = 200

_REPOSITORY = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")
_NEXT_LINK = re.compile(r'<([^>]*)>\s*;[^,]*\brel="?next"?')
_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Turn a redirect into an ``HTTPError`` (the token must not follow it)."""

    def redirect_request(
        self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str
    ) -> None:
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


class RestClient:
    """``GitHubApi`` over the REST API of one repository."""

    def __init__(
        self,
        *,
        token: str,
        repository: str,
        api_url: str = DEFAULT_API_URL,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        write_interval: float | None = None,
        sleep: Callable[[float], None] = time.sleep,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        """``write_interval`` is the least time between two writes in seconds; ``None`` means
        ``WRITE_INTERVAL_SECONDS``, or no wait for a loopback address. ``sleep`` and ``monotonic``
        are there for the tests, which replace the waiting."""
        if write_interval is not None and write_interval < 0:
            raise GitHubError("the interval between writes cannot be negative")
        if not token:
            raise GitHubError("the GitHub token is empty")
        if not _REPOSITORY.fullmatch(repository):
            raise GitHubError(f"the repository must look like owner/repo, got {repository!r}")
        self._origin, prefix = _split_api_url(api_url)
        self._repository = repository
        #: Every request path starts with this (a prefix such as ``/api/v3`` of an Enterprise
        #: server is part of ``GITHUB_API_URL``).
        self._repo_path = f"{prefix}/repos/{repository}"
        self._token = token
        self._timeout = timeout
        if write_interval is None:
            loopback = urllib.parse.urlsplit(self._origin).hostname in _LOOPBACK_HOSTS
            write_interval = 0.0 if loopback else WRITE_INTERVAL_SECONDS
        self._write_interval = write_interval
        self._sleep = sleep
        self._monotonic = monotonic
        #: When the last write request ended (``None`` before the first one).
        self._last_write_end: float | None = None

    def __repr__(self) -> str:
        return f"RestClient(repository={self._repository!r}, api={self._origin!r})"

    @classmethod
    def from_env(
        cls,
        environ: Mapping[str, str],
        *,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        write_interval: float | None = None,
        sleep: Callable[[float], None] = time.sleep,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> RestClient:
        """Build a client from ``GITHUB_TOKEN``, ``GITHUB_REPOSITORY``, ``GITHUB_API_URL``.

        A variable that is missing (or empty) is a ``GitHubError`` that names it, except
        ``GITHUB_API_URL``, which defaults to ``https://api.github.com``.
        """
        missing = [name for name in ("GITHUB_TOKEN", "GITHUB_REPOSITORY") if not environ.get(name)]
        if missing:
            raise GitHubError(f"missing environment variable: {', '.join(missing)}")
        return cls(
            token=environ["GITHUB_TOKEN"],
            repository=environ["GITHUB_REPOSITORY"],
            api_url=environ.get("GITHUB_API_URL") or DEFAULT_API_URL,
            timeout=timeout,
            write_interval=write_interval,
            sleep=sleep,
            monotonic=monotonic,
        )

    # -- GitHubApi -------------------------------------------------------------------------

    def list_issues(
        self, *, label: str, state: Literal["open", "closed", "all"] = "all"
    ) -> list[Issue]:
        query = urllib.parse.urlencode({"labels": label, "state": state, "per_page": PER_PAGE})
        issues: list[Issue] = []
        for row in self._pages(f"{self._repo_path}/issues?{query}"):
            if not isinstance(row, dict):
                raise GitHubError("GET issues: an item of the list is not an object")
            if "pull_request" in row:
                continue
            issues.append(_issue(row, "GET issues"))
        return issues

    def create_issue(self, *, title: str, body: str, labels: Sequence[str]) -> Issue:
        payload = {"title": title, "body": body, "labels": list(labels)}
        row = self._request("POST", f"{self._repo_path}/issues", payload, expect=(201,))
        return _issue(row, "POST issues")

    def update_issue(
        self,
        number: int,
        *,
        body: str | None = None,
        state: Literal["open", "closed"] | None = None,
    ) -> Issue:
        payload: dict[str, str] = {}
        if body is not None:
            payload["body"] = body
        if state is not None:
            payload["state"] = state
        if not payload:
            raise GitHubError(f"PATCH issues/{number}: nothing to change")
        row = self._request("PATCH", f"{self._repo_path}/issues/{number}", payload, expect=(200,))
        return _issue(row, f"PATCH issues/{number}")

    def list_comments(self, number: int) -> list[Comment]:
        path = f"{self._repo_path}/issues/{number}/comments?per_page={PER_PAGE}"
        what = f"GET issues/{number}/comments"
        comments: list[Comment] = []
        for row in self._pages(path):
            if not isinstance(row, dict):
                raise GitHubError(f"{what}: an item of the list is not an object")
            comments.append(_comment(row, what))
        return comments

    def create_comment(self, number: int, body: str) -> Comment:
        path = f"{self._repo_path}/issues/{number}/comments"
        row = self._request("POST", path, {"body": body}, expect=(201,))
        return _comment(row, f"POST issues/{number}/comments")

    def ensure_label(self, name: str) -> None:
        quoted = urllib.parse.quote(name, safe="")
        get_url = f"{self._origin}{self._repo_path}/labels/{quoted}"
        try:
            self._send("GET", get_url, None, expect=(200,))
            return
        except _HttpStatus as exc:
            if exc.status != 404:
                raise self._error(exc) from None
        post_url = f"{self._origin}{self._repo_path}/labels"
        try:
            self._send("POST", post_url, {"name": name, "color": LABEL_COLOR}, expect=(201,))
        except _HttpStatus as exc:
            if exc.status != 422:
                raise self._error(exc) from None
            # 422 is also what a label made a moment ago by another run answers: look again.
            try:
                self._send("GET", get_url, None, expect=(200,))
            except _HttpStatus:
                raise self._error(exc) from None

    # -- HTTP ------------------------------------------------------------------------------

    def _pages(self, first_path: str) -> list[Any]:
        """Every item of a list, following the ``rel="next"`` URL of the ``Link`` header."""
        items: list[Any] = []
        url = self._origin + first_path
        seen: set[str] = set()
        for _ in range(MAX_PAGES):
            seen.add(url)
            try:
                data, headers = self._send("GET", url, None, expect=(200,))
            except _HttpStatus as exc:
                raise self._error(exc) from None
            if not isinstance(data, list):
                raise GitHubError(f"GET {_path_of(url)}: the answer is not a list")
            items.extend(data)
            match = _NEXT_LINK.search(headers.get("link", ""))
            if match is None:
                return items
            url = urllib.parse.urljoin(url, match.group(1))
            if not url.startswith(self._origin + "/"):
                raise GitHubError(f"GET {_path_of(url)}: the next page is on another host")
            if url in seen:
                raise GitHubError(f"GET {_path_of(url)}: the next page repeats an earlier one")
        raise GitHubError(f"GET {first_path.split('?')[0]}: more than {MAX_PAGES} pages")

    def _request(
        self, method: str, path: str, payload: Mapping[str, Any] | None, *, expect: tuple[int, ...]
    ) -> Any:
        try:
            data, _ = self._send(method, self._origin + path, payload, expect=expect)
        except _HttpStatus as exc:
            raise self._error(exc) from None
        return data

    def _send(
        self,
        method: str,
        url: str,
        payload: Mapping[str, Any] | None,
        *,
        expect: tuple[int, ...],
    ) -> tuple[Any, dict[str, str]]:
        """One request. Raises ``_HttpStatus`` for an HTTP error status, ``GitHubError`` else."""
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": API_VERSION,
            "Authorization": f"Bearer {self._token}",
            "User-Agent": USER_AGENT,
        }
        data = None
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(url, data=data, headers=headers, method=method)
        what = f"{method} {_path_of(url)}"
        if method in _WRITE_METHODS:
            self._wait_for_write()
        try:
            with _OPENER.open(request, timeout=self._timeout) as response:
                status = int(response.status)
                raw = response.read(MAX_BODY_BYTES + 1)
                resp_headers = {k.lower(): v for k, v in response.headers.items()}
        except urllib.error.HTTPError as exc:
            try:
                raw_error = exc.read(MAX_BODY_BYTES)
            except OSError:
                raw_error = b""
            finally:
                exc.close()
            raise _HttpStatus(method, _path_of(url), exc.code, self._message(raw_error)) from None
        except urllib.error.URLError as exc:
            raise GitHubError(f"{what}: {self._scrub(str(exc.reason))}") from None
        except TimeoutError:
            raise GitHubError(f"{what}: timed out after {self._timeout:g}s") from None
        except OSError as exc:
            raise GitHubError(f"{what}: {self._scrub(str(exc))}") from None
        finally:
            if method in _WRITE_METHODS:
                self._last_write_end = self._monotonic()
        if len(raw) > MAX_BODY_BYTES:
            raise GitHubError(f"{what}: the answer is larger than {MAX_BODY_BYTES} bytes")
        if status not in expect:
            raise GitHubError(f"{what}: unexpected HTTP {status}")
        try:
            return json.loads(raw), resp_headers
        except ValueError:
            raise GitHubError(f"{what}: the answer is not JSON") from None

    def _wait_for_write(self) -> None:
        """Keep a write at least ``write_interval`` seconds after the end of the last one."""
        if self._last_write_end is None or self._write_interval <= 0:
            return
        remaining = self._write_interval - (self._monotonic() - self._last_write_end)
        if remaining > 0:
            self._sleep(remaining)

    # -- errors ----------------------------------------------------------------------------

    def _error(self, exc: _HttpStatus) -> GitHubError:
        reason = f"{exc.method} {exc.path}: HTTP {exc.status}"
        if exc.message:
            reason += f" {exc.message}"
        return GitHubError(reason)

    def _message(self, raw: bytes) -> str:
        """GitHub's own ``message`` of an error answer, on one line and without the token."""
        try:
            parsed = json.loads(raw)
        except ValueError:
            return ""
        if not isinstance(parsed, dict) or not isinstance(parsed.get("message"), str):
            return ""
        return self._scrub(parsed["message"])

    def _scrub(self, text: str) -> str:
        line = " ".join(text.split()).replace(self._token, "***")
        if len(line) > _MAX_REASON_CHARS:
            line = line[: _MAX_REASON_CHARS - 1] + "…"
        return line


class _HttpStatus(Exception):
    """An HTTP error status, before it is turned into the one-line ``GitHubError``."""

    def __init__(self, method: str, path: str, status: int, message: str) -> None:
        super().__init__(f"{method} {path}: HTTP {status}")
        self.method = method
        self.path = path
        self.status = status
        self.message = message


def _split_api_url(api_url: str) -> tuple[str, str]:
    """``(origin, path prefix)`` of the API URL; ``https`` only, except for a loopback host."""
    parts = urllib.parse.urlsplit(api_url.strip())
    try:
        host = parts.hostname
        parts.port  # noqa: B018 - raises ValueError for a bad port
    except ValueError:
        host = None
    if parts.scheme not in ("https", "http") or not host:
        raise GitHubError("GITHUB_API_URL must be an http(s) URL with a host")
    if parts.scheme == "http" and host not in _LOOPBACK_HOSTS:
        raise GitHubError("GITHUB_API_URL must use https (http is for a loopback address only)")
    if parts.username or parts.password or parts.query or parts.fragment:
        raise GitHubError("GITHUB_API_URL must not carry credentials, a query or a fragment")
    return f"{parts.scheme}://{parts.netloc}", parts.path.rstrip("/")


def _path_of(url: str) -> str:
    parts = urllib.parse.urlsplit(url)
    return parts.path + (f"?{parts.query}" if parts.query else "")


def _issue(row: Any, what: str) -> Issue:
    if not isinstance(row, dict):
        raise GitHubError(f"{what}: the answer is not an Issue")
    number, title, state, url = (
        row.get("number"),
        row.get("title"),
        row.get("state"),
        row.get("html_url"),
    )
    body = row.get("body")
    if (
        not isinstance(number, int)
        or isinstance(number, bool)
        or not isinstance(title, str)
        or state not in ("open", "closed")
        or not isinstance(url, str)
        or not (body is None or isinstance(body, str))
    ):
        raise GitHubError(f"{what}: the answer is not shaped like an Issue")
    names: list[str] = []
    for item in row.get("labels") or []:
        name = item.get("name") if isinstance(item, dict) else item
        if not isinstance(name, str):
            raise GitHubError(f"{what}: a label of the Issue has no name")
        names.append(name)
    return Issue(
        number=number,
        title=title,
        body=body or "",
        state=state,
        html_url=url,
        labels=tuple(names),
    )


def _comment(row: Any, what: str) -> Comment:
    if not isinstance(row, dict):
        raise GitHubError(f"{what}: the answer is not a comment")
    ident, body, url = row.get("id"), row.get("body"), row.get("html_url")
    if (
        not isinstance(ident, int)
        or isinstance(ident, bool)
        or not (body is None or isinstance(body, str))
        or not isinstance(url, str)
    ):
        raise GitHubError(f"{what}: the answer is not shaped like a comment")
    return Comment(id=ident, body=body or "", html_url=url)
