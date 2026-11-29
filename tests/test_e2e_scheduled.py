"""``run-scheduled`` and ``run-manual`` as real processes, seen from the outside.

Every run here is ``python -m advisory_runbook run-scheduled|run-manual`` started as a child
process (see ``test_e2e_scheduled_child``). What the tool talks to is real as far as the tool can
see, and all of it is on this machine:

* ``claude`` is the fake of ``tests/fake_claude``, first on ``PATH`` (as in the end-to-end test of
  the runbook step);
* the GitHub API is ``tests/fake_github`` on 127.0.0.1, reached over HTTP through ``GITHUB_API_URL``
  by the real REST client;
* Slack and the generic webhook are ``tests/fake_webhook`` on 127.0.0.1;
* the four sources are saved documents, and a URL without a saved document is a failed fetch (the
  child has no network client at all);
* the secrets are made-up values (``SECRETS``). After every test, and in a test of its own, nothing
  the tool printed or wrote -- standard output and error, the files, the Issues and comments, the
  bodies of the notices, what the fake ``claude`` saw -- may contain one of them.

The record the runs start from is made by the tool's own ``check`` on the saved documents, with the
release (or the advisory) of the case taken out of it, so that the next run finds it new.

The docstring of each test says which behaviour of the specification it covers.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import string
import subprocess
import sys
import tempfile
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from advisory_runbook.models import Product, Severity
from advisory_runbook.run import run_check
from advisory_runbook.state import State, dump_state, load_state
from tests.fake_claude import Case, FakeClaude, install, mutations
from tests.fake_github.server import FakeGitHub, StoredIssue
from tests.fake_webhook import FakeWebhook
from tests.test_runbook_header import _client

REPO = Path(__file__).resolve().parents[1]
CHILD = "tests.test_e2e_scheduled_child"

#: The day of the saved documents (the clock of every run, unless a test moves it).
NOW = datetime(2026, 11, 27, 1, 30, tzinfo=UTC)
FIRST_SEEN = NOW - timedelta(days=7)

#: Made-up values. None of them may be found in anything the tool printed or wrote.
GITHUB_TOKEN = "ghs_FAKE0123456789abcdefTOKEN"
OAUTH_TOKEN = "sk-ant-oat01-FAKE-oauth-0123456789"
API_KEY = "sk-ant-api03-FAKE-key-9876543210"
SLACK_SECRET = "TFAKE0/BFAKE0/slackFAKEsecret12345"
GENERIC_SECRET = "genericFAKEpath67890"
HMAC_KEY = "hmac-FAKE-key-abcdef0123456789"
SECRETS = (GITHUB_TOKEN, OAUTH_TOKEN, API_KEY, SLACK_SECRET, GENERIC_SECRET, HMAC_KEY)
SLACK_PATH = f"/services/{SLACK_SECRET}"
GENERIC_PATH = f"/hook/{GENERIC_SECRET}"

NGINX_EVENT = "nginx:release:1.30.8"
PHP_EVENT = "php:release:8.4.28"
APACHE_UPDATE = "apache:update:CVE-2006-20001"
SIGNATURE = "x-advisory-runbook-signature"

#: Claude answers with a quotation that is not in the evidence: the check of the runbook fails.
BAD_QUOTE: Case = mutations({"op": "quote_one_char", "index": 0})
URGENCY_WORDS = ("緊急", "優先", "至急", "urgent", "priority", "immediately")


# ---------------------------------------------------------------------------
# the record the runs start from
# ---------------------------------------------------------------------------


def _fresh_state() -> State:
    """What the tool's first run writes for the saved documents (events: none)."""
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "state.json"
        report = run_check(
            list(Product),
            client=_client(),
            state_path=path,
            now=FIRST_SEEN,
            today=FIRST_SEEN.date(),
        )
        assert report.exit_code == 0 and report.events == ()
        return load_state(path)


_FRESH: State | None = None


def fresh_state() -> State:
    global _FRESH
    if _FRESH is None:
        _FRESH = _fresh_state()
    return _FRESH


def without_release(state: State, product: Product, version: str) -> State:
    """The record as it was before ``version`` came out: the release and the advisories fixed in
    it are unknown, so the next run reports the release as new."""
    record = state.products[product]
    releases = {k: v for k, v in record.releases.items() if k != version}
    advisories = {k: v for k, v in record.advisories.items() if version not in v.fixed_versions}
    assert len(releases) == len(record.releases) - 1
    changed = record.model_copy(update={"releases": releases, "advisories": advisories})
    return state.model_copy(update={"products": {**state.products, product: changed}})


def with_changed_advisory(state: State, product: Product, advisory_id: str) -> State:
    """The record as it was before the source changed the advisory: the next run reports an
    ``advisory_update``."""
    record = state.products[product]
    old = record.advisories[advisory_id].model_copy(
        update={"content_hash": "0" * 64, "severity": Severity.LOW}
    )
    changed = record.model_copy(update={"advisories": {**record.advisories, advisory_id: old}})
    return state.model_copy(update={"products": {**state.products, product: changed}})


# ---------------------------------------------------------------------------
# the world of one test
# ---------------------------------------------------------------------------


@dataclass
class Run:
    proc: subprocess.CompletedProcess[str]
    done: dict[str, Any]
    out_dir: Path
    claude: FakeClaude
    command: str

    @property
    def code(self) -> int:
        return self.proc.returncode

    @property
    def stderr(self) -> str:
        return self.proc.stderr

    @property
    def claude_calls(self) -> list[dict[str, Any]]:
        return self.claude.calls()

    @property
    def summary(self) -> dict[str, str]:
        """The one line of numbers at the end of standard error."""
        lines = [x for x in self.stderr.splitlines() if "run: " in x and "=" in x]
        assert lines, self.stderr
        return dict(pair.split("=", 1) for pair in lines[-1].split("run: ", 1)[1].split()[0:])

    def files(self) -> list[Path]:
        return sorted(p for p in self.out_dir.rglob("*") if p.is_file())


