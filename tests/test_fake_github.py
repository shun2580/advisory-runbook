"""The fake GitHub API itself: what it accepts, what it remembers and how it fails.

These tests talk to it with ``urllib`` only (no client of the tool), so a change here is a
change in the fake and not in the code that will be tested against it.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any

from tests.fake_github.fixtures import fake_github  # noqa: F401
from tests.fake_github.server import FakeGitHub

TOKEN = "test-token"


def call(
    gh: FakeGitHub,
    method: str,
    path: str,
    body: Any = None,
    *,
    token: str | None = TOKEN,
    scheme: str = "Bearer",
    raw: bytes | None = None,
) -> tuple[int, Any, dict[str, str]]:
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
    request = urllib.request.Request(f"{gh.api_url}{path}", data=data, method=method)
    if token is not None:
        request.add_header("Authorization", f"{scheme} {token}")
    if data is not None:
        request.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            status, payload, headers = response.status, response.read(), dict(response.headers)
    except urllib.error.HTTPError as error:
        status, payload, headers = error.code, error.read(), dict(error.headers)
        error.close()
    return status, json.loads(payload), headers


ISSUES = "/repos/example/repo/issues"


def test_create_then_list_by_label(fake_github: FakeGitHub) -> None:  # noqa: F811
    status, created, _ = call(
        fake_github, "POST", ISSUES, {"title": "t", "body": "b", "labels": ["advisory-runbook"]}
    )
    assert status == 201
    assert created["number"] == 1
    assert created["state"] == "open"
    assert created["html_url"].endswith("/example/repo/issues/1")
    assert [label["name"] for label in created["labels"]] == ["advisory-runbook"]
    call(fake_github, "POST", ISSUES, {"title": "other", "labels": ["something-else"]})

    status, rows, headers = call(fake_github, "GET", f"{ISSUES}?labels=advisory-runbook&state=all")
    assert status == 200
    assert [row["number"] for row in rows] == [1]
    assert "Link" not in headers
    assert fake_github.issue(1).body == "b"
    assert fake_github.labels() == ["advisory-runbook", "something-else"]


def test_issue_without_a_body_comes_back_with_null(fake_github: FakeGitHub) -> None:  # noqa: F811
    _, created, _ = call(fake_github, "POST", ISSUES, {"title": "t"})
    assert created["body"] is None


def test_state_filter_defaults_to_open(fake_github: FakeGitHub) -> None:  # noqa: F811
    fake_github.add_issue("open one", labels=["x"])
    fake_github.add_issue("closed one", labels=["x"], state="closed")

    def numbers(query: str) -> list[int]:
        _, rows, _ = call(fake_github, "GET", f"{ISSUES}?labels=x{query}")
        return [row["number"] for row in rows]

    assert numbers("") == [1]
    assert numbers("&state=open") == [1]
    assert numbers("&state=closed") == [2]
    assert numbers("&state=all") == [2, 1]  # newest first, like the real list
    assert call(fake_github, "GET", f"{ISSUES}?state=bogus")[0] == 422


def test_labels_filter_needs_every_label(fake_github: FakeGitHub) -> None:  # noqa: F811
    fake_github.add_issue("a", labels=["one", "two"])
    fake_github.add_issue("b", labels=["one"])
    _, rows, _ = call(fake_github, "GET", f"{ISSUES}?labels=one,two&state=all")
    assert [row["title"] for row in rows] == ["a"]
    _, rows, _ = call(fake_github, "GET", f"{ISSUES}?labels=ONE&state=all")  # case-insensitive
    assert [row["title"] for row in rows] == ["b", "a"]


def test_pull_requests_are_mixed_in_and_marked(fake_github: FakeGitHub) -> None:  # noqa: F811
    fake_github.add_issue("issue", labels=["x"])
    pr = fake_github.add_pull_request("pr", labels=["x"])
    _, rows, _ = call(fake_github, "GET", f"{ISSUES}?labels=x&state=all")
    by_number = {row["number"]: row for row in rows}
    assert "pull_request" in by_number[pr]
    assert "pull_request" not in by_number[1]
    assert by_number[pr]["html_url"].endswith(f"/pull/{pr}")


def test_paging_follows_the_link_header(fake_github: FakeGitHub) -> None:  # noqa: F811
    for i in range(5):
        fake_github.add_issue(f"issue {i}", labels=["x"])
    seen: list[int] = []
    path = f"{ISSUES}?labels=x&state=all&per_page=2"
    pages = 0
    while True:
        _, rows, headers = call(fake_github, "GET", path)
        pages += 1
        seen += [row["number"] for row in rows]
        link = headers.get("Link", "")
        if 'rel="next"' not in link:
            break
        next_part = next(p for p in link.split(", ") if p.endswith('rel="next"'))
        url = next_part[1 : next_part.index(">")]
        assert url.startswith(fake_github.api_url)
        assert "per_page=2" in url
        path = url[len(fake_github.api_url) :]
    assert pages == 3
    assert seen == [5, 4, 3, 2, 1]


def test_link_header_has_first_and_prev_after_the_first_page(fake_github: FakeGitHub) -> None:  # noqa: F811
    for i in range(5):
        fake_github.add_issue(f"issue {i}", labels=["x"])
    _, rows, headers = call(fake_github, "GET", f"{ISSUES}?labels=x&state=all&per_page=2&page=3")
    assert [row["number"] for row in rows] == [1]
    assert 'rel="prev"' in headers["Link"]
    assert 'rel="first"' in headers["Link"]
    assert 'rel="next"' not in headers["Link"]


def test_pull_requests_take_a_place_in_a_page(fake_github: FakeGitHub) -> None:  # noqa: F811
    fake_github.add_issue("a", labels=["x"])
    fake_github.add_pull_request("pr", labels=["x"])
    fake_github.add_issue("b", labels=["x"])
    _, rows, headers = call(fake_github, "GET", f"{ISSUES}?labels=x&state=all&per_page=2")
    assert len(rows) == 2
    assert 'rel="next"' in headers["Link"]


def test_per_page_is_capped_at_100(fake_github: FakeGitHub) -> None:  # noqa: F811
    for i in range(101):
        fake_github.add_issue(f"issue {i}", labels=["x"])
    _, rows, headers = call(fake_github, "GET", f"{ISSUES}?labels=x&state=all&per_page=500")
    assert len(rows) == 100
    assert 'rel="next"' in headers["Link"]


def test_default_page_size_is_30(fake_github: FakeGitHub) -> None:  # noqa: F811
    for i in range(31):
        fake_github.add_issue(f"issue {i}", labels=["x"])
    _, rows, _ = call(fake_github, "GET", f"{ISSUES}?labels=x&state=all")
    assert len(rows) == 30


def test_unknown_query_parameter_is_refused(fake_github: FakeGitHub) -> None:  # noqa: F811
    status, payload, _ = call(fake_github, "GET", f"{ISSUES}?labels=x&milestone=1")
    assert status == 422
    assert "milestone" in payload["message"]


def test_update_body_and_state(fake_github: FakeGitHub) -> None:  # noqa: F811
    n = fake_github.add_issue("t", body="old", labels=["x"])
    status, updated, _ = call(fake_github, "PATCH", f"{ISSUES}/{n}", {"body": "new"})
    assert status == 200 and updated["body"] == "new" and updated["state"] == "open"
    status, updated, _ = call(fake_github, "PATCH", f"{ISSUES}/{n}", {"state": "closed"})
    assert status == 200 and updated["state"] == "closed" and updated["body"] == "new"
    assert fake_github.issue(n).state == "closed"
    assert call(fake_github, "PATCH", f"{ISSUES}/{n}", {"state": "bogus"})[0] == 422
    assert call(fake_github, "PATCH", f"{ISSUES}/99", {"body": "x"})[0] == 404


def test_comments_are_listed_in_order_and_paged(fake_github: FakeGitHub) -> None:  # noqa: F811
    n = fake_github.add_issue("t")
    for i in range(3):
        status, comment, _ = call(fake_github, "POST", f"{ISSUES}/{n}/comments", {"body": f"c{i}"})
        assert status == 201
        assert comment["html_url"].endswith(f"/issues/{n}#issuecomment-{comment['id']}")
    _, rows, headers = call(fake_github, "GET", f"{ISSUES}/{n}/comments?per_page=2")
    assert [row["body"] for row in rows] == ["c0", "c1"]
    assert 'rel="next"' in headers["Link"]
    _, rows, headers = call(fake_github, "GET", f"{ISSUES}/{n}/comments?per_page=2&page=2")
    assert [row["body"] for row in rows] == ["c2"]
    assert "Link" in headers  # prev and first
    assert [c.body for c in fake_github.comments(n)] == ["c0", "c1", "c2"]


def test_comment_on_a_missing_issue_and_an_empty_comment(fake_github: FakeGitHub) -> None:  # noqa: F811
    n = fake_github.add_issue("t")
    assert call(fake_github, "POST", f"{ISSUES}/99/comments", {"body": "x"})[0] == 404
    assert call(fake_github, "GET", f"{ISSUES}/99/comments")[0] == 404
    assert call(fake_github, "POST", f"{ISSUES}/{n}/comments", {})[0] == 422


def test_labels_get_and_create(fake_github: FakeGitHub) -> None:  # noqa: F811
    labels = "/repos/example/repo/labels"
    assert call(fake_github, "GET", f"{labels}/advisory-runbook")[0] == 404
    status, created, _ = call(
        fake_github, "POST", labels, {"name": "advisory-runbook", "color": "ededed"}
    )
    assert status == 201 and created["name"] == "advisory-runbook"
    status, found, _ = call(fake_github, "GET", f"{labels}/advisory-runbook")
    assert status == 200 and found["name"] == "advisory-runbook"
    assert call(fake_github, "POST", labels, {"name": "Advisory-Runbook"})[0] == 422  # exists
    fake_github.add_label("needs review")
    assert call(fake_github, "GET", f"{labels}/needs%20review")[0] == 200


def test_missing_or_wrong_credentials_are_401(fake_github: FakeGitHub) -> None:  # noqa: F811
    assert call(fake_github, "GET", ISSUES, token=None)[0] == 401
    assert call(fake_github, "GET", ISSUES, token="wrong")[0] == 401
    assert call(fake_github, "GET", ISSUES, scheme="Basic")[0] == 401
    assert call(fake_github, "GET", ISSUES, token=TOKEN, scheme="token")[0] == 200
    assert call(fake_github, "POST", ISSUES, {"title": "t"}, token=None)[0] == 401
    assert fake_github.issues() == []  # nothing was stored by the refused calls


def test_wrong_repository_and_unknown_path_are_404(fake_github: FakeGitHub) -> None:  # noqa: F811
    assert call(fake_github, "GET", "/repos/other/repo/issues")[0] == 404
    assert call(fake_github, "GET", "/repos/example/repo/nothing")[0] == 404
    assert call(fake_github, "DELETE", f"{ISSUES}/1")[0] == 404


def test_a_body_that_is_not_json_is_400(fake_github: FakeGitHub) -> None:  # noqa: F811
    assert call(fake_github, "POST", ISSUES, raw=b"{not json")[0] == 400
    assert call(fake_github, "POST", ISSUES, [1, 2])[0] == 400
    assert call(fake_github, "POST", ISSUES, {"body": "no title"})[0] == 422


def test_fail_nth_makes_only_that_call_fail(fake_github: FakeGitHub) -> None:  # noqa: F811
    fake_github.fail_nth("create_issue", 2)
    statuses = [call(fake_github, "POST", ISSUES, {"title": f"t{i}"})[0] for i in range(3)]
    assert statuses == [201, 500, 201]
    assert [i.title for i in fake_github.issues()] == [
        "t0",
        "t2",
    ]  # the failed call changed nothing
    assert fake_github.call_count("create_issue") == 3


def test_fail_nth_with_apply_keeps_the_change(fake_github: FakeGitHub) -> None:  # noqa: F811
    fake_github.fail_nth("create_issue", 1, status=502, apply=True)
    assert call(fake_github, "POST", ISSUES, {"title": "lost answer"})[0] == 502
    assert [i.title for i in fake_github.issues()] == ["lost answer"]


def test_fail_next_counts_down(fake_github: FakeGitHub) -> None:  # noqa: F811
    fake_github.fail_next("list_issues", times=2, status=503)
    statuses = [call(fake_github, "GET", ISSUES)[0] for _ in range(3)]
    assert statuses == [503, 503, 200]


def test_fail_always_and_clear(fake_github: FakeGitHub) -> None:  # noqa: F811
    n = fake_github.add_issue("t")
    fake_github.fail_always("create_comment", status=403, message="API rate limit exceeded")
    for _ in range(3):
        status, payload, _ = call(fake_github, "POST", f"{ISSUES}/{n}/comments", {"body": "x"})
        assert status == 403 and payload["message"] == "API rate limit exceeded"
    assert call(fake_github, "GET", f"{ISSUES}/{n}/comments")[0] == 200  # other routes work
    fake_github.clear_failures()
    assert call(fake_github, "POST", f"{ISSUES}/{n}/comments", {"body": "x"})[0] == 201


def test_a_refused_call_is_not_counted_for_injection(fake_github: FakeGitHub) -> None:  # noqa: F811
    fake_github.fail_nth("create_issue", 1)
    assert call(fake_github, "POST", ISSUES, {"title": "t"}, token=None)[0] == 401
    assert call(fake_github, "POST", ISSUES, {"title": "t"})[0] == 500  # still the 1st counted


def test_requests_are_recorded(fake_github: FakeGitHub) -> None:  # noqa: F811
    call(fake_github, "POST", ISSUES, {"title": "t", "labels": ["x"]})
    call(fake_github, "GET", f"{ISSUES}?labels=x")
    [created] = fake_github.requests_to("create_issue")
    assert created.method == "POST"
    assert created.json() == {"title": "t", "labels": ["x"]}
    assert created.headers["authorization"] == f"Bearer {TOKEN}"
    [listed] = fake_github.requests_to("list_issues")
    assert listed.query == {"labels": "x"}
    assert len(fake_github.requests) == 2


def test_env_names_the_three_variables(fake_github: FakeGitHub) -> None:  # noqa: F811
    env = fake_github.env()
    assert env["GITHUB_API_URL"].startswith("http://127.0.0.1:")
    assert env["GITHUB_REPOSITORY"] == "example/repo"
    assert env["GITHUB_TOKEN"] == TOKEN


def test_two_fakes_use_different_ports() -> None:
    with FakeGitHub() as first, FakeGitHub(owner="a", repo="b", token=None) as second:
        assert first.api_url != second.api_url
        assert call(second, "GET", "/repos/a/b/issues", token="anything")[0] == 200
