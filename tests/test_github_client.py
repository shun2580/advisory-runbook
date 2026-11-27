"""``RestClient`` against the fake GitHub API (HTTP on 127.0.0.1, never the real GitHub)."""

from __future__ import annotations

import json
import socket
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest

from advisory_runbook.github.api import GitHubError
from advisory_runbook.github.client import API_VERSION, RestClient
from tests.fake_github.fixtures import fake_github  # noqa: F401
from tests.fake_github.server import FakeGitHub

TOKEN = "test-token"
LABEL = "advisory-runbook"


def client_for(gh: FakeGitHub, *, timeout: float = 5.0) -> RestClient:
    return RestClient.from_env(gh.env(), timeout=timeout)


# -- the requests it sends -----------------------------------------------------------------


def test_every_request_carries_the_documented_headers(fake_github: FakeGitHub) -> None:  # noqa: F811
    api = client_for(fake_github)
    api.create_issue(title="t", body="b", labels=[LABEL])
    api.list_issues(label=LABEL)
    api.create_comment(1, "c")
    api.list_comments(1)
    api.update_issue(1, state="closed")
    api.ensure_label("x")
    assert len(fake_github.requests) == 7
    for request in fake_github.requests:
        assert request.headers["authorization"] == f"Bearer {TOKEN}"
        assert request.headers["accept"] == "application/vnd.github+json"
        assert request.headers["x-github-api-version"] == API_VERSION
        assert request.headers["user-agent"]
    posts = [r for r in fake_github.requests if r.method in ("POST", "PATCH")]
    assert posts
    assert all(r.headers["content-type"] == "application/json" for r in posts)


def test_the_repository_paths_and_methods_are_the_documented_ones(
    fake_github: FakeGitHub,  # noqa: F811
) -> None:
    api = client_for(fake_github)
    api.create_issue(title="t", body="b", labels=[LABEL])
    api.update_issue(1, body="new")
    api.list_issues(label=LABEL, state="open")
    api.create_comment(1, "c")
    api.list_comments(1)
    api.ensure_label("brand-new")
    seen = [(r.method, r.path) for r in fake_github.requests]
    base = "/repos/example/repo"
    assert seen == [
        ("POST", f"{base}/issues"),
        ("PATCH", f"{base}/issues/1"),
        ("GET", f"{base}/issues"),
        ("POST", f"{base}/issues/1/comments"),
        ("GET", f"{base}/issues/1/comments"),
        ("GET", f"{base}/labels/brand-new"),
        ("POST", f"{base}/labels"),
    ]
    assert fake_github.requests[2].query == {
        "labels": LABEL,
        "state": "open",
        "per_page": "100",
    }


# -- issues --------------------------------------------------------------------------------


def test_create_issue_returns_what_github_stored(fake_github: FakeGitHub) -> None:  # noqa: F811
    api = client_for(fake_github)
    issue = api.create_issue(title="A title", body="Body ☃", labels=[LABEL, "product:nginx"])
    assert (issue.number, issue.title, issue.body, issue.state) == (1, "A title", "Body ☃", "open")
    assert issue.labels == (LABEL, "product:nginx")
    assert issue.html_url.endswith("/example/repo/issues/1")
    stored = fake_github.issue(1)
    assert (stored.title, stored.body, stored.labels) == (
        "A title",
        "Body ☃",
        [LABEL, "product:nginx"],
    )


def test_a_null_body_becomes_an_empty_string(fake_github: FakeGitHub) -> None:  # noqa: F811
    fake_github.add_issue("no body", body=None, labels=[LABEL])
    (issue,) = client_for(fake_github).list_issues(label=LABEL)
    assert issue.body == ""


def test_list_issues_follows_every_page_and_leaves_pull_requests_out(
    fake_github: FakeGitHub,  # noqa: F811
) -> None:
    expected: set[int] = set()
    for n in range(230):
        if n % 7 == 0:
            fake_github.add_pull_request(f"pr {n}", labels=[LABEL])
        else:
            expected.add(fake_github.add_issue(f"issue {n}", labels=[LABEL]))
    fake_github.add_issue("other label", labels=["something-else"])
    issues = client_for(fake_github).list_issues(label=LABEL)
    assert {i.number for i in issues} == expected
    assert len(issues) == len(expected)
    assert all(i.title.startswith("issue ") for i in issues)
    # 230 items at 100 a page: three pages, each asked for with per_page=100.
    requests = fake_github.requests_to("list_issues")
    assert [r.query.get("page", "1") for r in requests] == ["1", "2", "3"]
    assert all(r.query["per_page"] == "100" for r in requests)