@dataclass
class World:
    tmp: Path
    gh: FakeGitHub
    hook: FakeWebhook
    runs: list[Run] = field(default_factory=list)
    expect_leaks: bool = False
    state_dir: Path = field(init=False)
    clock: datetime = NOW

    def __post_init__(self) -> None:
        self.state_dir = self.tmp / "record"

    # -- the record --------------------------------------------------------------------------

    @property
    def state_path(self) -> Path:
        return self.state_dir / "state.json"

    @property
    def failures_path(self) -> Path:
        return self.state_dir / "failures.json"

    def seed(self, state: State | None = None) -> None:
        """Put ``state`` (default: the fresh record) in the record folder."""
        self.state_dir.mkdir(exist_ok=True)
        self.state_path.write_text(dump_state(state or fresh_state()), encoding="utf-8")

    def state(self) -> State:
        return load_state(self.state_path)

    def failure_counts(self) -> dict[str, int]:
        """How many runs in a row each event failed to generate (``failures.json``)."""
        counts: dict[str, int] = json.loads(self.failures_path.read_text(encoding="utf-8"))[
            "generation_failures"
        ]
        return counts

    def recorded(self, product: Product, version: str) -> bool:
        return version in self.state().products[product].releases

    # -- running -----------------------------------------------------------------------------

    def env(
        self,
        bin_dir: Path,
        home: Path,
        *,
        login: str | None,
        slack: bool,
        generic: bool,
        hmac_key: bool,
    ) -> dict[str, str]:
        env = {
            "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            "HOME": str(home),
            "PYTHONPATH": os.pathsep.join([str(REPO / "src"), str(REPO)]),
            "GITHUB_API_URL": self.gh.api_url,
            "GITHUB_REPOSITORY": self.gh.repository,
            "GITHUB_TOKEN": GITHUB_TOKEN,
        }
        if login in ("oauth", "both"):
            env["CLAUDE_CODE_OAUTH_TOKEN"] = OAUTH_TOKEN
        if login in ("api_key", "both"):
            env["ANTHROPIC_API_KEY"] = API_KEY
        if slack:
            env["SLACK_WEBHOOK_URL"] = self.hook.url(SLACK_PATH)
        if generic:
            env["GENERIC_WEBHOOK_URL"] = self.hook.url(GENERIC_PATH)
            if hmac_key:
                env["GENERIC_WEBHOOK_SECRET"] = HMAC_KEY
        return env

    def _start(
        self,
        command: str,
        extra: Sequence[str],
        *,
        now: datetime | None,
        fail_products: Sequence[str],
        claude: Case | None,
        cases: dict[str, Case] | None,
        login: str | None,
        slack: bool,
        generic: bool,
        hmac_key: bool,
        crash_at: str | None,
        lang: str,
    ) -> Run:
        number = len(self.runs) + 1
        root = self.tmp / f"run{number}"
        root.mkdir()
        fake = install(root / "bin", default=claude, cases=cases)
        home = root / "home"
        home.mkdir()
        out_dir = root / "out"
        spec = root / "spec.json"
        spec.write_text(
            json.dumps(
                {
                    "now": (now or self.clock).isoformat(),
                    "fail_products": list(fail_products),
                    "crash_at": crash_at,
                }
            ),
            encoding="utf-8",
        )
        proc = subprocess.run(
            [
                sys.executable,
                "-P",
                "-m",
                CHILD,
                str(spec),
                command,
                *extra,
                "--out-dir",
                str(out_dir),
                "--lang",
                lang,
                "--record-dir",
                str(root / "records"),
            ],
            env=self.env(
                root / "bin", home, login=login, slack=slack, generic=generic, hmac_key=hmac_key
            ),
            cwd=root,
            capture_output=True,
            text=True,
            timeout=300,
            check=False,
        )
        done_path = spec.with_suffix(".done.json")
        done = json.loads(done_path.read_text(encoding="utf-8")) if done_path.exists() else {}
        run = Run(proc, done, out_dir, fake, command)
        self.runs.append(run)
        return run

    def scheduled(
        self,
        *,
        now: datetime | None = None,
        fail_products: Sequence[str] = (),
        claude: Case | None = None,
        cases: dict[str, Case] | None = None,
        login: str | None = "oauth",
        slack: bool = True,
        generic: bool = True,
        hmac_key: bool = True,
        crash_at: str | None = None,
        lang: str = "ja",
    ) -> Run:
        return self._start(
            "run-scheduled",
            ["--state-dir", str(self.state_dir)],
            now=now,
            fail_products=fail_products,
            claude=claude,
            cases=cases,
            login=login,
            slack=slack,
            generic=generic,
            hmac_key=hmac_key,
            crash_at=crash_at,
            lang=lang,
        )

    def manual(
        self,
        product: str,
        version: str,
        *,
        now: datetime | None = None,
        claude: Case | None = None,
        login: str | None = "oauth",
        slack: bool = True,
        generic: bool = True,
        lang: str = "ja",
    ) -> Run:
        return self._start(
            "run-manual",
            ["--product", product, "--version", version],
            now=now,
            fail_products=(),
            claude=claude,
            cases=None,
            login=login,
            slack=slack,
            generic=generic,
            hmac_key=True,
            crash_at=None,
            lang=lang,
        )

    # -- what is on GitHub -------------------------------------------------------------------

    def event_issues(self) -> list[StoredIssue]:
        """The Issues of the runbooks (label ``advisory-runbook``)."""
        return [i for i in self.gh.issues() if "advisory-runbook" in i.labels]

    def failure_issues(self, state: str | None = None) -> list[StoredIssue]:
        return [
            i
            for i in self.gh.issues()
            if "advisory-runbook-failure" in i.labels and (state is None or i.state == state)
        ]

    def slack(self) -> list[dict[str, Any]]:
        return [r.json() for r in self.hook.requests_to(SLACK_PATH)]

    def generic(self) -> list[dict[str, Any]]:
        return [r.json() for r in self.hook.requests_to(GENERIC_PATH)]

    # -- the secrets -------------------------------------------------------------------------

    def everything_written_or_said(self) -> Iterator[tuple[str, str]]:
        """Every text the tool produced, with where it came from."""
        for n, run in enumerate(self.runs, 1):
            yield f"run{n} stdout", run.proc.stdout
            yield f"run{n} stderr", run.proc.stderr
            for path in run.files():
                yield f"run{n} {path.relative_to(run.out_dir)}", path.read_text(encoding="utf-8")
            for call in run.claude_calls:
                yield f"run{n} what claude saw", json.dumps(call, ensure_ascii=False)
        for path in sorted(self.state_dir.glob("*")) if self.state_dir.exists() else []:
            yield f"record {path.name}", path.read_text(encoding="utf-8")
        for issue in self.gh.issues():
            yield f"issue #{issue.number} title", issue.title
            yield f"issue #{issue.number} body", issue.body or ""
            for comment in issue.comments:
                yield f"issue #{issue.number} comment {comment.id}", comment.body
            yield f"issue #{issue.number} labels", " ".join(issue.labels)
        for n, request in enumerate(self.hook.requests, 1):
            yield f"notice {n} body", request.body.decode("utf-8")
            yield (
                f"notice {n} headers",
                " ".join(f"{k}={v}" for k, v in request.headers.items() if k != "host"),
            )

    def leaks(self) -> list[str]:
        found = []
        for where, text in self.everything_written_or_said():
            for secret in SECRETS:
                if secret in text:
                    found.append(f"{where}: a secret value appears")
                # a URL-encoded or partial copy of a URL would still name the secret path
                if secret.split("/")[-1] in text and secret not in text:
                    found.append(f"{where}: part of a secret value appears")
        return found


