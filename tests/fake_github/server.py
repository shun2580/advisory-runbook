"""A fake GitHub Issues REST API for tests (127.0.0.1, a free port, nothing leaves this machine).

It speaks the part of the REST API that ``GitHubApi`` needs, with the paths, query parameters,
status codes, JSON fields and ``Link`` header documented at docs.github.com (see ``README.md``
for the pages and the date they were read). It remembers issues, comments and labels, so a test
can read what the code under test left behind, and it can be made to fail on chosen calls.

Use::

    with FakeGitHub() as gh:                # owner "example", repo "repo", token "test-token"
        env = gh.env()                      # GITHUB_API_URL, GITHUB_REPOSITORY, GITHUB_TOKEN
        ...                                 # run the code under test against gh.api_url
        gh.issue(1).body                    # what is stored now
        gh.comments(1)                      # the comments of Issue 1
        gh.requests_to("create_issue")      # what arrived, in order

Seeding (state that exists before the code under test runs)::

    n = gh.add_issue("title", body="text", labels=["advisory-runbook"], state="closed")
    gh.add_pull_request("a pull request", labels=["advisory-runbook"])
    # ... a pull request shows up in the Issues list, marked by a "pull_request" key
    gh.add_comment(n, "text")
    gh.add_label("advisory-runbook")

Failure injection. A route is named by what it does: ``list_issues``, ``create_issue``,
``update_issue``, ``list_comments``, ``create_comment``, ``get_label``, ``create_label``.
Calls are counted per route from 1; a call refused with 401 is not counted::

    gh.fail_nth("create_issue", 2)                 # the 2nd create_issue answers 500
    gh.fail_nth("create_issue", 2, status=502, apply=True)
                                                   # the change IS made, then the answer is 502
                                                   # (the answer got lost: retry must not duplicate)
    gh.fail_next("list_issues", times=3)           # the next three list_issues calls answer 500
    gh.fail_always("create_comment", status=403)   # every create_comment answers 403
    gh.clear_failures()

What it rejects (so a client that drifts from the documented API fails here, loudly): a missing
``Authorization`` header or a wrong token (401), a wrong ``owner/repo`` or an unknown number
(404), a body that is not JSON (400), invalid fields (422), and, on the two list routes, query
parameters this fake does not implement (422).

The server runs in a thread and is stopped on leaving the ``with`` block. It never contacts
anything: it only listens on the loopback address.
"""

from __future__ import annotations

import json
import math
import re
import threading
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import TracebackType
from typing import Any, Literal
from urllib.parse import parse_qsl, quote, unquote, urlencode, urlsplit

__all__ = ["FakeGitHub", "ReceivedRequest", "StoredComment", "StoredIssue"]

DEFAULT_PER_PAGE = 30
MAX_PER_PAGE = 100

Route = Literal[
    "list_issues",
    "create_issue",
    "update_issue",
    "list_comments",
    "create_comment",
    "get_label",
    "create_label",
]

_ROUTES: tuple[tuple[Route, str, re.Pattern[str]], ...] = (
    ("list_issues", "GET", re.compile(r"/issues")),
    ("create_issue", "POST", re.compile(r"/issues")),
    ("update_issue", "PATCH", re.compile(r"/issues/(\d+)")),
    ("list_comments", "GET", re.compile(r"/issues/(\d+)/comments")),
    ("create_comment", "POST", re.compile(r"/issues/(\d+)/comments")),
    ("get_label", "GET", re.compile(r"/labels/([^/]+)")),
    ("create_label", "POST", re.compile(r"/labels")),
)
_REPO_PATH = re.compile(r"/repos/([^/]+)/([^/]+)(/.*)")

_DEFAULT_MESSAGE = {
    400: "Problems parsing JSON",
    401: "Requires authentication",
    403: "Forbidden",
    404: "Not Found",
    422: "Validation Failed",
    500: "Server Error",
    502: "Bad Gateway",
    503: "Service Unavailable",
}
_LIST_ISSUES_PARAMS = frozenset({"state", "labels", "per_page", "page", "sort", "direction"})
_LIST_COMMENTS_PARAMS = frozenset({"per_page", "page"})