def test_list_issues_includes_closed_ones_unless_asked_for_open(
    fake_github: FakeGitHub,  # noqa: F811
) -> None:
    fake_github.add_issue("open one", labels=[LABEL])
    fake_github.add_issue("closed one", labels=[LABEL], state="closed")
    api = client_for(fake_github)
    assert sorted(i.title for i in api.list_issues(label=LABEL)) == ["closed one", "open one"]
    assert [i.title for i in api.list_issues(label=LABEL, state="open")] == ["open one"]
    assert [i.title for i in api.list_issues(label=LABEL, state="closed")] == ["closed one"]


def test_list_issues_with_no_match_is_an_empty_list(fake_github: FakeGitHub) -> None:  # noqa: F811
    assert client_for(fake_github).list_issues(label=LABEL) == []


def test_update_issue_sends_only_what_changes(fake_github: FakeGitHub) -> None:  # noqa: F811
    fake_github.add_issue("t", body="old", labels=[LABEL])
    api = client_for(fake_github)
    changed = api.update_issue(1, body="new body")
    assert (changed.body, changed.state) == ("new body", "open")
    assert fake_github.requests_to("update_issue")[0].json() == {"body": "new body"}
    closed = api.update_issue(1, state="closed")
    assert (closed.body, closed.state) == ("new body", "closed")
    assert fake_github.requests_to("update_issue")[1].json() == {"state": "closed"}
    both = api.update_issue(1, body="", state="open")
    assert (both.body, both.state) == ("", "open")
    assert fake_github.requests_to("update_issue")[2].json() == {"body": "", "state": "open"}


def test_update_issue_with_nothing_to_change_sends_nothing(
    fake_github: FakeGitHub,  # noqa: F811
) -> None:
    fake_github.add_issue("t", labels=[LABEL])
    with pytest.raises(GitHubError, match="nothing to change"):
        client_for(fake_github).update_issue(1)
    assert fake_github.requests == []


def test_update_of_an_unknown_issue_is_a_one_line_error(fake_github: FakeGitHub) -> None:  # noqa: F811
    with pytest.raises(GitHubError) as info:
        client_for(fake_github).update_issue(99, state="closed")
    assert "HTTP 404" in str(info.value)
    assert "\n" not in str(info.value)


# -- comments ------------------------------------------------------------------------------


def test_comments_are_created_and_listed_over_every_page(
    fake_github: FakeGitHub,  # noqa: F811
) -> None:
    fake_github.add_issue("t", labels=[LABEL])
    api = client_for(fake_github)
    first = api.create_comment(1, "first ☃")
    assert (first.body, first.html_url.startswith("http")) == ("first ☃", True)
    for n in range(2, 251):
        fake_github.add_comment(1, f"comment {n}")
    comments = api.list_comments(1)
    assert len(comments) == 250
    assert comments[0].id == first.id and comments[0].body == "first ☃"
    assert [c.body for c in comments[1:4]] == ["comment 2", "comment 3", "comment 4"]
    assert [c.id for c in comments] == sorted(c.id for c in comments)
    assert len(fake_github.requests_to("list_comments")) == 3


def test_a_comment_on_an_unknown_issue_is_an_error(fake_github: FakeGitHub) -> None:  # noqa: F811
    api = client_for(fake_github)
    with pytest.raises(GitHubError, match="HTTP 404"):
        api.create_comment(5, "x")
    with pytest.raises(GitHubError, match="HTTP 404"):
        api.list_comments(5)


# -- labels --------------------------------------------------------------------------------


def test_ensure_label_creates_a_missing_label_and_leaves_an_existing_one(
    fake_github: FakeGitHub,  # noqa: F811
) -> None:
    api = client_for(fake_github)
    api.ensure_label("product:nginx")
    assert fake_github.labels() == ["product:nginx"]
    assert fake_github.call_count("create_label") == 1
    api.ensure_label("product:nginx")
    assert fake_github.call_count("create_label") == 1
    assert fake_github.call_count("get_label") == 2
    fake_github.add_label("already-there")
    api.ensure_label("already-there")
    assert fake_github.call_count("create_label") == 1


def test_ensure_label_quotes_a_name_with_special_characters(
    fake_github: FakeGitHub,  # noqa: F811
) -> None:
    api = client_for(fake_github)
    api.ensure_label("needs review/ü #1")
    api.ensure_label("needs review/ü #1")
    assert fake_github.labels() == ["needs review/ü #1"]
    assert fake_github.call_count("create_label") == 1


def test_ensure_label_accepts_a_label_made_meanwhile_by_another_run(
    fake_github: FakeGitHub,  # noqa: F811
) -> None:
    fake_github.fail_nth("create_label", 1, status=422, apply=True)
    client_for(fake_github).ensure_label("raced")
    assert fake_github.labels() == ["raced"]