@pytest.fixture
def world(tmp_path: Path) -> Iterator[World]:
    with FakeGitHub(token=GITHUB_TOKEN) as gh, FakeWebhook() as hook:
        w = World(tmp_path, gh, hook)
        yield w
        assert w.runs, "a test of the end-to-end set that starts nothing"
        assert w.expect_leaks or w.leaks() == []
        for run in w.runs:
            if run.done:
                # the tool under test is the one of this tree, not a copy installed elsewhere
                assert Path(run.done["tool"]).is_relative_to(REPO / "src")


# ---------------------------------------------------------------------------
# small readers
# ---------------------------------------------------------------------------


_FENCE_RE = re.compile(r"^(`{3,}|~{3,}).*?^\1[ \t]*$", flags=re.DOTALL | re.MULTILINE)


def _drop_code_spans(text: str) -> str:
    """CommonMark's inline rule: a backslash before punctuation makes it a plain character (so an
    escaped backtick opens nothing); a run of backticks ends at the next run of the same length."""
    out: list[str] = []
    i = 0
    while i < len(text):
        char = text[i]
        if char == "\\" and i + 1 < len(text) and text[i + 1] in string.punctuation:
            out.append(text[i : i + 2])
            i += 2
        elif char == "`":
            j = i
            while j < len(text) and text[j] == "`":
                j += 1
            close = re.search(rf"(?<!`)`{{{j - i}}}(?!`)", text[j:])
            if close is None:
                out.append(text[i:j])
                i = j
            else:
                i = j + close.end()
        else:
            out.append(char)
            i += 1
    return "".join(out)


def outside_code(text: str) -> str:
    """``text`` without fenced blocks and code spans: what GitHub would turn into mentions and
    links."""
    return _drop_code_spans(_FENCE_RE.sub("", text))


def marks_of(text: str) -> list[str]:
    return re.findall(r"^<!-- advisory-runbook:(\S+?) -->$", text, flags=re.MULTILINE)


def body_of(issue: StoredIssue) -> str:
    return issue.body or ""


def whole_text(issue: StoredIssue) -> str:
    """The body and every comment, in order."""
    return "\n".join([body_of(issue), *(c.body for c in issue.comments)])


def only(items: Sequence[Any]) -> Any:
    assert len(items) == 1, items
    return items[0]


# ===========================================================================
# a new release
# ===========================================================================


@pytest.mark.parametrize("lang", ["ja", "en"])
def test_a_new_release_makes_one_issue_with_labels_marks_and_one_notice_and_moves_the_record(
    world: World, lang: str
) -> None:
    """a new release -> runbook -> one Issue (labels, invisible marks), one notice, the record
    moves."""
    world.seed(without_release(fresh_state(), Product.NGINX, "1.30.8"))
    before = world.state()
    assert "1.30.8" not in before.products[Product.NGINX].releases

    run = world.scheduled(lang=lang)

    assert run.code == 0, run.stderr
    assert len(run.claude_calls) == 1
    issue = only(world.event_issues())
    body = body_of(issue)
    # the marks sit at the very top, before anything else
    assert body.startswith(f"<!-- advisory-runbook:event_key={NGINX_EVENT} -->\n")
    assert "advisory=nginx:CVE-2026-132779" in marks_of(body)
    assert marks_of(body)[0] == f"event_key={NGINX_EVENT}"
    assert {"advisory-runbook", "product:nginx", "unverified-command"} <= set(issue.labels)
    assert "needs-review" not in issue.labels  # the fake skill needs no review
    assert "nginx" in issue.title and "1.30.8" in issue.title and "CVE" in issue.title
    assert issue.title.startswith("[advisory-runbook]")
    assert issue.state == "open"
    # exactly one notice to each destination, about this Issue
    (slack,) = world.slack()
    (generic,) = world.generic()
    assert generic["kind"] == "issue_created" and generic["event_key"] == NGINX_EVENT
    assert generic["issue_url"].endswith(f"/issues/{issue.number}")
    assert generic["issue_url"] in json.dumps(slack, ensure_ascii=False)
    # the record moved, for this release only
    after = world.state()
    assert "1.30.8" in after.products[Product.NGINX].releases
    for product in (Product.APACHE, Product.PHP, Product.NODE):
        assert after.products[product] == before.products[product]
    assert run.summary["issues_created"] == "1" and run.summary["claude_called"] == "1"
    assert run.summary["events_recorded"] == "1"
    # the runbook itself was written for the Issue to carry
    assert (run.out_dir / "nginx-1.30.8.md").exists()
    assert ("security release" in issue.title) == (lang == "en")
    assert ("セキュリティ" in issue.title) == (lang == "ja")
    assert ("Needs review" in slack["text"]) == (lang == "en")

    # and the next run finds nothing to do
    again = world.scheduled(now=NOW + timedelta(hours=6))
    assert again.code == 0, again.stderr
    assert again.claude_calls == []
    assert len(world.event_issues()) == 1
    assert len(world.slack()) == 1 and len(world.generic()) == 1
    assert again.summary["events"] == "0"


# ===========================================================================
# a crash after the Issue, before the record
# ===========================================================================


@pytest.mark.parametrize("crash_at", ["save_failures", "commit_state_files"])
def test_a_job_that_dies_after_the_issue_does_not_make_a_second_one_and_the_record_moves_next_time(
    world: World, crash_at: str
) -> None:
    """it died after the Issue was made and before the record moved -> next time no second
    Issue (and no second notice, and no second call of Claude), and the record moves."""
    world.seed(without_release(fresh_state(), Product.NGINX, "1.30.8"))

    died = world.scheduled(crash_at=crash_at)

    assert died.code == 137 and died.done == {}  # the process was gone: nothing was reported
    assert len(died.claude_calls) == 1
    issue = only(world.event_issues())
    assert not world.recorded(Product.NGINX, "1.30.8")  # the record did not move
    assert len(world.slack()) == 1 and len(world.generic()) == 1

    run = world.scheduled(now=NOW + timedelta(hours=6))

    assert run.code == 0, run.stderr
    assert run.claude_calls == []  # the mark was found before Claude was asked again
    assert [i.number for i in world.event_issues()] == [issue.number]
    assert world.gh.comments(issue.number) == []
    assert len(world.slack()) == 1 and len(world.generic()) == 1  # nothing was announced twice
    assert world.recorded(Product.NGINX, "1.30.8")
    assert run.summary["already_there"] == "1" and run.summary["issues_created"] == "0"
    assert run.summary["events_recorded"] == "1"
    assert world.failure_issues() == []


# ===========================================================================
# a runbook that fails
# ===========================================================================