@dataclass(frozen=True)
class ReceivedRequest:
    method: str
    #: The path without the query string.
    path: str
    query: Mapping[str, str]
    #: Header names in lower case.
    headers: Mapping[str, str]
    body: bytes
    #: The route it was matched to, or ``None`` when no route matched.
    route: str | None

    def json(self) -> Any:
        return json.loads(self.body.decode("utf-8"))


@dataclass
class StoredComment:
    id: int
    body: str


@dataclass
class StoredIssue:
    number: int
    title: str
    #: ``None`` is what the API returns for an Issue created without a body.
    body: str | None
    state: Literal["open", "closed"]
    labels: list[str]
    is_pull_request: bool = False
    comments: list[StoredComment] = field(default_factory=list)


@dataclass
class _Failure:
    status: int
    message: str
    apply: bool
    on_calls: frozenset[int] | None
    remaining: int | None  # only used when on_calls is None; None = forever
    headers: Mapping[str, str] = field(default_factory=dict)


@dataclass
class _Reply:
    status: int
    payload: Any
    headers: dict[str, str] = field(default_factory=dict)


def _error(
    status: int, message: str | None = None, errors: list[dict[str, str]] | None = None
) -> _Reply:
    payload: dict[str, Any] = {"message": message or _DEFAULT_MESSAGE.get(status, "Error")}
    if errors:
        payload["errors"] = errors
    return _Reply(status, payload)


def _invalid(resource: str, field_name: str, code: str, message: str | None = None) -> _Reply:
    return _error(
        422,
        message,
        [{"resource": resource, "field": field_name, "code": code}],
    )


