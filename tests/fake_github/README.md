# Fake GitHub Issues API

A small HTTP server for tests: `ThreadingHTTPServer` on `127.0.0.1`, a free port, no traffic beyond
this machine. It stands in for `api.github.com` so the Issue code can be tested end to end
without a token, a repository or the network. Nothing here ever contacts the real API.

## Use

```python
from tests.fake_github.fixtures import fake_github  # noqa: F401  (the pytest fixture)
from tests.fake_github.server import FakeGitHub


def test_something(fake_github: FakeGitHub) -> None:  # noqa: F811
    env = fake_github.env()  # GITHUB_API_URL, GITHUB_REPOSITORY, GITHUB_TOKEN
    client = RestClient.from_env(env)
    ...
    assert fake_github.issue(1).state == "closed"
```

Without pytest: `with FakeGitHub() as gh: ...`. The default is repository `example/repo` and the
token `test-token` (`FakeGitHub(token=None)` accepts any non-empty `Authorization`).

| What | How |
| --- | --- |
| Point the code at it | `gh.api_url`, `gh.repository`, `gh.env()` |
| Seed state | `add_issue(title, body=, labels=, state=)`, `add_pull_request(...)`, `add_comment(n, body)`, `add_label(name)` |
| Read what is stored | `issue(n)`, `issues()`, `comments(n)`, `labels()` (copies; pull requests are in `issues()`) |
| Read what arrived | `requests`, `requests_to(route)`, `call_count(route)` |
| Fail on purpose | `fail_nth(route, 2)`, `fail_nth(route, 1, status=502, apply=True)`, `fail_next(route, times=3)`, `fail_always(route, status=403)`, `clear_failures()` |

Routes are named `list_issues`, `create_issue`, `update_issue`, `list_comments`, `create_comment`,
`get_label`, `create_label`. Calls are counted per route from 1; a call refused with 401 is not
counted. `apply=True` makes the change and then answers with the failure (a lost answer): a client
that retries a create must not end up with two Issues.

## What it implements

All paths are under `/repos/{owner}/{repo}`.

| Method and path | Notes |
| --- | --- |
| `GET /issues` | `state` = `open` (default) / `closed` / `all`; `labels` (comma separated, an Issue must carry all of them, case-insensitive); `per_page` (default 30, above 100 is cut to 100); `page`; `Link` header with `next`, `last`, `prev`, `first`, left out when everything fits one page. Pull requests are mixed in and carry a `pull_request` key (they take a place in a page). Newest first; `direction=asc` reverses. |
| `POST /issues` | `title` (required), `body`, `labels`. 201. An Issue created without a body answers `"body": null`. A label that does not exist is created, as GitHub does for a user with push access. |
| `PATCH /issues/{n}` | `body`, `state` (`open` / `closed`), `title`, `labels`. 200. 404 for an unknown number. |
| `GET /issues/{n}/comments` | Ascending id; `per_page`, `page`, `Link` as above. 404 for an unknown number. |
| `POST /issues/{n}/comments` | `body` (required). 201. |
| `GET /labels/{name}` | 200, or 404 when the label does not exist. The name is URL-decoded. |
| `POST /labels` | `name` (required). 201. 422 `already_exists` when it exists (case-insensitive). |

Answers: no `Authorization` header, an unknown scheme (anything but `Bearer` or `token`) or a wrong
token is 401; a wrong `owner/repo`, an unknown path or method is 404; a body that is not a JSON
object is 400; a missing or invalid field is 422 with an `errors` entry. Every error body has a
`message`.

It is stricter than the real API on purpose, so a client that drifts from the documented API fails
in a test: an unknown query parameter on the two list routes is 422 (the fake implements only the
ones above), and so is a `sort` other than `created`.

Left out: rate-limit headers, `since`, assignees, milestones, redirects (301/410), `state_reason`,
the search API (the tool does not use it: its index lags behind).

## Where the paths and answers come from

Read on 2026-11-27 16:12 JST (official GitHub documentation only):

- List repository issues, Create an issue, Update an issue (and "every pull request is an issue",
  marked by the `pull_request` key): <https://docs.github.com/en/rest/issues/issues>
- List issue comments, Create an issue comment: <https://docs.github.com/en/rest/issues/comments>
- Get a label, Create a label: <https://docs.github.com/en/rest/issues/labels>
- The `Link` header, `per_page` (default 30, maximum 100) and `page`:
  <https://docs.github.com/en/rest/using-the-rest-api/using-pagination-in-the-rest-api>

The 401 answers follow the task of this fake (a missing `Authorization` header is refused); the
pages above do not list 401 per route.