def test_a_failed_runbook_makes_no_issue_lands_on_the_failures_issue_and_comes_back(
    world: World,
) -> None:
    """the runbook fails -> no Issue, the failures Issue shows it, the record stays as it was
    -> the event comes out again next time (and recovery closes the failures Issue)."""
    world.seed(without_release(fresh_state(), Product.NGINX, "1.30.8"))
    old_record = world.state_path.read_bytes()

    run = world.scheduled(claude=BAD_QUOTE)

    assert run.code == 8, run.stderr  # red: something failed
    assert len(run.claude_calls) == 1
    assert world.event_issues() == []  # a runbook that failed its check is never published
    assert not (run.out_dir / "nginx-1.30.8.md").exists()
    failure = only(world.failure_issues("open"))
    text = body_of(failure)
    assert NGINX_EVENT in text and "nginx" in text.lower()
    assert world.state_path.read_bytes() == old_record  # the record is as it was
    assert not world.recorded(Product.NGINX, "1.30.8")
    # the failures Issue is announced once, to both destinations
    assert [n["kind"] for n in world.generic()] == ["failure_issue"]
    assert len(world.slack()) == 1
    assert run.summary["issues_created"] == "0" and run.summary["failing_items"] != "0"

    # next time the event comes out again: Claude is asked again (and now answers well)
    good = world.scheduled(now=NOW + timedelta(hours=6))
    assert good.code == 0, good.stderr
    assert len(good.claude_calls) == 1
    assert good.claude_calls[0]["case_key"] == "nginx 1.30.8"
    only(world.event_issues())
    assert world.recorded(Product.NGINX, "1.30.8")
    # recovery: the one failures Issue got a comment and was closed, no second one was made
    assert [f.state for f in world.failure_issues()] == ["closed"]
    assert len(world.failure_issues()[0].comments) == 1


# ===========================================================================
# three failures in a row
# ===========================================================================


def test_three_failures_in_a_row_stop_claude_and_a_manual_run_ends_it(world: World) -> None:
    """the same event fails 3 times in a row -> the 4th run does not call Claude, "needs a
    human" is on the failures Issue -> a manual run that succeeds makes the count go."""
    world.seed(without_release(fresh_state(), Product.NGINX, "1.30.8"))

    for hours in (0, 6, 12):
        run = world.scheduled(now=NOW + timedelta(hours=hours), claude=BAD_QUOTE)
        assert run.code == 8, run.stderr
        assert len(run.claude_calls) == 1  # asked each of the three times
        # "needs a human" is written once the third failure is in, not before
        assert ("要人手" in body_of(only(world.failure_issues("open")))) == (hours == 12)

    fourth = world.scheduled(now=NOW + timedelta(hours=18), claude=BAD_QUOTE)

    assert fourth.code == 8, fourth.stderr
    assert fourth.claude_calls == []  # no 4th call of Claude
    assert world.failure_counts() == {NGINX_EVENT: 3}  # three failures counted, and it stays three
    assert fourth.summary["claude_called"] == "0" and fourth.summary["not_run"] == "1"
    failure = only(world.failure_issues("open"))
    assert "要人手" in body_of(failure) and "release" in body_of(failure)
    assert NGINX_EVENT in body_of(failure)
    assert world.event_issues() == []
    assert not world.recorded(Product.NGINX, "1.30.8")
    # it stays so, and the count does not grow while Claude is not asked
    fifth = world.scheduled(now=NOW + timedelta(hours=24), claude=BAD_QUOTE)
    assert fifth.claude_calls == [] and fifth.code == 8

    # a person starts the manual run for that release: it works, and never touches the record
    record_before = {p.name: p.read_bytes() for p in world.state_dir.glob("*")}
    manual = world.manual("nginx", "1.30.8", now=NOW + timedelta(hours=30))
    assert manual.code == 0, manual.stderr
    assert len(manual.claude_calls) == 1
    issue = only(world.event_issues())
    assert body_of(issue).startswith(f"<!-- advisory-runbook:event_key={NGINX_EVENT} -->")
    assert {p.name: p.read_bytes() for p in world.state_dir.glob("*")} == record_before

    # the next scheduled run finds the Issue by its mark: no Claude, the count is gone, the
    # record moves, and the failures Issue is closed
    sixth = world.scheduled(now=NOW + timedelta(hours=36), claude=BAD_QUOTE)
    assert sixth.code == 0, sixth.stderr
    assert sixth.claude_calls == []
    assert [i.number for i in world.event_issues()] == [issue.number]
    assert world.recorded(Product.NGINX, "1.30.8")
    assert [f.state for f in world.failure_issues()] == ["closed"]
    assert world.failure_counts() == {}  # the count of the event is gone from the record
    # the count is really gone: a later failure of the same event starts at one again
    world.seed(without_release(world.state(), Product.NGINX, "1.30.8"))
    world.gh.issue(issue.number).state = "closed"  # (the mark is found in closed Issues too)
    again = world.scheduled(now=NOW + timedelta(hours=42), claude=BAD_QUOTE)
    assert again.claude_calls == [] and again.code == 0
    assert world.recorded(Product.NGINX, "1.30.8")


# ===========================================================================
# a product that cannot be read
# ===========================================================================


def test_a_product_that_cannot_be_read_stops_nothing_else_and_its_record_stays(
    world: World,
) -> None:
    """one product's fetch fails -> the other products go on, the failures Issue shows it, that
    product's record does not change."""
    seeded = without_release(fresh_state(), Product.NGINX, "1.30.8")
    world.seed(seeded)

    run = world.scheduled(fail_products=["php"])

    assert run.code == 8, run.stderr
    assert run.done["fetched"]["php"] > 0 and run.done["fetched"]["nginx"] > 0
    assert run.done["fetched"]["apache"] > 0 and run.done["fetched"]["node"] > 0
    only(world.event_issues())  # nginx went all the way
    assert world.recorded(Product.NGINX, "1.30.8")
    after = world.state()
    assert after.products[Product.PHP] == seeded.products[Product.PHP]  # not changed at all
    assert after.products[Product.APACHE] == seeded.products[Product.APACHE]
    failure = only(world.failure_issues("open"))
    assert "php" in body_of(failure).lower() and "PHP" in body_of(failure)
    assert "php" not in {e["product"] for e in world.generic() if e["kind"] == "issue_created"}
    assert "FAILED" in run.stderr or "failed" in run.stderr.lower()


# ===========================================================================
# the failures Issue: one only, rewritten, one renotice, recovery
# ===========================================================================


