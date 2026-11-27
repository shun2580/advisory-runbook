"""The issue step against the fake GitHub API server (HTTP on 127.0.0.1, no real GitHub).

``HttpGitHub`` below is a small client of the six calls the issue step uses, written with
``urllib`` only, so these tests go through real HTTP, paging and the fake's own checks (it is
stricter than GitHub on purpose) without depending on the tool's own client.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Literal

from advisory_runbook.github.api import Comment, GitHubError, Issue
from advisory_runbook.issues import markers, publish_events
from advisory_runbook.issues.sanitize import neutralize
from tests.factories import advisory
from tests.fake_github.fixtures import fake_github  # noqa: F401
from tests.fake_github.server import FakeGitHub
from tests.issue_helpers import build
from tests.runbook_helpers import TEXT_A, release_event

CVE_A = "CVE-2026-100001"


class HttpGitHub:
    """The calls of ``GitHubApi``, over HTTP, for the fake server."""

    def __init__(self, gh: FakeGitHub) -> None:
        self._base = f"{gh.api_url}/repos/{gh.repository}"

    def _call(self, method: str, path: str, body: Any = None) -> tuple[Any, dict[str, str]]:
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(f"{self._base}{path}", data=data, method=method)
        request.add_header("Authorization", "Bearer test-token")
        request.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(request, timeout=5) as response:
                return json.loads(response.read()), dict(response.headers)
        except urllib.error.HTTPError as error:
            message = json.loads(error.read()).get("message", "")
            error.close()
            raise GitHubError(f"{method} {path} failed: HTTP {error.code} {message}") from None

    def _pages(self, path: str) -> list[Any]:
        rows: list[Any] = []
        page = 1
        while True:
            sep = "&" if "?" in path else "?"
            batch, headers = self._call("GET", f"{path}{sep}per_page=100&page={page}")
            rows.extend(batch)
            if 'rel="next"' not in headers.get("Link", ""):
                return rows
            page += 1

    @staticmethod
    def _issue(row: dict[str, Any]) -> Issue:
        return Issue(
            number=row["number"],
            title=row["title"],
            body=row["body"] or "",
            state=row["state"],
            html_url=row["html_url"],
            labels=tuple(label["name"] for label in row["labels"]),
        )

    def list_issues(
        self, *, label: str, state: Literal["open", "closed", "all"] = "all"
    ) -> list[Issue]:
        query = urllib.parse.urlencode({"labels": label, "state": state})
        return [self._issue(r) for r in self._pages(f"/issues?{query}") if "pull_request" not in r]

    def create_issue(self, *, title: str, body: str, labels: Sequence[str]) -> Issue:
        row, _ = self._call(
            "POST", "/issues", {"title": title, "body": body, "labels": list(labels)}
        )
        return self._issue(row)

    def update_issue(
        self,
        number: int,
        *,
        body: str | None = None,
        state: Literal["open", "closed"] | None = None,
    ) -> Issue:
        payload = {k: v for k, v in (("body", body), ("state", state)) if v is not None}
        row, _ = self._call("PATCH", f"/issues/{number}", payload)
        return self._issue(row)

    def list_comments(self, number: int) -> list[Comment]:
        return [
            Comment(id=r["id"], body=r["body"], html_url=r["html_url"])
            for r in self._pages(f"/issues/{number}/comments")
        ]

    def create_comment(self, number: int, body: str) -> Comment:
        r, _ = self._call("POST", f"/issues/{number}/comments", {"body": body})
        return Comment(id=r["id"], body=r["body"], html_url=r["html_url"])

    def ensure_label(self, name: str) -> None:
        try:
            self._call("GET", f"/labels/{urllib.parse.quote(name, safe='')}")
        except GitHubError:
            self._call("POST", "/labels", {"name": name})


def _big(count: int) -> Any:
    advs = [
        advisory(f"CVE-2026-{200000 + n}", text=f"Line one of {n}.\n" + (f"word{n} " * 120))
        for n in range(count)
    ]
    return release_event(*advs)


def test_an_issue_is_made_once_through_the_http_api(
    fake_github: FakeGitHub,  # noqa: F811
    tmp_path: Path,
) -> None:
    api = HttpGitHub(fake_github)
    event = release_event(advisory(CVE_A, text=TEXT_A))
    report, result, _ = build(tmp_path / "1", event)
    first = publish_events(report, result, api=api, lang="en")
    assert first.results[0].action == "created"
    stored = fake_github.issue(1)
    assert stored.title == "[advisory-runbook] nginx 1.2.4 security release (1 CVE)"
    assert stored.labels == ["advisory-runbook", "product:nginx"]
    assert sorted(fake_github.labels()) == ["advisory-runbook", "product:nginx"]
    assert (stored.body or "").startswith("<!-- advisory-runbook:event_key=nginx:release:1.2.4 -->")

    report2, result2, _ = build(tmp_path / "2", event)
    second = publish_events(report2, result2, api=api, lang="en")
    assert (second.results[0].action, second.results[0].issue_number) == ("already_exists", 1)
    assert fake_github.call_count("create_issue") == 1


def test_a_closed_issue_and_a_pull_request_are_handled_as_github_lists_them(
    fake_github: FakeGitHub,  # noqa: F811
    tmp_path: Path,
) -> None:
    api = HttpGitHub(fake_github)
    fake_github.add_pull_request(
        "a pull request",
        body="<!-- advisory-runbook:event_key=nginx:release:1.2.4 -->\n",
        labels=["advisory-runbook"],
    )
    number = fake_github.add_issue(
        "made earlier",
        body="<!-- advisory-runbook:event_key=nginx:release:1.2.4 -->\n\nold",
        labels=["advisory-runbook"],
        state="closed",
    )
    report, result, _ = build(tmp_path, release_event(advisory(CVE_A, text=TEXT_A)))
    out = publish_events(report, result, api=api, lang="en")
    assert (out.results[0].action, out.results[0].issue_number) == ("already_exists", number)
    assert fake_github.call_count("create_issue") == 0
    assert fake_github.issue(number).state == "closed"


def test_an_update_is_a_comment_and_not_twice_through_the_http_api(
    fake_github: FakeGitHub,  # noqa: F811
    tmp_path: Path,
) -> None:
    from tests.test_issues_publish import _update

    api = HttpGitHub(fake_github)
    report, result, _ = build(tmp_path / "1", release_event(advisory(CVE_A, text=TEXT_A)))
    publish_events(report, result, api=api, lang="en")
    for n in (2, 3):
        report, result, _ = build(tmp_path / str(n), _update())
        out = publish_events(report, result, api=api, lang="en")
    assert out.results[0].action == "comment_exists"
    assert len(fake_github.comments(1)) == 1


def test_a_long_body_goes_through_http_in_parts_and_all_of_it_is_there(
    fake_github: FakeGitHub,  # noqa: F811
    tmp_path: Path,
) -> None:
    api = HttpGitHub(fake_github)
    report, result, _ = build(tmp_path, _big(180), lang="en")
    out = publish_events(report, result, api=api, lang="en")
    assert out.results[0].action == "created"
    stored = fake_github.issue(1)
    comments = fake_github.comments(1)
    assert comments
    runbook = Path(result.results[0].markdown_path or "").read_text(encoding="utf-8")
    key = "nginx:release:1.2.4"
    texts = [stored.body or "", *(c.body for c in comments)]
    assert all(len(t.encode()) <= 60_000 for t in texts)
    total = markers.part_state(markers.encode(key), [markers.read_marks(t) for t in texts])
    assert total == (len(texts), frozenset(range(1, len(texts) + 1)))
    joined = (stored.body or "").partition("\n\n")[2].rpartition("\n\n")[0]
    joined += "".join(c.body.partition("\n\n")[2] for c in comments)
    assert joined == neutralize(runbook)


def test_a_comment_that_fails_midway_is_made_whole_the_next_time(
    fake_github: FakeGitHub,  # noqa: F811
    tmp_path: Path,
) -> None:
    api = HttpGitHub(fake_github)
    fake_github.fail_nth("create_comment", 2)
    event = _big(400)
    report, result, _ = build(tmp_path / "1", event, lang="en")
    first = publish_events(report, result, api=api, lang="en")
    item = first.results[0]
    assert item.status == "failed" and item.issue_number == 1
    assert "HTTP 500" in (item.reason or "")
    assert "\n" not in (item.reason or "")
    assert len(fake_github.comments(1)) == 1  # the issue and one comment: parts are missing
    report2, result2, _ = build(tmp_path / "2", event, lang="en")
    again = publish_events(report2, result2, api=api, lang="en")
    assert (again.results[0].status, again.results[0].action) == ("success", "already_exists")
    assert fake_github.call_count("create_issue") == 1
    key = "nginx:release:1.2.4"
    texts = [fake_github.issue(1).body or "", *(c.body for c in fake_github.comments(1))]
    state = markers.part_state(markers.encode(key), [markers.read_marks(t) for t in texts])
    assert state is not None and state[1] == frozenset(range(1, state[0] + 1))


def test_a_refused_request_is_a_failed_event_with_one_line(
    fake_github: FakeGitHub,  # noqa: F811
    tmp_path: Path,
) -> None:
    api = HttpGitHub(fake_github)
    fake_github.fail_nth("create_issue", 1, status=403, message="Resource not accessible")
    report, result, _ = build(tmp_path, release_event(advisory(CVE_A, text=TEXT_A)))
    out = publish_events(report, result, api=api, lang="en")
    item = out.results[0]
    assert (item.status, item.stage, item.action) == ("failed", "issue", None)
    assert "403" in (item.reason or "") and "test-token" not in (item.reason or "")
    assert fake_github.issues() == []