def test_ensure_label_fails_when_it_can_neither_find_nor_create_it(
    fake_github: FakeGitHub,  # noqa: F811
) -> None:
    fake_github.fail_always("create_label", status=403)
    with pytest.raises(GitHubError, match="HTTP 403"):
        client_for(fake_github).ensure_label("nope")
    assert fake_github.labels() == []


def test_ensure_label_does_not_create_when_the_look_up_itself_fails(
    fake_github: FakeGitHub,  # noqa: F811
) -> None:
    fake_github.fail_always("get_label", status=500)
    with pytest.raises(GitHubError, match="HTTP 500"):
        client_for(fake_github).ensure_label("x")
    assert fake_github.call_count("create_label") == 0


# -- errors --------------------------------------------------------------------------------


@pytest.mark.parametrize("status", [401, 403, 404, 422, 500, 502])
def test_an_error_status_is_a_one_line_github_error_without_the_token(
    fake_github: FakeGitHub,  # noqa: F811
    status: int,
) -> None:
    fake_github.fail_always("create_issue", status=status, message=f"bad {TOKEN}\nsecond line")
    api = client_for(fake_github)
    with pytest.raises(GitHubError) as info:
        api.create_issue(title="t", body="b", labels=[])
    text = str(info.value)
    assert f"HTTP {status}" in text
    assert "POST /repos/example/repo/issues" in text
    assert "\n" not in text
    assert TOKEN not in text
    assert "Bearer" not in text and "Authorization" not in text
    assert TOKEN not in repr(api) and TOKEN not in repr(info.value)


def test_a_wrong_token_is_a_401_that_does_not_show_either_token() -> None:
    with FakeGitHub(token="the-real-one") as gh:
        env = {**gh.env(), "GITHUB_TOKEN": "a-wrong-one"}
        with pytest.raises(GitHubError) as info:
            RestClient.from_env(env).list_issues(label=LABEL)
    assert "HTTP 401" in str(info.value)
    assert "a-wrong-one" not in str(info.value) and "the-real-one" not in str(info.value)


def test_every_route_turns_a_server_error_into_a_github_error(
    fake_github: FakeGitHub,  # noqa: F811
) -> None:
    fake_github.add_issue("t", labels=[LABEL])
    api = client_for(fake_github)
    calls: list[Callable[[], Any]] = [
        lambda: api.list_issues(label=LABEL),
        lambda: api.create_issue(title="t", body="b", labels=[]),
        lambda: api.update_issue(1, body="x"),
        lambda: api.list_comments(1),
        lambda: api.create_comment(1, "x"),
        lambda: api.ensure_label("x"),
    ]
    for route in ("list_issues", "create_issue", "update_issue", "list_comments", "create_comment"):
        fake_github.fail_always(route, status=500)
    fake_github.fail_always("get_label", status=500)
    for call in calls:
        with pytest.raises(GitHubError, match="HTTP 500"):
            call()


def test_a_failure_on_a_later_page_fails_the_whole_listing(
    fake_github: FakeGitHub,  # noqa: F811
) -> None:
    for n in range(150):
        fake_github.add_issue(f"i{n}", labels=[LABEL])
    fake_github.fail_nth("list_issues", 2, status=502)
    with pytest.raises(GitHubError, match="HTTP 502"):
        client_for(fake_github).list_issues(label=LABEL)


def test_nothing_is_sent_twice_after_an_error(fake_github: FakeGitHub) -> None:  # noqa: F811
    fake_github.fail_nth("create_issue", 1, status=502, apply=True)
    with pytest.raises(GitHubError):
        client_for(fake_github).create_issue(title="t", body="b", labels=[])
    assert fake_github.call_count("create_issue") == 1
    assert len(fake_github.issues()) == 1


def test_a_refused_connection_is_a_github_error_without_the_token() -> None:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    api = RestClient(token=TOKEN, repository="o/r", api_url=f"http://127.0.0.1:{port}", timeout=2)
    with pytest.raises(GitHubError) as info:
        api.list_issues(label=LABEL)
    assert "GET /repos/o/r/issues" in str(info.value)
    assert TOKEN not in str(info.value) and "\n" not in str(info.value)


# -- servers that misbehave ----------------------------------------------------------------

Reply = tuple[int, dict[str, str], bytes]