def test_the_failures_issue_is_one_and_rewritten_renotifies_once_after_24_hours_and_closes(
    world: World,
) -> None:
    """while failures go on there is one failures Issue whose body is rewritten and no new
    notice comes -> after 24 hours only the item that is that old is renotified, once -> a run
    with no failure comments and closes it."""
    world.seed()
    t0 = NOW
    first = world.scheduled(now=t0, fail_products=["php"])
    assert first.code == 8, first.stderr
    issue = only(world.failure_issues("open"))
    number = issue.number
    body_first = body_of(issue)
    notices_after_first = len(world.hook.requests)
    assert [n["kind"] for n in world.generic()] == ["failure_issue"]
    assert notices_after_first == 2  # one Slack, one generic: the failures Issue was made

    second = world.scheduled(now=t0 + timedelta(hours=1), fail_products=["php"])
    assert second.code == 8, second.stderr
    issue = only(world.failure_issues())
    assert issue.number == number and issue.state == "open"
    assert body_of(issue) != body_first  # rewritten (the last time and the count moved)
    assert issue.comments == []  # a comment would notify: none is written while it goes on
    assert len(world.hook.requests) == notices_after_first  # and no new notice

    # a second item starts to fail later; at 25 hours only the first is older than 24 hours
    third = world.scheduled(now=t0 + timedelta(hours=20), fail_products=["php", "node"])
    assert third.code == 8, third.stderr
    assert len(world.hook.requests) == notices_after_first
    fourth = world.scheduled(now=t0 + timedelta(hours=25), fail_products=["php", "node"])
    assert fourth.code == 8, fourth.stderr
    renotified = [n for n in world.generic() if n["kind"] == "failure_renotify"]
    assert len(renotified) == 1
    assert "php" in json.dumps(world.slack()[-1], ensure_ascii=False).lower()
    assert "node" not in json.dumps(world.slack()[-1], ensure_ascii=False).lower()
    assert len(world.hook.requests) == notices_after_first + 2  # Slack and generic, once each
    assert only(world.failure_issues()).comments == []

    # once is once: the next run does not tell it again; node is 25 hours old at t0 + 45 hours
    fifth = world.scheduled(now=t0 + timedelta(hours=26), fail_products=["php", "node"])
    assert fifth.code == 8, fifth.stderr
    assert len(world.hook.requests) == notices_after_first + 2
    sixth = world.scheduled(now=t0 + timedelta(hours=46), fail_products=["php", "node"])
    assert sixth.code == 8, sixth.stderr
    renotified = [n for n in world.generic() if n["kind"] == "failure_renotify"]
    assert len(renotified) == 2  # node's turn, once
    assert [i.number for i in world.failure_issues()] == [number]

    # a run with nothing failing: a comment that it recovered, and the Issue is closed
    healthy = world.scheduled(now=t0 + timedelta(hours=52))
    assert healthy.code == 0, healthy.stderr
    issue = only(world.failure_issues())
    assert issue.state == "closed" and issue.number == number
    assert len(issue.comments) == 1
    assert len(world.hook.requests) == notices_after_first + 4  # nothing was sent for it


# ===========================================================================
# advisory_update
# ===========================================================================


def _update_mark(issue: StoredIssue) -> list[str]:
    return [m for c in issue.comments for m in marks_of(c.body) if m.startswith("update=")]


def test_an_update_is_a_comment_on_the_issue_with_the_mark_once_only_and_closed_issues_too(
    world: World,
) -> None:
    """advisory_update -> a comment on the Issue that carries the advisory mark; the same
    update does not come twice; the Issue stays closed when it was closed."""
    seeded = with_changed_advisory(fresh_state(), Product.APACHE, "CVE-2006-20001")
    world.seed(seeded)
    earlier = world.gh.add_issue(
        "[advisory-runbook] Apache httpd 2.4.55",
        body="<!-- advisory-runbook:event_key=apache:release:2.4.55 -->\n"
        "<!-- advisory-runbook:advisory=apache:CVE-2006-20001 -->\n\nmade earlier\n",
        labels=["advisory-runbook", "product:apache"],
        state="closed",
    )

    run = world.scheduled()

    assert run.code == 0, run.stderr
    assert run.claude_calls == []  # an update is not a runbook: Claude is not used
    issue = world.gh.issue(earlier)
    assert issue.state == "closed"  # not opened again
    assert len(issue.comments) == 1
    comment = issue.comments[0].body
    assert re.match(r"<!-- advisory-runbook:update=apache:CVE-2006-20001:[0-9a-f]+ -->\n", comment)
    assert "severity" in comment.lower() or "深刻度" in comment
    assert len(world.event_issues()) == 1  # no Issue was made for the update
    assert [n["kind"] for n in world.generic()] == ["update_commented"]
    assert len(world.slack()) == 1
    assert world.generic()[0]["event_key"] == APACHE_UPDATE
    # the record moved: nothing comes next time
    assert world.state().products[Product.APACHE] != seeded.products[Product.APACHE]
    quiet = world.scheduled(now=NOW + timedelta(hours=6))
    assert quiet.summary["events"] == "0"

    # the same update again (the record is put back as it was): the comment is not made twice
    world.seed(seeded)
    again = world.scheduled(now=NOW + timedelta(hours=12))
    assert again.code == 0, again.stderr
    assert len(world.gh.issue(earlier).comments) == 1
    assert len(_update_mark(world.gh.issue(earlier))) == 1
    assert len(world.generic()) == 1 and len(world.slack()) == 1  # and not announced twice
    assert world.state().products[Product.APACHE] != seeded.products[Product.APACHE]


def test_an_update_with_no_issue_to_put_it_on_makes_an_update_issue(world: World) -> None:
    """advisory_update and no Issue with the mark -> an Issue of the update alone (label
    ``advisory-update``); it is not dropped, and it is not made twice."""
    seeded = with_changed_advisory(fresh_state(), Product.APACHE, "CVE-2006-20001")
    world.seed(seeded)

    run = world.scheduled()

    assert run.code == 0, run.stderr
    assert run.claude_calls == []
    issue = only(world.event_issues())
    assert "advisory-update" in issue.labels and "product:apache" in issue.labels
    marks = marks_of(body_of(issue))
    assert "advisory=apache:CVE-2006-20001" in marks
    assert any(m.startswith("update=apache:CVE-2006-20001:") for m in marks)
    assert [n["kind"] for n in world.generic()] == ["issue_created"]  # an Issue was made
    # the same update, the record put back: the Issue is found by its mark, nothing new is made
    world.seed(seeded)
    again = world.scheduled(now=NOW + timedelta(hours=6))
    assert again.code == 0, again.stderr
    assert [i.number for i in world.event_issues()] == [issue.number]
    assert world.gh.comments(issue.number) == []
    assert len(world.generic()) == 1


# ===========================================================================
# what Claude writes does not mention anyone
# ===========================================================================

MENTIONS = ("@someone", "#123", "owner/repo#5", "GH-77", "@another-one", "#124", "#125")
SHOUTING: Case = mutations(
    {
        "op": "set",
        "key": "check_items",
        "value": {
            "codebase": [
                "Ask @someone about #123 and see owner/repo#5 and GH-77 for the history.",
                "A mention in the middle of a line, like this one: look at @another-one now.",
            ],
            "runtime": ["Tell @another-one that #124 is open."],
        },
    },
    {
        "op": "set",
        "key": "criteria",
        "value": [
            {
                "condition": "Only if @someone says so (see #125).",
                "verdict": "applicable",
                "condition_numbers": [1],
            },
            {
                "condition": "Otherwise nothing.",
                "verdict": "not_applicable",
                "condition_numbers": [1],
            },
        ],
    },
)
#: Claude put its own backticks round them: they are text to the tool (it never lets Claude's
#: Markdown work), so a mention between them is still a mention for GitHub.
WITH_BACKTICKS: Case = mutations(
    {
        "op": "set",
        "key": "check_items",
        "value": {
            "codebase": ["Ask `@kept` about `#9` and `owner/repo#8`.", "Plain @loose and #10."],
            "runtime": ["Look at the running nginx."],
        },
    }
)