class FakeGitHub:
    def __init__(
        self,
        *,
        owner: str = "example",
        repo: str = "repo",
        token: str | None = "test-token",
    ) -> None:
        """``token``: the only accepted token; ``None`` accepts any non-empty Authorization."""
        self.owner = owner
        self.repo = repo
        self.token = token
        self._lock = threading.RLock()
        self._issues: dict[int, StoredIssue] = {}
        self._labels: list[str] = []
        self._requests: list[ReceivedRequest] = []
        self._calls: dict[str, int] = defaultdict(int)
        self._failures: dict[str, list[_Failure]] = defaultdict(list)
        self._next_number = 1
        self._next_comment_id = 5001
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def _serve(self) -> None:
                length = int(self.headers.get("Content-Length", "0") or "0")
                body = self.rfile.read(length) if length else b""
                headers = {k.lower(): v for k, v in self.headers.items()}
                host = headers.get("host") or outer._host()
                reply = outer._handle(self.command, self.path, headers, body, host)
                data = json.dumps(reply.payload).encode("utf-8")
                try:
                    self.send_response(reply.status)
                    self.send_header("Content-Type", "application/json; charset=utf-8")
                    self.send_header("Content-Length", str(len(data)))
                    for name, value in reply.headers.items():
                        self.send_header(name, value)
                    self.end_headers()
                    self.wfile.write(data)
                except (BrokenPipeError, ConnectionResetError):
                    pass

            do_GET = do_POST = do_PATCH = do_PUT = do_DELETE = _serve

            def log_message(self, format: str, *args: Any) -> None:
                return

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._server.daemon_threads = True
        self._thread = threading.Thread(
            target=self._server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True
        )

    # -- life cycle --------------------------------------------------------------------------

    def __enter__(self) -> FakeGitHub:
        self.start()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.stop()

    def start(self) -> None:
        if not self._thread.is_alive():
            self._thread.start()

    def stop(self) -> None:
        self._server.shutdown()
        self._server.server_close()
        if self._thread.is_alive():
            self._thread.join(timeout=5)

    def _host(self) -> str:
        return f"127.0.0.1:{self._server.server_address[1]}"

    # -- what the code under test is pointed at ----------------------------------------------

    @property
    def api_url(self) -> str:
        """Value for ``GITHUB_API_URL`` (no trailing slash)."""
        return f"http://{self._host()}"

    @property
    def repository(self) -> str:
        """Value for ``GITHUB_REPOSITORY``."""
        return f"{self.owner}/{self.repo}"

    def env(self) -> dict[str, str]:
        """The three variables the real client reads. ``GITHUB_TOKEN`` is the accepted token."""
        return {
            "GITHUB_API_URL": self.api_url,
            "GITHUB_REPOSITORY": self.repository,
            "GITHUB_TOKEN": self.token or "test-token",
        }

    # -- seeding -----------------------------------------------------------------------------

    def add_label(self, name: str) -> None:
        with self._lock:
            self._canonical_label(name)

    def add_issue(
        self,
        title: str,
        *,
        body: str | None = "",
        labels: Iterable[str] = (),
        state: Literal["open", "closed"] = "open",
    ) -> int:
        return self._add(title, body, labels, state, is_pull_request=False)

    def add_pull_request(
        self,
        title: str,
        *,
        body: str | None = "",
        labels: Iterable[str] = (),
        state: Literal["open", "closed"] = "open",
    ) -> int:
        """A pull request. The Issues routes list it too, marked by a ``pull_request`` key."""
        return self._add(title, body, labels, state, is_pull_request=True)

    def add_comment(self, number: int, body: str) -> int:
        with self._lock:
            issue = self._issues[number]
            comment = StoredComment(self._next_comment_id, body)
            self._next_comment_id += 1
            issue.comments.append(comment)
            return comment.id

    def _add(
        self,
        title: str,
        body: str | None,
        labels: Iterable[str],
        state: Literal["open", "closed"],
        *,
        is_pull_request: bool,
    ) -> int:
        with self._lock:
            number = self._next_number
            self._next_number += 1
            self._issues[number] = StoredIssue(
                number=number,
                title=title,
                body=body,
                state=state,
                labels=[self._canonical_label(name) for name in labels],
                is_pull_request=is_pull_request,
            )
            return number

    # -- reading what was left behind --------------------------------------------------------

    def issue(self, number: int) -> StoredIssue:
        """A copy of one stored Issue (``KeyError`` when there is none)."""
        with self._lock:
            stored = self._issues[number]
            return StoredIssue(
                stored.number,
                stored.title,
                stored.body,
                stored.state,
                list(stored.labels),
                stored.is_pull_request,
                [StoredComment(c.id, c.body) for c in stored.comments],
            )

    def issues(self) -> list[StoredIssue]:
        """Copies of everything stored (Issues and pull requests), by number."""
        with self._lock:
            return [self.issue(number) for number in sorted(self._issues)]

    def comments(self, number: int) -> list[StoredComment]:
        return self.issue(number).comments

    def labels(self) -> list[str]:
        with self._lock:
            return list(self._labels)

    @property
    def requests(self) -> list[ReceivedRequest]:
        with self._lock:
            return list(self._requests)

    def requests_to(self, route: Route) -> list[ReceivedRequest]:
        return [r for r in self.requests if r.route == route]

    def call_count(self, route: Route) -> int:
        """How many authorized calls reached ``route`` (failed ones included)."""
        with self._lock:
            return self._calls[route]

    # -- failure injection -------------------------------------------------------------------

    def fail_nth(
        self,
        route: Route,
        *calls: int,
        status: int = 500,
        message: str | None = None,
        apply: bool = False,
    ) -> None:
        """The given call numbers of ``route`` (1 = the first) answer ``status``.

        ``apply=True``: the change is made first and only the answer is replaced.
        """
        self._add_failure(route, status, message, apply, frozenset(calls), None)

    def fail_next(
        self,
        route: Route,
        *,
        times: int = 1,
        status: int = 500,
        message: str | None = None,
        apply: bool = False,
    ) -> None:
        """The next ``times`` calls of ``route`` answer ``status``."""
        self._add_failure(route, status, message, apply, None, times)

    def fail_always(
        self,
        route: Route,
        *,
        status: int = 403,
        message: str | None = None,
    ) -> None:
        """Every call of ``route`` answers ``status`` from now on."""
        self._add_failure(route, status, message, False, None, None)

    def clear_failures(self) -> None:
        with self._lock:
            self._failures.clear()

    def _add_failure(
        self,
        route: str,
        status: int,
        message: str | None,
        apply: bool,
        on_calls: frozenset[int] | None,
        remaining: int | None,
    ) -> None:
        with self._lock:
            self._failures[route].append(
                _Failure(
                    status,
                    message or _DEFAULT_MESSAGE.get(status, "Error"),
                    apply,
                    on_calls,
                    remaining,
                )
            )

    def _take_failure(self, route: str, call_no: int) -> _Failure | None:
        for failure in self._failures[route]:
            if failure.on_calls is not None:
                if call_no in failure.on_calls:
                    return failure
            elif failure.remaining is None:
                return failure
            elif failure.remaining > 0:
                failure.remaining -= 1
                return failure
        return None

    # -- the API itself ----------------------------------------------------------------------

    def _handle(
        self,
        method: str,
        target: str,
        headers: Mapping[str, str],
        body: bytes,
        host: str,
    ) -> _Reply:
        parts = urlsplit(target)
        query_pairs = parse_qsl(parts.query, keep_blank_values=True)
        query = dict(query_pairs)
        with self._lock:
            route, groups, remainder_ok = self._match(method, parts.path)
            self._requests.append(
                ReceivedRequest(method, parts.path, query, dict(headers), body, route)
            )
            if not remainder_ok:
                return _error(404)
            denied = self._authorize(headers.get("authorization"))
            if denied is not None:
                return denied
            if route is None:
                return _error(404)
            self._calls[route] += 1
            failure = self._take_failure(route, self._calls[route])
            if failure is not None:
                if failure.apply:
                    self._run(route, groups, parts.path, query, body, host)
                return _error(failure.status, failure.message)
            return self._run(route, groups, parts.path, query, body, host)

    def _match(self, method: str, path: str) -> tuple[Route | None, tuple[str, ...], bool]:
        found = _REPO_PATH.fullmatch(path)
        if found is None:
            return None, (), False
        owner, repo, rest = found.groups()
        if owner.lower() != self.owner.lower() or repo.lower() != self.repo.lower():
            return None, (), False
        for name, verb, pattern in _ROUTES:
            matched = pattern.fullmatch(rest)
            if matched is not None and verb == method:
                return name, matched.groups(), True
        return None, (), True

    def _authorize(self, header: str | None) -> _Reply | None:
        if not header or not header.strip():
            return _error(401, "Requires authentication")
        scheme, _, value = header.partition(" ")
        value = value.strip()
        if scheme.lower() not in ("bearer", "token") or not value:
            return _error(401, "Bad credentials")
        if self.token is not None and value != self.token:
            return _error(401, "Bad credentials")
        return None

    def _run(
        self,
        route: Route,
        groups: tuple[str, ...],
        path: str,
        query: Mapping[str, str],
        raw_body: bytes,
        host: str,
    ) -> _Reply:
        if route == "list_issues":
            return self._list_issues(path, query, host)
        if route == "list_comments":
            return self._list_comments(int(groups[0]), path, query, host)
        if route == "get_label":
            return self._get_label(unquote(groups[0]))
        payload, bad = self._json_object(raw_body)
        if bad is not None:
            return bad
        if route == "create_issue":
            return self._create_issue(payload, host)
        if route == "update_issue":
            return self._update_issue(int(groups[0]), payload, host)
        if route == "create_comment":
            return self._create_comment(int(groups[0]), payload)
        return self._create_label(payload)

    # -- routes ------------------------------------------------------------------------------

    def _list_issues(self, path: str, query: Mapping[str, str], host: str) -> _Reply:
        unknown = sorted(set(query) - _LIST_ISSUES_PARAMS)
        if unknown:
            return _error(422, f"this fake does not implement the parameter {unknown[0]}")
        state = query.get("state", "open")
        if state not in ("open", "closed", "all"):
            return _invalid("Issue", "state", "invalid")
        if query.get("sort", "created") != "created":
            return _error(422, "this fake sorts by created only")
        direction = query.get("direction", "desc")
        if direction not in ("asc", "desc"):
            return _invalid("Issue", "direction", "invalid")
        wanted = (
            [name.lower() for name in query["labels"].split(",") if name]
            if "labels" in query
            else []
        )
        rows = [
            issue
            for issue in self._issues.values()
            if (state == "all" or issue.state == state)
            and all(any(label.lower() == w for label in issue.labels) for w in wanted)
        ]
        rows.sort(key=lambda issue: issue.number, reverse=direction == "desc")
        return self._page(rows, path, query, host, lambda issue: self._issue_json(issue, host))

    def _list_comments(self, number: int, path: str, query: Mapping[str, str], host: str) -> _Reply:
        unknown = sorted(set(query) - _LIST_COMMENTS_PARAMS)
        if unknown:
            return _error(422, f"this fake does not implement the parameter {unknown[0]}")
        issue = self._issues.get(number)
        if issue is None:
            return _error(404)
        rows = sorted(issue.comments, key=lambda comment: comment.id)
        return self._page(rows, path, query, host, lambda c: self._comment_json(issue, c, host))

    def _create_issue(self, payload: dict[str, Any], host: str) -> _Reply:
        title = payload.get("title")
        if isinstance(title, int) and not isinstance(title, bool):
            title = str(title)
        if not isinstance(title, str) or not title.strip():
            return _invalid("Issue", "title", "missing_field")
        body = payload.get("body")
        if body is not None and not isinstance(body, str):
            return _invalid("Issue", "body", "invalid")
        names, bad = self._label_names(payload.get("labels", []))
        if bad is not None:
            return bad
        number = self._add(title, body, names, "open", is_pull_request=False)
        return _Reply(201, self._issue_json(self._issues[number], host))

    def _update_issue(self, number: int, payload: dict[str, Any], host: str) -> _Reply:
        issue = self._issues.get(number)
        if issue is None:
            return _error(404)
        if "state" in payload and payload["state"] not in ("open", "closed"):
            return _invalid("Issue", "state", "invalid")
        if (
            "body" in payload
            and payload["body"] is not None
            and not isinstance(payload["body"], str)
        ):
            return _invalid("Issue", "body", "invalid")
        if "title" in payload and (
            not isinstance(payload["title"], str) or not payload["title"].strip()
        ):
            return _invalid("Issue", "title", "invalid")
        names: list[str] | None = None
        if "labels" in payload:
            names, bad = self._label_names(payload["labels"])
            if bad is not None:
                return bad
        if "state" in payload:
            issue.state = payload["state"]
        if "body" in payload:
            issue.body = payload["body"]
        if "title" in payload:
            issue.title = payload["title"]
        if names is not None:
            issue.labels = names
        return _Reply(200, self._issue_json(issue, host))

    def _create_comment(self, number: int, payload: dict[str, Any]) -> _Reply:
        issue = self._issues.get(number)
        if issue is None:
            return _error(404)
        body = payload.get("body")
        if not isinstance(body, str) or not body:
            return _invalid("IssueComment", "body", "missing_field")
        comment = StoredComment(self._next_comment_id, body)
        self._next_comment_id += 1
        issue.comments.append(comment)
        return _Reply(201, self._comment_json(issue, comment, self._host()))

    def _get_label(self, name: str) -> _Reply:
        for existing in self._labels:
            if existing.lower() == name.lower():
                return _Reply(200, self._label_json(existing, self._host()))
        return _error(404)

    def _create_label(self, payload: dict[str, Any]) -> _Reply:
        name = payload.get("name")
        if not isinstance(name, str) or not name.strip():
            return _invalid("Label", "name", "missing_field")
        if any(existing.lower() == name.lower() for existing in self._labels):
            return _invalid("Label", "name", "already_exists")
        self._labels.append(name)
        return _Reply(201, self._label_json(name, self._host()))

    # -- helpers -----------------------------------------------------------------------------

    @staticmethod
    def _json_object(raw: bytes) -> tuple[dict[str, Any], _Reply | None]:
        try:
            payload = json.loads(raw.decode("utf-8")) if raw else {}
        except (UnicodeDecodeError, ValueError):
            return {}, _error(400)
        if not isinstance(payload, dict):
            return {}, _error(400)
        return payload, None

    def _canonical_label(self, name: str) -> str:
        """The stored spelling of a label; creates it when it does not exist yet."""
        for existing in self._labels:
            if existing.lower() == name.lower():
                return existing
        self._labels.append(name)
        return name

    def _label_names(self, value: Any) -> tuple[list[str], _Reply | None]:
        """Labels of a request body. Like GitHub, a label that does not exist is created."""
        if not isinstance(value, list):
            return [], _invalid("Issue", "labels", "invalid")
        names: list[str] = []
        for item in value:
            name = item.get("name") if isinstance(item, dict) else item
            if not isinstance(name, str) or not name.strip():
                return [], _invalid("Issue", "labels", "invalid")
            canonical = self._canonical_label(name)
            if canonical not in names:
                names.append(canonical)
        return names, None

    def _base(self, host: str) -> str:
        return f"http://{host}/repos/{self.owner}/{self.repo}"

    def _web(self, host: str) -> str:
        return f"http://{host}/{self.owner}/{self.repo}"

    def _issue_json(self, issue: StoredIssue, host: str) -> dict[str, Any]:
        api = f"{self._base(host)}/issues/{issue.number}"
        kind = "pull" if issue.is_pull_request else "issues"
        data: dict[str, Any] = {
            "id": 100000 + issue.number,
            "number": issue.number,
            "title": issue.title,
            "body": issue.body,
            "state": issue.state,
            "url": api,
            "html_url": f"{self._web(host)}/{kind}/{issue.number}",
            "labels": [self._label_json(name, host) for name in issue.labels],
            "comments": len(issue.comments),
        }
        if issue.is_pull_request:
            data["pull_request"] = {
                "url": f"{self._base(host)}/pulls/{issue.number}",
                "html_url": f"{self._web(host)}/pull/{issue.number}",
            }
        return data

    def _comment_json(
        self, issue: StoredIssue, comment: StoredComment, host: str
    ) -> dict[str, Any]:
        return {
            "id": comment.id,
            "body": comment.body,
            "url": f"{self._base(host)}/issues/comments/{comment.id}",
            "html_url": f"{self._web(host)}/issues/{issue.number}#issuecomment-{comment.id}",
            "issue_url": f"{self._base(host)}/issues/{issue.number}",
        }

    def _label_json(self, name: str, host: str) -> dict[str, Any]:
        return {
            "id": 200000 + self._labels.index(name),
            "name": name,
            "url": f"{self._base(host)}/labels/{quote(name)}",
            "color": "ededed",
            "default": False,
            "description": None,
        }

    def _page(
        self,
        rows: Sequence[Any],
        path: str,
        query: Mapping[str, str],
        host: str,
        render: Any,
    ) -> _Reply:
        per_page = _positive_int(query.get("per_page"), DEFAULT_PER_PAGE)
        per_page = min(per_page, MAX_PER_PAGE)
        page = _positive_int(query.get("page"), 1)
        total_pages = max(1, math.ceil(len(rows) / per_page))
        start = (page - 1) * per_page
        reply = _Reply(200, [render(row) for row in rows[start : start + per_page]])
        links: list[str] = []
        base = f"http://{host}{path}"
        if total_pages > 1:

            def link(target: int, rel: str) -> None:
                params = [(k, v) for k, v in query.items() if k != "page"] + [("page", str(target))]
                links.append(f'<{base}?{urlencode(params)}>; rel="{rel}"')

            if page < total_pages:
                link(page + 1, "next")
                link(total_pages, "last")
            if page > 1:
                link(1, "first")
                link(min(page - 1, total_pages), "prev")
        if links:
            reply.headers["Link"] = ", ".join(links)
        return reply


def _positive_int(value: str | None, default: int) -> int:
    try:
        number = int(value) if value is not None else default
    except ValueError:
        return default
    return number if number >= 1 else default
