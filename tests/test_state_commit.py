"""``commit-state``: the record moves only for the events that went all the way through.

Each test runs ``check`` against fake sources (the first run sets the record, the second finds
the events), makes a ``result.json`` and a ``publish.json`` of the shape the later steps write
(with chosen failures), and looks at the record ``commit_state`` leaves.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pytest

from advisory_runbook import commit as commit_module
from advisory_runbook.cli import main
from advisory_runbook.commit import (
    EXIT_COMMIT_INPUT,
    EXIT_COMMIT_WRITE,
    CommitInputError,
    commit_state,
    commit_state_files,
    event_key,
    plan_commit,
    read_publish,
)
from advisory_runbook.errors import FetchError
from advisory_runbook.events import Report
from advisory_runbook.issues.model import Action, NotificationRecord, PublishItem, PublishResult
from advisory_runbook.models import Advisory, Product, Severity
from advisory_runbook.run import run_check
from advisory_runbook.runbook.pipeline import (
    EventResult,
    RunbookResult,
    SkippedItem,
    run_runbook,
)
from advisory_runbook.runbook.rules import load_rules
from advisory_runbook.state import State, load_state
from tests.factories import TODAY, advisory, release, series, success
from tests.fakes import FakeRegistry, NoNetwork
from tests.runbook_helpers import NOW as RUNBOOK_NOW
from tests.runbook_helpers import PLUGIN_DIR, RULES_DIR, components, cve_event, update_event

FIRST = datetime(2026, 11, 20, 9, 0, tzinfo=UTC)
SECOND = datetime(2026, 11, 27, 9, 0, tzinfo=UTC)
NGINX, PHP, NODE = Product.NGINX, Product.PHP, Product.NODE


_DIGIT = {NGINX: 1, PHP: 2, NODE: 3}


def _old_id(p: Product) -> str:
    return f"CVE-2026-1{_DIGIT[p]}0001"


def _new_id(p: Product) -> str:
    return f"CVE-2026-2{_DIGIT[p]}0001"


def _adv(adv_id: str, product: Product, fixed: str, **kw: Any) -> Advisory:
    return advisory(adv_id, product=product, fixed=(fixed,), **kw)


def _serve(
    reg: FakeRegistry,
    product: Product,
    releases: Sequence[tuple[str, tuple[Advisory, ...]]],
    *,
    extra: tuple[Advisory, ...] = (),
    ended: tuple[str, ...] = (),
) -> None:
    rels = tuple(release(v, product=product, advisories=a) for v, a in releases)
    advs = tuple({x.advisory_id: x for _v, a in releases for x in a}.values()) + extra
    names = sorted({r.series for r in rels})
    table = tuple(
        series(n, product=product, ends_on=date(2026, 1, 1) if n in ended else None) for n in names
    )
    reg.serve(product, success(product, releases=rels, advisories=advs, series_list=table))


def _check(
    reg: FakeRegistry, state: Path, pending: Path, now: datetime, products: list[Product]
) -> Report:
    return run_check(
        products,
        client=NoNetwork(),
        state_path=state,
        now=now,
        today=TODAY,
        registry=reg,
        write_state=False,
        pending_state_path=pending,
    )


@dataclass
class Run:
    """One pass: the files ``commit-state`` reads, in a temp folder."""

    root: Path
    report: Report
    failed_runbook: dict[str, str] = field(default_factory=dict)
    failed_issue: dict[str, str] = field(default_factory=dict)
    skipped: set[str] = field(default_factory=set)
    failed_notification: bool = False
    #: events the runbook step was not asked to build (no row in the result)
    no_result_row: set[str] = field(default_factory=set)
    #: events whose Issue (comment) the Issue step found already there
    already: set[str] = field(default_factory=set)

    @property
    def state(self) -> Path:
        return self.root / "state.json"

    @property
    def pending(self) -> Path:
        return self.root / "pending.json"

    def paths(self) -> dict[str, Path]:
        return {
            "report": self.root / "report.json",
            "result": self.root / "result.json",
            "publish": self.root / "publish.json",
        }

    def result_file(self) -> RunbookResult:
        entries = []
        for index, event in enumerate(self.report.events):
            key = event_key(event)
            if key in self.no_result_row:
                continue
            subject = key.split(":", 2)[2]
            common: dict[str, Any] = {
                "index": index,
                "kind": event.kind,
                "product": event.product,
                "event_key": key,
                "subject": subject,
            }
            skipped = (
                (SkippedItem(advisory_id="GHSA-x", reasons=("no text",)),)
                if key in self.skipped
                else ()
            )
            if key in self.failed_runbook:
                entries.append(
                    EventResult(
                        **common,
                        status="failed",
                        stage="validate",
                        reason=self.failed_runbook[key],
                        claude_called=True,
                        needs_review=False,
                        unverified_commands=0,
                    )
                )
            else:
                entries.append(
                    EventResult(
                        **common,
                        status="success",
                        markdown_path=f"out/{key.replace(':', '-')}.md",
                        skipped=skipped,
                        needs_review=False,
                        unverified_commands=0,
                    )
                )
        return RunbookResult(lang="ja", exit_code=0, results=tuple(entries))

    def publish_file(self) -> PublishResult:
        failed_here = set(self.failed_runbook) | self.no_result_row
        items = []
        for i, event in enumerate(self.report.events):
            key = event_key(event)
            base: dict[str, Any] = {"event_key": key, "kind": event.kind, "product": event.product}
            if key in self.failed_issue:
                items.append(
                    PublishItem(
                        **base, status="failed", stage="issue", reason=self.failed_issue[key]
                    )
                )
            elif key in self.already:
                action: Action = (
                    "update_issue_exists" if event.kind == "advisory_update" else "already_exists"
                )
                items.append(
                    PublishItem(
                        **base,
                        status="success",
                        action=action,
                        issue_number=i + 1,
                        issue_url=f"https://example.invalid/issues/{i + 1}",
                    )
                )
            elif key in failed_here:
                items.append(PublishItem(**base, status="not_attempted"))
            else:
                made: Action = "commented" if event.kind == "advisory_update" else "created"
                items.append(
                    PublishItem(
                        **base,
                        status="success",
                        action=made,
                        issue_number=i + 1,
                        issue_url=f"https://example.invalid/issues/{i + 1}",
                    )
                )
        notes = (
            (
                NotificationRecord(
                    target="slack",
                    kind="issue_created",
                    event_key=items[0].event_key,
                    status="failed",
                    reason="HTTP 500",
                ),
            )
            if self.failed_notification and items
            else ()
        )
        return PublishResult(results=tuple(items), notifications=notes)

    def write(self) -> dict[str, Path]:
        p = self.paths()
        p["report"].write_text(self.report.model_dump_json(indent=2) + "\n", encoding="utf-8")
        p["result"].write_text(self.result_file().model_dump_json(indent=2) + "\n", "utf-8")
        p["publish"].write_text(self.publish_file().model_dump_json(indent=2) + "\n", "utf-8")
        return p

    def commit(self) -> commit_module.CommitSummary:
        p = self.write()
        return commit_state_files(
            state_path=self.state,
            pending_path=self.pending,
            report_path=p["report"],
            result_path=p["result"],
            publish_path=p["publish"],
        )


def _baseline(
    tmp_path: Path, *, products: tuple[Product, ...] = (NGINX, PHP)
) -> tuple[FakeRegistry, Path, Path]:
    """The first run: nginx and php each have release 1.2.4, recorded."""
    state, pending = tmp_path / "state.json", tmp_path / "pending.json"
    reg = FakeRegistry()
    for p in products:
        _serve(reg, p, [("1.2.4", (_adv(_old_id(p), p, "1.2.4"),))])
    first = _check(reg, state, pending, FIRST, list(products))
    assert first.events == () and state.exists()
    return reg, state, pending


def _next(
    tmp_path: Path, reg: FakeRegistry, state: Path, pending: Path, products: list[Product]
) -> Run:
    return Run(root=tmp_path, report=_check(reg, state, pending, SECOND, products))


def _two_new_releases(reg: FakeRegistry) -> tuple[str, str]:
    """nginx 1.2.5 and php 1.2.5 appear, each with its own new CVE (and the old release stays)."""
    for p in (NGINX, PHP):
        old = _adv(_old_id(p), p, "1.2.4")
        new = _adv(_new_id(p), p, "1.2.5")
        _serve(reg, p, [("1.2.4", (old,)), ("1.2.5", (new,))])
    return "nginx:release:1.2.5", "php:release:1.2.5"


# --- the rules -----------------------------------------------------------------------------


def test_a_succeeded_event_moves_its_records(tmp_path: Path) -> None:
    reg, state, pending = _baseline(tmp_path)
    nginx_key, php_key = _two_new_releases(reg)
    run = _next(tmp_path, reg, state, pending, [NGINX, PHP])
    assert [event_key(e) for e in run.report.events] == [nginx_key, php_key]
    summary = run.commit()
    assert summary.state_written
    assert summary.advanced == (nginx_key, php_key)
    assert summary.held == ()
    assert load_state(state) == load_state(pending)
    assert "1.2.5" in load_state(state).products[NGINX].releases


def test_a_failed_runbook_keeps_the_old_record_and_the_event_comes_again(tmp_path: Path) -> None:
    reg, state, pending = _baseline(tmp_path)
    nginx_key, php_key = _two_new_releases(reg)
    before = load_state(state)
    run = _next(tmp_path, reg, state, pending, [NGINX, PHP])
    run.failed_runbook[nginx_key] = "check 3: the quote is not in the text"
    summary = run.commit()
    assert summary.advanced == (php_key,)
    assert [h.event_key for h in summary.held] == [nginx_key]
    assert "runbook failed" in summary.held[0].reason
    now = load_state(state)
    assert now.products[NGINX] == before.products[NGINX]  # not a field of it moved
    assert "1.2.5" in now.products[PHP].releases

    # the next check reports it again (and only it) ...
    again = _next(tmp_path, reg, state, pending, [NGINX, PHP])
    assert [event_key(e) for e in again.report.events] == [nginx_key]
    # ... and when it goes through that time the record moves
    assert again.commit().advanced == (nginx_key,)
    assert "1.2.5" in load_state(state).products[NGINX].releases
    assert _next(tmp_path, reg, state, pending, [NGINX, PHP]).report.events == ()


def test_a_failed_issue_keeps_the_old_record_and_the_event_comes_again(tmp_path: Path) -> None:
    reg, state, pending = _baseline(tmp_path)
    nginx_key, php_key = _two_new_releases(reg)
    run = _next(tmp_path, reg, state, pending, [NGINX, PHP])
    run.failed_issue[php_key] = "HTTP 403 on creating the Issue"
    summary = run.commit()
    assert summary.advanced == (nginx_key,)
    assert "Issue step failed" in summary.held[0].reason
    assert "1.2.5" not in load_state(state).products[PHP].releases
    again = _next(tmp_path, reg, state, pending, [NGINX, PHP])
    assert [event_key(e) for e in again.report.events] == [php_key]


def test_a_failed_event_with_no_old_record_puts_nothing_in(tmp_path: Path) -> None:
    reg, state, pending = _baseline(tmp_path)
    nginx_key, _ = _two_new_releases(reg)
    run = _next(tmp_path, reg, state, pending, [NGINX])
    run.failed_runbook[nginx_key] = "claude: timed out"
    run.commit()
    nginx = load_state(state).products[NGINX]
    assert "1.2.5" not in nginx.releases
    assert "CVE-2026-210001" not in nginx.advisories  # the advisory the release brought


def test_a_failed_update_leaves_the_old_hash_so_it_comes_again(tmp_path: Path) -> None:
    reg, state, pending = _baseline(tmp_path)
    old = _adv("CVE-2026-110001", NGINX, "1.2.4")
    worse = _adv("CVE-2026-110001", NGINX, "1.2.4", severity=Severity.CRITICAL)
    assert old.content_hash() != worse.content_hash()
    _serve(reg, NGINX, [("1.2.4", (worse,))])
    run = _next(tmp_path, reg, state, pending, [NGINX])
    (event,) = run.report.events
    assert event.kind == "advisory_update"
    key = event_key(event)
    before = load_state(state).products[NGINX].advisories["CVE-2026-110001"]
    run.failed_issue[key] = "HTTP 500"
    run.commit()
    assert load_state(state).products[NGINX].advisories["CVE-2026-110001"] == before
    again = _next(tmp_path, reg, state, pending, [NGINX])
    assert [event_key(e) for e in again.report.events] == [key]
    # a comment that went through moves it
    assert again.commit().advanced == (key,)
    moved = load_state(state).products[NGINX].advisories["CVE-2026-110001"]
    assert moved.content_hash == worse.content_hash()
    assert moved.first_seen_at == before.first_seen_at  # first seen stays the first time
    assert _next(tmp_path, reg, state, pending, [NGINX]).report.events == ()


def test_a_new_cve_moves_only_when_it_went_through(tmp_path: Path) -> None:
    reg, state, pending = _baseline(tmp_path)
    old = _adv("CVE-2026-110001", NGINX, "1.2.4")
    late = _adv("CVE-2026-300001", NGINX, "1.2.4")
    _serve(reg, NGINX, [("1.2.4", (old,))], extra=(late,))
    run = _next(tmp_path, reg, state, pending, [NGINX])
    (event,) = run.report.events
    assert event.kind == "new_cve"
    run.failed_runbook[event_key(event)] = "check 1: bad"
    run.commit()
    assert "CVE-2026-300001" not in load_state(state).products[NGINX].advisories
    again = _next(tmp_path, reg, state, pending, [NGINX])
    assert again.commit().advanced == (event_key(event),)
    assert "CVE-2026-300001" in load_state(state).products[NGINX].advisories


def test_records_that_were_never_an_event_move_even_when_another_event_failed(
    tmp_path: Path,
) -> None:
    reg, state, pending = _baseline(tmp_path)
    old = _adv("CVE-2026-110001", NGINX, "1.2.4")
    new = _adv("CVE-2026-210001", NGINX, "1.2.5")
    ended = _adv("CVE-2026-400001", NGINX, "1.0.9")  # a series that is over: recorded only
    nofix = advisory("CVE-2026-500001", product=NGINX, fixed=(), no_fix_stated=True)
    _serve(
        reg,
        NGINX,
        [("1.2.4", (old,)), ("1.2.5", (new,)), ("1.0.9", (ended,))],
        extra=(nofix,),
        ended=("1.0",),
    )
    run = _next(tmp_path, reg, state, pending, [NGINX])
    keys = [event_key(e) for e in run.report.events]
    assert keys == ["nginx:release:1.2.5"]  # the over series and "no fix" are not events
    run.failed_runbook[keys[0]] = "check 2: missing"
    summary = run.commit()
    assert summary.held and summary.advanced == ()
    nginx = load_state(state).products[NGINX]
    assert "1.0.9" in nginx.releases  # the release of the over series moved
    assert {"CVE-2026-400001", "CVE-2026-500001"} <= set(nginx.advisories)
    assert "1.2.5" not in nginx.releases and "CVE-2026-210001" not in nginx.advisories


def test_an_event_with_skipped_advisories_that_went_through_moves(tmp_path: Path) -> None:
    reg, state, pending = _baseline(tmp_path)
    nginx_key, _ = _two_new_releases(reg)
    run = _next(tmp_path, reg, state, pending, [NGINX, PHP])
    run.skipped.add(nginx_key)
    summary = run.commit()
    assert nginx_key in summary.advanced
    assert "1.2.5" in load_state(state).products[NGINX].releases


def test_a_product_that_failed_to_be_read_is_not_changed_at_all(tmp_path: Path) -> None:
    reg, state, pending = _baseline(tmp_path, products=(NGINX, PHP, NODE))
    _two_new_releases(reg)
    reg.serve(NODE, FetchError("down"))
    before = load_state(state)
    run = _next(tmp_path, reg, state, pending, [NGINX, PHP, NODE])
    assert run.report.exit_code == 2
    run.commit()
    after = load_state(state)
    assert after.products[NODE] == before.products[NODE]
    assert after.initialized_at == before.initialized_at
    assert "1.2.5" in after.products[NGINX].releases


def test_a_failed_notification_does_not_stop_the_record(tmp_path: Path) -> None:
    reg, state, pending = _baseline(tmp_path)
    nginx_key, php_key = _two_new_releases(reg)
    run = _next(tmp_path, reg, state, pending, [NGINX, PHP])
    run.failed_notification = True
    summary = run.commit()
    assert summary.advanced == (nginx_key, php_key)
    assert load_state(state) == load_state(pending)


def test_nothing_moved_leaves_the_file_alone_and_says_so(tmp_path: Path) -> None:
    reg, state, pending = _baseline(tmp_path)
    run = _next(tmp_path, reg, state, pending, [NGINX, PHP])
    assert run.report.events == ()
    before, mtime = state.read_bytes(), state.stat().st_mtime_ns
    summary = run.commit()
    assert not summary.state_written
    assert (state.read_bytes(), state.stat().st_mtime_ns) == (before, mtime)


def test_two_releases_with_the_same_advisory_keep_it_back_when_one_fails(tmp_path: Path) -> None:
    reg, state, pending = _baseline(tmp_path, products=(NGINX,))
    shared = _adv("CVE-2026-600001", NGINX, "1.2.5")
    shared = shared.model_copy(update={"fixed_versions": ("1.2.5", "1.3.1")})
    _serve(reg, NGINX, [("1.2.4", ()), ("1.2.5", (shared,)), ("1.3.1", (shared,))])
    # the old advisory is dropped from this fake source (the record keeps it); only releases matter
    run = _next(tmp_path, reg, state, pending, [NGINX])
    keys = [event_key(e) for e in run.report.events]
    assert keys == ["nginx:release:1.2.5", "nginx:release:1.3.1"]
    run.failed_runbook[keys[1]] = "check 3: bad"
    summary = run.commit()
    assert summary.advanced == (keys[0],)
    nginx = load_state(state).products[NGINX]
    assert "1.2.5" in nginx.releases and "1.3.1" not in nginx.releases
    assert "CVE-2026-600001" not in nginx.advisories  # one of its two events is still open
    again = _next(tmp_path, reg, state, pending, [NGINX])
    assert [event_key(e) for e in again.report.events] == [keys[1]]


def test_a_product_not_recorded_yet_stays_out_while_one_of_its_events_is_held(
    tmp_path: Path,
) -> None:
    # The first run happens while php is down: php has no record, the tool does.
    state, pending = tmp_path / "state.json", tmp_path / "pending.json"
    reg = FakeRegistry()
    _serve(reg, NGINX, [("1.2.4", (_adv("CVE-2026-110001", NGINX, "1.2.4"),))])
    reg.serve(PHP, FetchError("down"))
    _check(reg, state, pending, FIRST, [NGINX, PHP])
    assert PHP not in load_state(state).products
    # php comes back with two releases, both published after the tool's first run
    a, b = _adv("CVE-2026-7001", PHP, "1.2.5"), _adv("CVE-2026-7002", PHP, "1.2.6")
    rels = [("1.2.5", (a,)), ("1.2.6", (b,))]
    _serve(reg, PHP, rels)
    run = _next(tmp_path, reg, state, pending, [NGINX, PHP])
    keys = [event_key(e) for e in run.report.events]
    assert len(keys) == 2
    run.failed_runbook[keys[1]] = "claude: timed out"
    run.commit()
    assert PHP not in load_state(state).products  # all of it is read again next time
    again = _next(tmp_path, reg, state, pending, [NGINX, PHP])
    assert [event_key(e) for e in again.report.events] == keys
    assert again.commit().advanced == tuple(keys)
    assert set(load_state(state).products[PHP].releases) == {"1.2.5", "1.2.6"}


def test_the_job_that_dies_after_the_issue_and_before_the_record_repeats_the_event(
    tmp_path: Path,
) -> None:
    reg, state, pending = _baseline(tmp_path)
    nginx_key, php_key = _two_new_releases(reg)
    died = _next(tmp_path, reg, state, pending, [NGINX, PHP])  # Issues made; no commit-state
    assert [event_key(e) for e in died.report.events] == [nginx_key, php_key]
    repeat = _next(tmp_path, reg, state, pending, [NGINX, PHP])
    assert [event_key(e) for e in repeat.report.events] == [nginx_key, php_key]
    # the Issue step finds the existing Issues and reports success; then the record moves
    assert repeat.commit().advanced == (nginx_key, php_key)
    assert _next(tmp_path, reg, state, pending, [NGINX, PHP]).report.events == ()


def test_the_tools_first_run_commits_to_the_record_it_already_has(tmp_path: Path) -> None:
    state, pending = tmp_path / "state.json", tmp_path / "pending.json"
    reg = FakeRegistry()
    _serve(reg, NGINX, [("1.2.4", (_adv("CVE-2026-110001", NGINX, "1.2.4"),))])
    report = _check(reg, state, pending, FIRST, [NGINX])
    assert report.events == () and report.state_written
    summary = Run(root=tmp_path, report=report).commit()
    assert not summary.state_written and summary.advanced == () and summary.held == ()
    assert load_state(state) == load_state(pending)
    assert load_state(state).initialized_at == FIRST
    # the second run is a normal run
    second = _check(reg, state, pending, SECOND, [NGINX])
    assert not any(o.initialized for o in second.products.values())


def test_updated_at_of_a_product_moves_only_when_a_record_did(tmp_path: Path) -> None:
    reg, state, pending = _baseline(tmp_path)
    nginx_key, _ = _two_new_releases(reg)
    run = _next(tmp_path, reg, state, pending, [NGINX, PHP])
    before = load_state(state)
    run.failed_runbook[nginx_key] = "check 1: bad"
    run.commit()
    after = load_state(state)
    assert after.products[NGINX].updated_at == before.products[NGINX].updated_at
    assert after.products[PHP].updated_at == SECOND


# --- the three files must fit each other ----------------------------------------------------


def _run_with_two_events(tmp_path: Path) -> Run:
    reg, state, pending = _baseline(tmp_path)
    _two_new_releases(reg)
    return _next(tmp_path, reg, state, pending, [NGINX, PHP])


def _rewrite(path: Path, edit: Any) -> None:
    data = json.loads(path.read_text(encoding="utf-8"))
    edit(data)
    path.write_text(json.dumps(data), encoding="utf-8")


def _commit(run: Run) -> commit_module.CommitSummary:
    p = run.paths()
    return commit_state_files(
        state_path=run.state,
        pending_path=run.pending,
        report_path=p["report"],
        result_path=p["result"],
        publish_path=p["publish"],
    )


def _refused(run: Run, match: str) -> None:
    before = run.state.read_bytes()
    with pytest.raises(CommitInputError, match=match):
        p = run.paths()
        commit_state_files(
            state_path=run.state,
            pending_path=run.pending,
            report_path=p["report"],
            result_path=p["result"],
            publish_path=p["publish"],
        )
    assert run.state.read_bytes() == before  # nothing was written


def test_an_event_the_publish_file_lacks_is_held_not_a_failure_of_the_whole(
    tmp_path: Path,
) -> None:
    run = _run_with_two_events(tmp_path)
    run.write()
    _rewrite(run.paths()["publish"], lambda d: d["results"].pop())  # the php event's row
    summary = _commit(run)
    assert summary.advanced == ("nginx:release:1.2.5",)
    assert [h.event_key for h in summary.held] == ["php:release:1.2.5"]
    assert "no entry" in summary.held[0].reason
    assert "1.2.5" not in load_state(run.state).products[PHP].releases


def test_an_event_the_result_lacks_is_held(tmp_path: Path) -> None:
    run = _run_with_two_events(tmp_path)
    run.no_result_row.add("php:release:1.2.5")
    summary = run.commit()
    assert summary.advanced == ("nginx:release:1.2.5",)
    assert "no runbook was made" in summary.held[0].reason
    assert "1.2.5" not in load_state(run.state).products[PHP].releases


def test_an_issue_that_was_already_there_carries_the_event_though_no_runbook_was_made(
    tmp_path: Path,
) -> None:
    # The event was left out of the runbook step, or its runbook failed this time, but its
    # Issue was made by an earlier run (its mark is on it): that run's runbook passed every check.
    run = _run_with_two_events(tmp_path)
    run.no_result_row.add("nginx:release:1.2.5")
    run.failed_runbook["php:release:1.2.5"] = "check 3: the quote is not in the text"
    run.already.update({"nginx:release:1.2.5", "php:release:1.2.5"})
    summary = run.commit()
    assert summary.advanced == ("nginx:release:1.2.5", "php:release:1.2.5")
    assert summary.held == ()
    assert load_state(run.state) == load_state(run.pending)


def test_an_update_whose_issue_or_comment_was_already_there_carries_the_event(
    tmp_path: Path,
) -> None:
    reg, state, pending = _baseline(tmp_path)
    worse = _adv(_old_id(NGINX), NGINX, "1.2.4", severity=Severity.CRITICAL)
    _serve(reg, NGINX, [("1.2.4", (worse,))])
    run = _next(tmp_path, reg, state, pending, [NGINX])
    (event,) = run.report.events
    run.failed_runbook[event_key(event)] = "claude: timed out"
    run.already.add(event_key(event))
    assert run.commit().advanced == (event_key(event),)


def test_an_issue_that_failed_holds_the_event_even_when_the_runbook_was_made(
    tmp_path: Path,
) -> None:
    run = _run_with_two_events(tmp_path)
    run.failed_issue["php:release:1.2.5"] = "HTTP 403"
    summary = run.commit()
    assert [h.event_key for h in summary.held] == ["php:release:1.2.5"]
    assert summary.held[0].reason == "Issue step failed (issue): HTTP 403"


def test_a_failed_runbook_with_an_issue_that_was_just_created_is_held(tmp_path: Path) -> None:
    # Not the "already there" case: the Issue step says it made one for a runbook that failed.
    run = _run_with_two_events(tmp_path)
    run.write()
    publish = run.publish_file()
    made = tuple(
        item.model_copy(
            update={
                "status": "success",
                "action": "created",
                "issue_number": 7,
                "issue_url": "https://example.invalid/issues/7",
            }
        )
        if item.event_key == "php:release:1.2.5"
        else item
        for item in publish.results
    )
    run.paths()["publish"].write_text(
        PublishResult(results=made).model_dump_json(), encoding="utf-8"
    )
    run.failed_runbook["php:release:1.2.5"] = "check 2: missing"
    run.paths()["result"].write_text(run.result_file().model_dump_json(), encoding="utf-8")
    summary = commit_state_files(
        state_path=run.state,
        pending_path=run.pending,
        report_path=run.paths()["report"],
        result_path=run.paths()["result"],
        publish_path=run.paths()["publish"],
    )
    assert [h.event_key for h in summary.held] == ["php:release:1.2.5"]
    assert "runbook failed" in summary.held[0].reason


def test_a_result_row_for_an_event_the_report_lacks_is_refused(tmp_path: Path) -> None:
    run = _run_with_two_events(tmp_path)
    run.write()
    _rewrite(
        run.paths()["result"],
        lambda d: d["results"].append({**d["results"][0], "event_key": "nginx:release:9.9.9"}),
    )
    _refused(run, "result has an event the report lacks")


def test_a_publish_row_for_an_event_the_report_lacks_is_refused(tmp_path: Path) -> None:
    run = _run_with_two_events(tmp_path)
    run.write()
    _rewrite(
        run.paths()["publish"],
        lambda d: d["results"].append({**d["results"][0], "event_key": "nginx:release:9.9.9"}),
    )
    _refused(run, "publish file has an event the report lacks")


def test_rows_that_repeat_an_event_are_refused(tmp_path: Path) -> None:
    run = _run_with_two_events(tmp_path)
    run.write()
    _rewrite(run.paths()["publish"], lambda d: d["results"].append(d["results"][0]))
    _refused(run, "twice")
    run.write()
    _rewrite(run.paths()["result"], lambda d: d["results"].append(d["results"][0]))
    _refused(run, "twice")


def test_a_row_whose_kind_or_product_differs_from_the_report_is_refused(tmp_path: Path) -> None:
    run = _run_with_two_events(tmp_path)
    run.write()
    _rewrite(run.paths()["publish"], lambda d: d["results"][0].update(kind="new_cve"))
    _refused(run, "disagrees with the report")
    run.write()
    _rewrite(run.paths()["result"], lambda d: d["results"][0].update(product="node"))
    _refused(run, "disagrees with the report")


def test_a_publish_file_with_an_unknown_field_is_refused(tmp_path: Path) -> None:
    run = _run_with_two_events(tmp_path)
    run.write()
    _rewrite(run.paths()["publish"], lambda d: d["results"][0].update(surprise=1))
    _refused(run, "publish file")


def test_a_publish_file_with_a_wrong_version_or_status_is_refused(tmp_path: Path) -> None:
    run = _run_with_two_events(tmp_path)
    run.write()
    _rewrite(run.paths()["publish"], lambda d: d.update(schema_version=2))
    _refused(run, "publish file")
    run.write()
    _rewrite(run.paths()["publish"], lambda d: d["results"][0].update(status="done"))
    _refused(run, "publish file")


def test_a_publish_file_that_is_not_json_or_missing_is_refused(tmp_path: Path) -> None:
    run = _run_with_two_events(tmp_path)
    run.write()
    run.paths()["publish"].write_text("{", encoding="utf-8")
    _refused(run, "publish file")
    run.paths()["publish"].unlink()
    _refused(run, "publish file")


def test_a_result_file_that_cannot_be_read_is_refused(tmp_path: Path) -> None:
    run = _run_with_two_events(tmp_path)
    run.write()
    run.paths()["result"].write_text('{"schema_version": 1}', encoding="utf-8")
    _refused(run, "runbook result")


def test_a_report_of_a_manual_release_is_refused(tmp_path: Path) -> None:
    run = _run_with_two_events(tmp_path)
    run.write()
    _rewrite(run.paths()["report"], lambda d: d.update(mode="release"))
    _refused(run, "only a 'check' report")


def test_a_pending_record_that_is_not_from_this_report_is_refused(tmp_path: Path) -> None:
    run = _run_with_two_events(tmp_path)
    run.write()
    digest = "0" * 64

    def edit(d: dict[str, Any]) -> None:
        advisories = d["products"]["nginx"]["advisories"]
        advisories["CVE-2026-210001"]["content_hash"] = digest

    _rewrite(run.pending, edit)
    _refused(run, "does not hold")


def test_a_pending_record_that_changes_a_product_not_read_is_refused(tmp_path: Path) -> None:
    reg, state, pending = _baseline(tmp_path, products=(NGINX, PHP, NODE))
    _two_new_releases(reg)
    reg.serve(NODE, FetchError("down"))
    run = _next(tmp_path, reg, state, pending, [NGINX, PHP, NODE])
    run.write()
    _rewrite(run.pending, lambda d: d["products"]["node"].update(updated_at="2030-01-01T00:00:00Z"))
    _refused(run, "did not read")


def test_a_pending_record_that_is_broken_is_refused(tmp_path: Path) -> None:
    run = _run_with_two_events(tmp_path)
    run.write()
    run.pending.write_text("{}", encoding="utf-8")
    _refused(run, "pending record")


def test_a_real_record_that_is_broken_is_refused_and_left_as_it_is(tmp_path: Path) -> None:
    run = _run_with_two_events(tmp_path)
    run.write()
    run.state.write_text("not json", encoding="utf-8")
    _refused(run, "state")


# --- the function form ---------------------------------------------------------------------


def test_commit_state_as_a_function_takes_the_five_values_and_returns_the_record(
    tmp_path: Path,
) -> None:
    run = _run_with_two_events(tmp_path)
    run.failed_runbook["php:release:1.2.5"] = "check 1: bad"
    run.write()
    p = run.paths()
    old = load_state(run.state)
    pending = load_state(run.pending)
    result = run.result_file()
    publish = read_publish(p["publish"])
    new = commit_state(old, pending, run.report, result, publish)
    assert isinstance(new, State)
    assert "1.2.5" in new.products[NGINX].releases
    assert new.products[PHP] == old.products[PHP]
    assert plan_commit(old, pending, run.report, result, publish).state == new
    assert load_state(run.state) == old  # pure: nothing was written


def test_a_product_the_report_says_failed_is_copied_from_the_old_record_not_the_pending(
    tmp_path: Path,
) -> None:
    reg, state, pending = _baseline(tmp_path, products=(NGINX, PHP, NODE))
    _two_new_releases(reg)
    reg.serve(NODE, FetchError("down"))
    run = _next(tmp_path, reg, state, pending, [NGINX, PHP, NODE])
    run.write()
    old = load_state(state)
    tampered = load_state(pending).model_copy(
        update={
            "products": {
                **load_state(pending).products,
                NODE: old.products[NODE].model_copy(update={"releases": {}}),
            }
        }
    )
    with pytest.raises(CommitInputError, match="did not read"):
        commit_state(old, tampered, run.report, run.result_file(), run.publish_file())


# --- the key is the runbook step's own key --------------------------------------------------


def test_the_event_key_is_the_one_the_runbook_step_gives(tmp_path: Path) -> None:
    a, b = advisory("CVE-2026-100001"), advisory("CVE-2026-100002")
    from tests.runbook_helpers import release_event

    report = Report(
        mode="check",
        generated_at=RUNBOOK_NOW,
        today=TODAY,
        exit_code=0,
        state_written=False,
        products={},
        events=(release_event(a), cve_event(b), update_event(advisory("CVE-2026-100003"))),
        ending_series=(),
    )
    result = run_runbook(
        report,
        out_dir=tmp_path / "out",
        lang="ja",
        plugin_dir=PLUGIN_DIR,
        rules=load_rules(RULES_DIR),
        components=components(),
        now=RUNBOOK_NOW,
    )
    assert [r.event_key for r in result.results] == [event_key(e) for e in report.events]
    assert [r.event_key for r in result.results] == [
        "nginx:release:1.2.4",
        "nginx:cve:CVE-2026-100002",
        "nginx:update:CVE-2026-100003",
    ]


# --- the command ----------------------------------------------------------------------------


def _argv(run: Run) -> list[str]:
    p = run.paths()
    return [
        "commit-state",
        "--state",
        str(run.state),
        "--pending",
        str(run.pending),
        "--report",
        str(p["report"]),
        "--result",
        str(p["result"]),
        "--publish",
        str(p["publish"]),
    ]


def test_command_moves_the_record_and_prints_what_it_did(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    reg, state, pending = _baseline(tmp_path)
    nginx_key, php_key = _two_new_releases(reg)
    run = _next(tmp_path, reg, state, pending, [NGINX, PHP])
    run.failed_issue[php_key] = "HTTP 500"
    run.write()
    assert main(_argv(run)) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["state_written"] is True
    assert out["advanced"] == [nginx_key]
    assert out["held"] == [{"event_key": php_key, "reason": "Issue step failed (issue): HTTP 500"}]
    assert "1.2.5" in load_state(state).products[NGINX].releases
    assert "1.2.5" not in load_state(state).products[PHP].releases


def test_command_exit_code_for_inputs_that_do_not_fit(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run = _run_with_two_events(tmp_path)
    run.write()
    run.paths()["publish"].write_text("{", encoding="utf-8")
    before = run.state.read_bytes()
    assert main(_argv(run)) == EXIT_COMMIT_INPUT
    assert "commit-state" in capsys.readouterr().err
    assert run.state.read_bytes() == before


def test_command_exit_code_when_the_record_cannot_be_written(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    run = _run_with_two_events(tmp_path)
    run.write()

    def broken(path: Path, state: State) -> bool:
        raise PermissionError("read-only")

    monkeypatch.setattr(commit_module, "save_state", broken)
    assert main(_argv(run)) == EXIT_COMMIT_WRITE
    assert "cannot write the record" in capsys.readouterr().err


def test_the_exit_codes_are_new_values() -> None:
    from advisory_runbook.events import EXIT_OK, EXIT_PRODUCT_FAILED, EXIT_STATE_ERROR, EXIT_USAGE
    from advisory_runbook.runbook.pipeline import EXIT_BAD_INPUT, EXIT_EVENT_FAILED

    taken = {
        EXIT_OK,
        EXIT_PRODUCT_FAILED,
        EXIT_STATE_ERROR,
        EXIT_USAGE,
        EXIT_BAD_INPUT,
        EXIT_EVENT_FAILED,
    }
    assert EXIT_COMMIT_INPUT not in taken and EXIT_COMMIT_WRITE not in taken
    assert {EXIT_COMMIT_INPUT, EXIT_COMMIT_WRITE} == {6, 7}


def test_command_summary_can_go_to_a_file(tmp_path: Path) -> None:
    reg, state, pending = _baseline(tmp_path)
    _two_new_releases(reg)
    run = _next(tmp_path, reg, state, pending, [NGINX, PHP])
    run.write()
    out = tmp_path / "sub" / "summary.json"
    assert main([*_argv(run), "-o", str(out)]) == 0
    assert json.loads(out.read_text(encoding="utf-8"))["state_written"] is True