def test_mentions_and_references_in_what_claude_wrote_do_not_work_in_the_issue(
    world: World,
) -> None:
    """a summary with @someone, #123 and owner/repo#5 -> in the Issue body none of them can
    work as a mention or a link (they are in code), and the words are all still there."""
    world.seed(without_release(fresh_state(), Product.NGINX, "1.30.8"))

    run = world.scheduled(claude=SHOUTING)

    assert run.code == 0, run.stderr
    issue = only(world.event_issues())
    text = whole_text(issue)
    plain = outside_code(text)
    for token in MENTIONS:
        assert token in text, token  # nothing was dropped
        assert token not in plain, token  # and none of it is left where GitHub would link it
    # the notices have no free text of Claude's at all
    for payload in (*world.slack(), *world.generic()):
        assert "@someone" not in json.dumps(payload)


def test_mentions_between_backticks_that_claude_wrote_do_not_work_either(world: World) -> None:
    """the same, when Claude itself wrote backticks round the name or the number."""
    world.seed(without_release(fresh_state(), Product.NGINX, "1.30.8"))

    run = world.scheduled(claude=WITH_BACKTICKS)

    assert run.code == 0, run.stderr
    text = whole_text(only(world.event_issues()))
    plain = outside_code(text)
    for token in ("@kept", "#9", "owner/repo#8", "@loose", "#10"):
        assert token in text, token
        assert token not in plain, f"{token} would work as a mention or a link:\n{plain}"


# ===========================================================================
# a body over the limit
# ===========================================================================


def _cves_of(product: Product, version: str) -> int:
    """How many CVEs the saved documents give ``product`` ``version`` (what Claude is handed)."""
    advisories = fresh_state().products[product].advisories.values()
    return len({c for a in advisories if version in a.fixed_versions for c in a.cve_ids})


def _heavy(index: int) -> dict[str, Any]:
    items = [f"item-{index:02d}-{n:02d} " + "check this place carefully. " * 40 for n in range(6)]
    return {
        "op": "set",
        "index": index,
        "key": "check_items",
        "value": {"codebase": items, "runtime": ["Look."]},
    }


def test_a_body_over_the_limit_is_split_into_the_body_and_comments_and_every_item_is_there(
    world: World,
) -> None:
    """a body over the limit -> the body and comments, and every character is there."""
    world.seed(without_release(fresh_state(), Product.PHP, "8.4.28"))
    count = _cves_of(Product.PHP, "8.4.28")
    assert count >= 8
    heavy: Case = mutations(*(_heavy(i) for i in range(count)))

    run = world.scheduled(claude=heavy)

    assert run.code == 0, run.stderr
    issue = only(world.event_issues())
    assert world.gh.comments(issue.number), "the text did not fit in one body: it must continue"
    assert len(body_of(issue)) <= 65_536 and len(body_of(issue).encode("utf-8")) <= 65_536
    for comment in issue.comments:
        assert len(comment.body.encode("utf-8")) <= 65_536
    text = whole_text(issue)
    assert len(text) > 65_536  # it really was too long for one body
    for index in range(count):
        for n in range(6):
            assert f"item-{index:02d}-{n:02d} " in text, (index, n)  # nothing was cut and dropped
    assert text.count("check this place carefully.") == count * 6 * 40
    parts = [m for m in marks_of(text) if m.startswith("part=")]
    total = len(issue.comments) + 1
    assert total >= 2 and len(parts) == total
    assert [m.rsplit(":", 1)[1] for m in parts] == [f"{n}/{total}" for n in range(1, total + 1)]
    assert "コメント" in body_of(issue)  # the body says where the rest is
    # one notice, one Issue: the continuation is not announced
    assert len(world.slack()) == 1 and len(world.generic()) == 1
    assert world.recorded(Product.PHP, "8.4.28")
    # the same event is not made again: not the Issue, not a comment
    world.seed(without_release(fresh_state(), Product.PHP, "8.4.28"))
    again = world.scheduled(now=NOW + timedelta(hours=6), claude=heavy)
    assert again.claude_calls == [] and again.code == 0
    assert [i.number for i in world.event_issues()] == [issue.number]
    assert len(world.gh.comments(issue.number)) == total - 1


def test_a_text_that_cannot_be_split_is_a_failure_not_a_cut(world: World) -> None:
    """when the body cannot be split at a heading to fit, it is a failure: nothing is cut,
    nothing is posted, the record stays, the failures Issue says so."""
    world.seed(without_release(fresh_state(), Product.NGINX, "1.30.8"))
    one_block: Case = mutations(
        {
            "op": "set",
            "key": "check_items",
            "value": {"codebase": ["check this place carefully. " * 4000], "runtime": ["Look."]},
        }
    )
    old_record = world.state_path.read_bytes()

    run = world.scheduled(claude=one_block)

    assert run.code == 8, run.stderr
    assert world.event_issues() == []
    assert world.state_path.read_bytes() == old_record
    failure = only(world.failure_issues("open"))
    assert NGINX_EVENT in body_of(failure)
    assert "issue" in body_of(failure).lower() or "Issue" in body_of(failure)
    assert run.summary["issues_created"] == "0" and run.summary["failing_items"] == "1"
    # it is not a failure of the runbook: Claude's count does not grow, so it is never
    # "needs a human" because of this
    for hours in (6, 12, 18):
        again = world.scheduled(now=NOW + timedelta(hours=hours), claude=one_block)
        assert again.code == 8 and len(again.claude_calls) == 1
    assert "要人手" not in body_of(only(world.failure_issues("open")))


# ===========================================================================
# notices
# ===========================================================================