@contextmanager
def odd_server(respond: Callable[[str, str], Reply]) -> Iterator[str]:
    """A local server answering every request with ``respond(method, path)``."""
    stop = threading.Event()

    class Handler(BaseHTTPRequestHandler):
        def _serve(self) -> None:
            length = int(self.headers.get("Content-Length", "0") or "0")
            if length:
                self.rfile.read(length)
            status, headers, body = respond(self.command, self.path)
            if status == 0:  # never answer
                stop.wait(10)
                return
            self.send_response(status)
            for name, value in headers.items():
                self.send_header(name, value)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        do_GET = do_POST = do_PATCH = _serve

        def log_message(self, format: str, *args: Any) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        stop.set()
        server.shutdown()
        server.server_close()
        thread.join(5)


def json_reply(status: int, payload: Any, headers: dict[str, str] | None = None) -> Reply:
    return (
        status,
        {"Content-Type": "application/json", **(headers or {})},
        json.dumps(payload).encode(),
    )


def test_a_server_that_does_not_answer_times_out() -> None:
    with odd_server(lambda m, p: (0, {}, b"")) as url:
        api = RestClient(token=TOKEN, repository="o/r", api_url=url, timeout=0.4)
        with pytest.raises(GitHubError) as info:
            api.list_issues(label=LABEL)
    assert "timed out" in str(info.value)
    assert TOKEN not in str(info.value)


def test_a_redirect_is_an_error_and_is_not_followed() -> None:
    hits: list[str] = []

    def respond(method: str, path: str) -> Reply:
        hits.append(path)
        return 301, {"Location": "/somewhere/else"}, b""

    with odd_server(respond) as url:
        api = RestClient(token=TOKEN, repository="o/r", api_url=url)
        with pytest.raises(GitHubError, match="HTTP 301"):
            api.create_issue(title="t", body="b", labels=[])
    assert hits == ["/repos/o/r/issues"]


def test_a_next_page_on_another_host_is_refused() -> None:
    link = '<https://elsewhere.example/repos/o/r/issues?page=2>; rel="next"'
    with odd_server(lambda m, p: json_reply(200, [], {"Link": link})) as url:
        api = RestClient(token=TOKEN, repository="o/r", api_url=url)
        with pytest.raises(GitHubError, match="another host"):
            api.list_issues(label=LABEL)


def test_a_next_page_that_repeats_is_refused() -> None:
    def respond(method: str, path: str) -> Reply:
        return json_reply(200, [], {"Link": f'<{path}>; rel="next"'})

    with odd_server(respond) as url:
        api = RestClient(token=TOKEN, repository="o/r", api_url=url)
        with pytest.raises(GitHubError, match="repeats"):
            api.list_issues(label=LABEL)


def test_a_relative_next_link_and_other_rels_in_the_link_header_are_understood() -> None:
    def respond(method: str, path: str) -> Reply:
        if "page=2" in path:
            return json_reply(
                200, [], {"Link": '</x?page=1>; rel="prev", </x?page=2>; rel="first"'}
            )
        link = '</x?page=9>; rel="last", </repos/o/r/issues?page=2&per_page=100>; rel="next"'
        return json_reply(200, [], {"Link": link})

    with odd_server(respond) as url:
        api = RestClient(token=TOKEN, repository="o/r", api_url=url)
        assert api.list_issues(label=LABEL) == []


@pytest.mark.parametrize(
    ("reply", "message"),
    [
        ((200, {}, b"<html>nope</html>"), "not JSON"),
        (json_reply(200, {"not": "a list"}), "not a list"),
        (json_reply(200, ["a string"]), "not an object"),
        (
            json_reply(200, [{"number": 1, "title": "t", "state": "weird", "html_url": "u"}]),
            "shaped",
        ),
        (
            json_reply(200, [{"number": "1", "title": "t", "state": "open", "html_url": "u"}]),
            "shaped",
        ),
    ],
)
def test_an_answer_that_is_not_what_was_documented_is_an_error(reply: Reply, message: str) -> None:
    with odd_server(lambda m, p: reply) as url:
        api = RestClient(token=TOKEN, repository="o/r", api_url=url)
        with pytest.raises(GitHubError, match=message):
            api.list_issues(label=LABEL)


def test_a_success_status_other_than_the_documented_one_is_an_error() -> None:
    issue = {"number": 1, "title": "t", "state": "open", "html_url": "u", "labels": []}
    with odd_server(lambda m, p: json_reply(200, issue)) as url:
        api = RestClient(token=TOKEN, repository="o/r", api_url=url)
        with pytest.raises(GitHubError, match="unexpected HTTP 200"):
            api.create_issue(title="t", body="b", labels=[])