def test_the_slack_text_is_escaped_and_the_generic_json_and_its_signature_are_right(
    world: World,
) -> None:
    """Slack text is escaped; the generic webhook's JSON has the agreed keys; the signature
    header is the HMAC-SHA256 of the body (checked from the outside, with the key)."""
    world.seed(without_release(fresh_state(), Product.NGINX, "1.30.8"))

    run = world.scheduled()

    assert run.code == 0, run.stderr
    (slack_request,) = world.hook.requests_to(SLACK_PATH)
    (generic_request,) = world.hook.requests_to(GENERIC_PATH)
    # Slack: one JSON object with a text; what Slack parses (& < >) is only ever escaped
    slack = slack_request.json()
    assert set(slack) == {"text"}
    text = slack["text"]
    assert "nginx" in text and "1.30.8" in text
    assert not re.search(r"[<>]", text)
    assert not re.search(r"&(?!amp;|lt;|gt;)", text)
    issue = only(world.event_issues())
    assert f"/issues/{issue.number}" in text
    # the generic JSON: exactly the agreed keys, and the right values
    payload = generic_request.json()
    assert list(payload) == [
        "schema_version",
        "kind",
        "event_key",
        "product",
        "version",
        "cves",
        "needs_review",
        "issue_url",
        "generated_at",
    ]
    assert payload["schema_version"] == 1 and payload["kind"] == "issue_created"
    assert payload["product"] == "nginx" and payload["version"] == "1.30.8"
    assert payload["needs_review"] is False
    assert payload["cves"] == [
        {"id": "CVE-2026-132779", "severity": payload["cves"][0]["severity"]}
    ]
    assert payload["generated_at"] == NOW.strftime("%Y-%m-%dT%H:%M:%SZ")
    assert generic_request.headers["content-type"].startswith("application/json")
    # the signature: HMAC-SHA256 of the raw body, key = the secret, hex, behind ``sha256=``
    expected = (
        "sha256=" + hmac.new(HMAC_KEY.encode(), generic_request.body, hashlib.sha256).hexdigest()
    )
    assert generic_request.headers[SIGNATURE] == expected
    assert SIGNATURE not in slack_request.headers
    # neither notice says how urgent anything is
    for words in (text, generic_request.body.decode("utf-8")):
        assert not any(w in words.lower() for w in URGENCY_WORDS)


def test_the_generic_webhook_has_no_signature_without_the_key(world: World) -> None:
    """the signature is added only when the key is set."""
    world.seed(without_release(fresh_state(), Product.NGINX, "1.30.8"))

    run = world.scheduled(hmac_key=False)

    assert run.code == 0, run.stderr
    (request,) = world.hook.requests_to(GENERIC_PATH)
    assert SIGNATURE not in request.headers


def test_a_failed_notice_does_not_hold_the_record_back_and_lands_on_the_failures_issue(
    world: World,
) -> None:
    """a notice fails -> the record moves (the Issue is made), the failures Issue shows it."""
    world.seed(without_release(fresh_state(), Product.NGINX, "1.30.8"))
    world.hook.set_default(500)

    run = world.scheduled()

    assert run.code == 8, run.stderr  # red, because something failed
    only(world.event_issues())
    assert world.recorded(Product.NGINX, "1.30.8")  # the Issue is the thing: the record moves
    failure = only(world.failure_issues("open"))
    text = body_of(failure)
    assert "slack" in text.lower() and "generic" in text.lower()
    assert run.summary["notices_failed"] != "0" and run.summary["notices_sent"] == "0"
    # a failed notice is not tried again by itself: Issue and record are as they should be
    assert len(world.event_issues()) == 1
    assert len(run.claude_calls) == 1


@pytest.mark.parametrize(
    ("slack", "generic"),
    [(False, False), (True, False), (False, True)],
    ids=["none", "slack", "generic"],
)
def test_a_destination_without_its_secret_gets_nothing_and_that_is_not_a_failure(
    world: World, slack: bool, generic: bool
) -> None:
    """no secret for a destination -> nothing is sent there, and nothing fails."""
    world.seed(without_release(fresh_state(), Product.NGINX, "1.30.8"))

    run = world.scheduled(slack=slack, generic=generic)

    assert run.code == 0, run.stderr
    only(world.event_issues())
    assert len(world.slack()) == (1 if slack else 0)
    assert len(world.generic()) == (1 if generic else 0)
    assert world.failure_issues() == []
    assert world.recorded(Product.NGINX, "1.30.8")


# ===========================================================================
# no login for Claude
# ===========================================================================


def test_without_a_login_claude_is_not_called_and_fetch_and_detection_still_run(
    world: World,
) -> None:
    """no auth secret -> Claude is not called, the run fails (red), fetching and detecting
    run; an update (which needs no Claude) still goes all the way."""
    seeded = with_changed_advisory(
        without_release(fresh_state(), Product.NGINX, "1.30.8"), Product.APACHE, "CVE-2006-20001"
    )
    world.seed(seeded)

    run = world.scheduled(login=None)

    assert run.code == 8, run.stderr
    assert run.claude_calls == []
    assert all(count > 0 for count in run.done["fetched"].values())  # all four were read
    assert run.summary["events"] == "2" and run.summary["claude_called"] == "0"
    failure = only(world.failure_issues("open"))
    text = body_of(failure)
    assert "CLAUDE_CODE_OAUTH_TOKEN" in text or "ANTHROPIC_API_KEY" in text or "認証" in text
    # the runbook was not made and nothing says it was; the record keeps the release open
    assert not world.recorded(Product.NGINX, "1.30.8")
    assert [i for i in world.event_issues() if "advisory-update" in i.labels] != []
    assert all("nginx" not in i.title for i in world.event_issues())
    # with a login the same run goes through and the failures Issue is closed
    ok = world.scheduled(now=NOW + timedelta(hours=6))
    assert ok.code == 0, ok.stderr
    assert len(ok.claude_calls) == 1 and world.recorded(Product.NGINX, "1.30.8")
    assert [f.state for f in world.failure_issues()] == ["closed"]


def test_an_api_key_alone_is_a_login_too(world: World) -> None:
    """either secret is enough: ``ANTHROPIC_API_KEY`` alone, and it is handed to Claude."""
    world.seed(without_release(fresh_state(), Product.NGINX, "1.30.8"))

    run = world.scheduled(login="api_key")

    assert run.code == 0, run.stderr
    (call,) = run.claude_calls
    assert "ANTHROPIC_API_KEY" in call["env_names"]
    assert "CLAUDE_CODE_OAUTH_TOKEN" not in call["env_names"]
    only(world.event_issues())


def test_two_login_secrets_at_once_are_refused_and_claude_is_not_called(world: World) -> None:
    """The run is not billed to a route nobody chose: with both secrets set, Claude is not called,
    the failures Issue names the two (names only), and the record stays."""
    world.seed(without_release(fresh_state(), Product.NGINX, "1.30.8"))

    run = world.scheduled(login="both")

    assert run.code == 8, run.stderr
    assert run.claude_calls == []
    text = body_of(only(world.failure_issues("open")))
    assert "CLAUDE_CODE_OAUTH_TOKEN" in text and "ANTHROPIC_API_KEY" in text
    assert world.event_issues() == []
    assert not world.recorded(Product.NGINX, "1.30.8")


# ===========================================================================
# the first run
# ===========================================================================


def test_the_first_run_records_everything_makes_nothing_and_the_second_is_not_a_first_run(
    world: World,
) -> None:
    """the first run -> 0 events, 0 Issues, 0 calls of Claude, the record is written; the
    second run is not a first run."""
    assert not world.state_dir.exists()

    first = world.scheduled()

    assert first.code == 0, first.stderr
    assert first.summary["events"] == "0" and first.summary["claude_called"] == "0"
    assert first.summary["issues_created"] == "0" and first.summary["state_written"] == "true"
    assert first.claude_calls == []
    assert world.gh.issues() == [] and world.hook.requests == []
    written = world.state()
    assert set(written.products) == set(Product)
    assert all(p.releases and p.advisories for p in written.products.values())
    assert written.initialized_at == NOW
    record = world.state_path.read_bytes()

    # six hours later the saved documents have not changed: no event, no write, no "first run"
    second = world.scheduled(now=NOW + timedelta(hours=6))
    assert second.code == 0, second.stderr
    assert second.summary["events"] == "0" and second.claude_calls == []
    assert world.state_path.read_bytes() == record  # not rewritten as a first record again
    assert world.state().initialized_at == NOW
    assert world.gh.issues() == [] and world.hook.requests == []
    # a release that comes out after that day is an event, not a "first run" of its own
    world.seed(without_release(world.state(), Product.PHP, "8.4.28"))
    third = world.scheduled(now=NOW + timedelta(hours=12))
    assert third.summary["events"] == "1"
    assert only(world.event_issues()).title.count("PHP") == 1


# ===========================================================================
# the manual run
# ===========================================================================


def test_a_manual_run_makes_the_issue_and_notices_and_never_writes_the_record_folder(
    world: World,
) -> None:
    """a manual run -> the Issue and the notices; it writes nothing to the record folder
    (it is not even given one), and the release it names has the key a scheduled run gives it."""
    world.seed()
    world.failures_path.write_text(
        '{"schema_version": 1, "items": [], "generation_failures": {}}\n', encoding="utf-8"
    )
    before = {p.name: p.read_bytes() for p in world.state_dir.glob("*")}
    listing = sorted(p.name for p in world.state_dir.glob("*"))

    run = world.manual("nginx", "1.30.8")

    assert run.code == 0, run.stderr
    assert len(run.claude_calls) == 1
    issue = only(world.event_issues())
    assert body_of(issue).startswith(f"<!-- advisory-runbook:event_key={NGINX_EVENT} -->")
    assert [n["event_key"] for n in world.generic()] == [NGINX_EVENT]
    assert len(world.slack()) == 1
    assert {p.name: p.read_bytes() for p in world.state_dir.glob("*")} == before
    assert sorted(p.name for p in world.state_dir.glob("*")) == listing
    assert run.summary and "manual" in run.stderr
    # the same release again: found by its mark, nothing is made twice
    again = world.manual("nginx", "1.30.8")
    assert again.code == 0, again.stderr
    assert again.claude_calls == []
    assert [i.number for i in world.event_issues()] == [issue.number]
    assert len(world.generic()) == 1


def test_a_manual_run_cannot_be_given_the_record_folder_and_works_without_one(
    world: World,
) -> None:
    """a manual run takes no record folder: it is refused (64) and nothing is run; and without
    a record folder anywhere on the machine it works."""
    refused = world._start(
        "run-manual",
        ["--product", "nginx", "--version", "1.30.8", "--state-dir", str(world.state_dir)],
        now=None,
        fail_products=(),
        claude=None,
        cases=None,
        login="oauth",
        slack=True,
        generic=True,
        hmac_key=True,
        crash_at=None,
        lang="ja",
    )
    assert refused.code == 64 or refused.code == 2, refused.stderr
    assert refused.claude_calls == [] and world.gh.issues() == []
    assert not world.state_dir.exists()

    run = world.manual("nginx", "1.30.8")

    assert run.code == 0, run.stderr
    only(world.event_issues())
    assert not world.state_dir.exists()  # no record folder was made by it


# ===========================================================================
# no secret value anywhere
# ===========================================================================

OTHER_SECRET_NAMES = {
    "GITHUB_TOKEN",
    "SLACK_WEBHOOK_URL",
    "GENERIC_WEBHOOK_URL",
    "GENERIC_WEBHOOK_SECRET",
}


def test_no_secret_value_is_in_anything_the_tool_prints_writes_posts_or_sends(
    world: World,
) -> None:
    """in a run where almost everything goes wrong at once (a runbook fails, a product cannot
    be read, every notice fails, a failures Issue is made and rewritten), no secret value is in
    standard output or error, any file, any Issue or comment, any notice, or what Claude saw; and
    Claude is handed its own login only, not the GitHub or notice secrets."""
    seeded = without_release(
        without_release(fresh_state(), Product.NGINX, "1.30.8"), Product.PHP, "8.4.28"
    )
    world.seed(seeded)
    world.hook.set_default(500)
    cases = {"php 8.4.28": BAD_QUOTE}

    first = world.scheduled(fail_products=["node"], cases=cases)
    second = world.scheduled(fail_products=["node"], cases=cases, now=NOW + timedelta(hours=30))

    assert first.code == 8 and second.code == 8
    only(world.event_issues())  # nginx went through
    assert len(world.failure_issues("open")) == 1
    body = body_of(world.failure_issues("open")[0])
    assert "node" in body.lower() and "php" in body.lower() and "slack" in body.lower()
    # the secrets really were in the environment of the tool: it logged in to the fake GitHub with
    # the token, posted to the secret paths of the receivers, and signed with the key
    assert world.hook.requests
    assert all(r.path in (SLACK_PATH, GENERIC_PATH) for r in world.hook.requests)
    assert world.leaks() == []
    # Claude was handed its own login and nothing else secret
    calls = [c for run in world.runs for c in run.claude_calls]
    assert calls
    for call in calls:
        assert "CLAUDE_CODE_OAUTH_TOKEN" in call["env_names"]
        assert not OTHER_SECRET_NAMES & set(call["env_names"])


def test_the_secret_scan_would_notice_a_leak(world: World) -> None:
    """The scan above must be able to fail: plant each secret in each place and it is found."""
    world.seed(without_release(fresh_state(), Product.NGINX, "1.30.8"))
    run = world.scheduled()
    assert run.code == 0, run.stderr
    assert world.leaks() == []
    world.expect_leaks = True  # this test plants them on purpose
    planted = run.out_dir / "planted.txt"
    for secret in SECRETS:
        planted.write_text(f"before {secret} after", encoding="utf-8")
        assert any("planted.txt" in found for found in world.leaks()), secret
    planted.write_text("a url of the secret path: " + SLACK_PATH, encoding="utf-8")
    assert any("planted.txt" in found for found in world.leaks())
    planted.unlink()
    assert world.leaks() == []
    number = world.gh.add_issue("a title", body=f"token {GITHUB_TOKEN}")
    assert any(f"issue #{number} body" in found for found in world.leaks())
    other = world.gh.add_issue("a clean title", body="clean")
    world.gh.add_comment(other, f"key {HMAC_KEY}")
    assert any(f"issue #{other} comment" in found for found in world.leaks())
    world.gh.add_issue(f"title with {OAUTH_TOKEN}", body="clean")
    assert any("title" in found for found in world.leaks())