def test_an_error_answer_that_is_not_json_still_gives_one_line() -> None:
    with odd_server(lambda m, p: (503, {}, b"<html>\nbusy\n</html>")) as url:
        api = RestClient(token=TOKEN, repository="o/r", api_url=url)
        with pytest.raises(GitHubError) as info:
            api.list_issues(label=LABEL)
    assert (
        str(info.value)
        == "GET /repos/o/r/issues?labels=advisory-runbook&state=all&per_page=100: HTTP 503"
    )


def test_a_very_long_message_is_cut_to_one_short_line() -> None:
    with odd_server(lambda m, p: json_reply(500, {"message": "x " * 5000})) as url:
        api = RestClient(token=TOKEN, repository="o/r", api_url=url)
        with pytest.raises(GitHubError) as info:
            api.list_issues(label=LABEL)
    assert len(str(info.value)) < 400 and "\n" not in str(info.value)


def test_labels_given_as_plain_strings_are_read() -> None:
    row = {
        "number": 3,
        "title": "t",
        "state": "open",
        "html_url": "u",
        "body": None,
        "labels": ["a", {"name": "b"}],
    }
    with odd_server(lambda m, p: json_reply(200, [row])) as url:
        api = RestClient(token=TOKEN, repository="o/r", api_url=url)
        (issue,) = api.list_issues(label="a")
    assert issue.labels == ("a", "b") and issue.body == ""


# -- from_env ------------------------------------------------------------------------------


def test_from_env_reads_the_three_variables(fake_github: FakeGitHub) -> None:  # noqa: F811
    api = RestClient.from_env(fake_github.env())
    assert api.list_issues(label=LABEL) == []
    assert "example/repo" in repr(api) and fake_github.api_url in repr(api)


@pytest.mark.parametrize(
    ("env", "named"),
    [
        ({}, "GITHUB_TOKEN, GITHUB_REPOSITORY"),
        ({"GITHUB_REPOSITORY": "o/r"}, "GITHUB_TOKEN"),
        ({"GITHUB_TOKEN": TOKEN}, "GITHUB_REPOSITORY"),
        ({"GITHUB_TOKEN": "", "GITHUB_REPOSITORY": "o/r"}, "GITHUB_TOKEN"),
        ({"GITHUB_TOKEN": TOKEN, "GITHUB_REPOSITORY": ""}, "GITHUB_REPOSITORY"),
    ],
)
def test_from_env_names_the_missing_variables_and_nothing_else(
    env: dict[str, str], named: str
) -> None:
    with pytest.raises(GitHubError) as info:
        RestClient.from_env(env)
    assert str(info.value) == f"missing environment variable: {named}"


def test_the_api_url_defaults_to_github_and_an_empty_one_is_the_default() -> None:
    for extra in ({}, {"GITHUB_API_URL": ""}):
        env = {"GITHUB_TOKEN": TOKEN, "GITHUB_REPOSITORY": "o/r", **extra}
        assert "https://api.github.com" in repr(RestClient.from_env(env))


def test_a_trailing_slash_and_a_path_prefix_in_the_api_url_are_kept_right() -> None:
    seen: list[str] = []

    def respond(method: str, path: str) -> Reply:
        seen.append(path)
        return json_reply(200, [])

    with odd_server(respond) as url:
        env = {
            "GITHUB_TOKEN": TOKEN,
            "GITHUB_REPOSITORY": "o/r",
            "GITHUB_API_URL": f"{url}/api/v3/",
        }
        RestClient.from_env(env).list_issues(label=LABEL)
    assert seen[0].startswith("/api/v3/repos/o/r/issues?")


@pytest.mark.parametrize(
    "bad_url",
    [
        "http://api.github.com",
        "http://example.com:8080",
        "ftp://api.github.com",
        "api.github.com",
        "https://",
        "https://user:pass@api.github.com",
        "https://api.github.com?x=1",
        "https://api.github.com:notaport",
    ],
)
def test_an_api_url_that_could_leak_the_token_is_refused(bad_url: str) -> None:
    env = {"GITHUB_TOKEN": TOKEN, "GITHUB_REPOSITORY": "o/r", "GITHUB_API_URL": bad_url}
    with pytest.raises(GitHubError, match="GITHUB_API_URL") as info:
        RestClient.from_env(env)
    assert "pass" not in str(info.value) and TOKEN not in str(info.value)


@pytest.mark.parametrize("repository", ["noslash", "a/b/c", "a b/c", "/r", "o/", "o/r?x"])
def test_a_repository_that_is_not_owner_slash_repo_is_refused(repository: str) -> None:
    env = {"GITHUB_TOKEN": TOKEN, "GITHUB_REPOSITORY": repository}
    with pytest.raises(GitHubError, match="owner/repo"):
        RestClient.from_env(env)
