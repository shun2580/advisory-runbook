"""The record of failures: how it is updated run by run, the 3-in-a-row limit, the file."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import pytest

from advisory_runbook.failures.model import (
    MAX_GENERATION_FAILURES,
    MAX_REASON_CHARS,
    FailureItem,
    Failures,
    FailuresError,
    HumanInfo,
    Observation,
    Observed,
    clear_generation_count,
    dump_failures,
    empty_failures,
    load_failures,
    needs_human,
    parse_failures,
    save_failures,
    update_failures,
)
from advisory_runbook.models import Product
from tests.factories import NOW

KEY = "nginx:release:1.30.3"


def runbook_fail(
    event_key: str = KEY, *, stage: str = "validate", attempted: bool = True
) -> Observed:
    return Observed(
        kind="runbook",
        stage=stage,
        reason="check 2: missing from the output: CVE-2026-1",
        product=Product.NGINX,
        event_key=event_key,
        attempted=attempted,
        info=HumanInfo(version="1.30.3", cves=("CVE-2026-1",), urls=("https://example.invalid/a",)),
    )


def fetch_fail(product: Product = Product.PHP) -> Observed:
    return Observed(kind="fetch", stage="fetch", reason="HTTP 503", product=product)


def run(prev: Failures, *failures: Observed, ok: tuple[str, ...] = (), at: int = 0) -> Failures:
    obs = Observation(failures=tuple(failures), generation_succeeded=frozenset(ok))
    return update_failures(prev, obs, NOW + timedelta(hours=at)).record


def test_a_first_failure_is_recorded_with_one_in_a_row() -> None:
    rec = run(empty_failures(), fetch_fail())
    (item,) = rec.items
    assert (item.kind, item.product, item.stage) == ("fetch", Product.PHP, "fetch")
    assert item.first_failed_at == item.last_failed_at == NOW
    assert (item.consecutive, item.renotified, item.needs_human) == (1, False, False)


def test_a_failure_seen_again_keeps_its_first_time_and_counts_up() -> None:
    rec = run(empty_failures(), fetch_fail())
    rec = run(rec, fetch_fail(), at=6)
    rec = run(rec, fetch_fail(), at=12)
    (item,) = rec.items
    assert item.first_failed_at == NOW
    assert item.last_failed_at == NOW + timedelta(hours=12)
    assert item.consecutive == 3


def test_an_item_missing_from_this_run_is_gone_and_the_others_stay() -> None:
    rec = run(empty_failures(), fetch_fail(Product.PHP), fetch_fail(Product.NODE))
    rec = run(rec, fetch_fail(Product.NODE), at=6)
    assert [i.product for i in rec.items] == [Product.NODE]
    assert rec.items[0].first_failed_at == NOW  # NODE kept its first time
    assert run(rec, at=12).items == ()


def test_a_changed_stage_is_still_the_same_item_except_for_notify() -> None:
    rec = run(empty_failures(), runbook_fail(stage="claude"))
    rec = run(rec, runbook_fail(stage="validate"), at=6)
    (item,) = rec.items
    assert (item.stage, item.consecutive, item.first_failed_at) == ("validate", 2, NOW)

    both = run(
        empty_failures(),
        Observed(kind="notify", stage="slack", reason="x", product=Product.NGINX, event_key=KEY),
        Observed(kind="notify", stage="generic", reason="y", product=Product.NGINX, event_key=KEY),
    )
    assert sorted(i.stage for i in both.items) == ["generic", "slack"]


def test_reason_is_one_line_and_cut() -> None:
    long = "line one\nline two   " + "x" * 1000
    rec = run(empty_failures(), Observed(kind="auth", stage="claude", reason=long))
    reason = rec.items[0].reason
    assert "\n" not in reason and "  " not in reason
    assert len(reason) <= MAX_REASON_CHARS and reason.endswith("…")


def test_items_have_a_stable_order() -> None:
    rec = run(
        empty_failures(),
        Observed(kind="notify", stage="slack", reason="n", product=Product.NGINX, event_key=KEY),
        runbook_fail(),
        fetch_fail(Product.PHP),
        fetch_fail(Product.APACHE),
        Observed(kind="auth", stage="claude", reason="no token"),
    )
    assert [(i.kind, i.product) for i in rec.items] == [
        ("auth", None),
        ("fetch", Product.APACHE),
        ("fetch", Product.PHP),
        ("runbook", Product.NGINX),
        ("notify", Product.NGINX),
    ]


# ---- three failures in a row ------------------------------------------------------------


def test_three_failed_generations_in_a_row_need_a_human_from_the_fourth_run() -> None:
    rec = empty_failures()
    for n in range(1, MAX_GENERATION_FAILURES + 1):
        assert not needs_human(rec, KEY), f"before failure {n}"
        rec = run(rec, runbook_fail(), at=6 * n)
        assert rec.generation_failures[KEY] == n
    # after the third failure the fourth run must not call Claude
    assert needs_human(rec, KEY)
    assert rec.items[0].needs_human is True


def test_the_first_two_failures_are_not_marked_as_needing_a_human() -> None:
    rec = run(empty_failures(), runbook_fail())
    rec = run(rec, runbook_fail(), at=6)
    assert rec.generation_failures[KEY] == 2
    assert rec.items[0].needs_human is False
    assert not needs_human(rec, KEY)


def test_a_run_that_did_not_call_claude_keeps_the_count_at_three() -> None:
    rec = empty_failures()
    for n in range(3):
        rec = run(rec, runbook_fail(), at=6 * n)
    rec = run(rec, runbook_fail(attempted=False), at=24)
    assert rec.generation_failures[KEY] == MAX_GENERATION_FAILURES
    assert rec.items[0].needs_human is True and rec.items[0].consecutive == 4


def test_a_success_drops_the_count() -> None:
    rec = run(empty_failures(), runbook_fail())
    rec = run(rec, runbook_fail(), at=6)
    rec = run(rec, ok=(KEY,), at=12)
    assert rec.generation_failures == {} and rec.items == ()


def test_the_count_is_per_event_key_and_an_event_not_mentioned_keeps_it() -> None:
    other = "nginx:release:1.30.4"
    rec = run(empty_failures(), runbook_fail(), runbook_fail(other))
    rec = run(rec, runbook_fail(), at=6)  # `other` is not mentioned: no failure, no success
    assert rec.generation_failures == {KEY: 2, other: 1}


def test_a_failure_and_a_success_for_the_same_event_is_refused() -> None:
    with pytest.raises(ValueError, match="both succeeded and failed"):
        run(empty_failures(), runbook_fail(), ok=(KEY,))


def test_clear_generation_count_removes_only_that_key() -> None:
    other = "nginx:release:1.30.4"
    rec = run(empty_failures(), runbook_fail(), runbook_fail(other))
    cleared = clear_generation_count(rec, KEY)
    assert cleared.generation_failures == {other: 1}
    assert clear_generation_count(cleared, KEY) is cleared
    # the item stays: the next run no longer sees it failing, and drops it
    assert cleared.items == rec.items


def test_non_runbook_items_never_need_a_human() -> None:
    rec = empty_failures()
    for n in range(5):
        rec = run(rec, fetch_fail(), at=6 * n)
    assert rec.items[0].needs_human is False and rec.generation_failures == {}


# ---- the 24-hour reminder ---------------------------------------------------------------


def test_reminder_is_offered_once_after_24_hours_from_the_first_failure() -> None:
    rec = run(empty_failures(), fetch_fail())
    for hours in (6, 12, 18, 23):
        upd = update_failures(rec, Observation((fetch_fail(),)), NOW + timedelta(hours=hours))
        assert upd.renotify == (), hours
        rec = upd.record
    upd = update_failures(rec, Observation((fetch_fail(),)), NOW + timedelta(hours=24))
    assert [i.product for i in upd.renotify] == [Product.PHP]
    # the mark is set when the reminder is tried: it is not offered a second time
    assert upd.renotify[0].renotified and upd.record.items[0].renotified
    for hours in (30, 36, 100):
        again = update_failures(
            upd.record, Observation((fetch_fail(),)), NOW + timedelta(hours=hours)
        )
        assert again.renotify == () and again.record.items[0].renotified, hours
        upd = again


def test_only_the_items_past_24_hours_are_offered() -> None:
    rec = run(empty_failures(), fetch_fail(Product.PHP))
    upd = update_failures(
        rec,
        Observation((fetch_fail(Product.PHP), fetch_fail(Product.NODE))),
        NOW + timedelta(hours=25),
    )
    assert [i.product for i in upd.renotify] == [Product.PHP]
    assert [i.renotified for i in upd.record.items] == [False, True]  # node, php (by name)


def test_a_fixed_then_failing_again_item_starts_a_new_24_hours() -> None:
    rec = run(empty_failures(), fetch_fail())
    rec = run(rec, at=10)  # fixed
    upd = update_failures(rec, Observation((fetch_fail(),)), NOW + timedelta(hours=30))
    assert upd.renotify == () and upd.record.items[0].first_failed_at == NOW + timedelta(hours=30)


# ---- what is carried over when a run could not look ----------------------------------------


def issue_fail(event_key: str = KEY) -> Observed:
    return Observed(
        kind="issue", stage="create", reason="HTTP 500", product=Product.NGINX, event_key=event_key
    )


def notify_fail(target: str = "slack", event_key: str | None = KEY) -> Observed:
    return Observed(
        kind="notify", stage=target, reason="HTTP 404", product=Product.NGINX, event_key=event_key
    )


def test_a_failed_fetch_keeps_the_runbook_and_issue_items_of_that_product() -> None:
    rec = run(empty_failures(), runbook_fail(), issue_fail("nginx:release:1.30.4"))
    rec = run(rec, runbook_fail(), at=6)  # the issue item is not seen (its event was handled)
    assert [i.kind for i in rec.items] == ["runbook"]

    rec = run(empty_failures(), runbook_fail(), issue_fail("nginx:release:1.30.4"))
    obs = Observation(
        failures=(fetch_fail(Product.NGINX),), fetch_failed=frozenset({Product.NGINX})
    )
    upd = update_failures(rec, obs, NOW + timedelta(hours=6))
    kinds = {i.kind: i for i in upd.record.items}
    assert set(kinds) == {"fetch", "runbook", "issue"}
    # carried over unchanged: no new "last failure", no extra count
    assert kinds["runbook"] == rec.items[0] and kinds["issue"] == rec.items[1]
    assert upd.record.generation_failures == rec.generation_failures


def test_items_of_other_products_are_not_carried_over_by_a_failed_fetch() -> None:
    other = Observed(
        kind="runbook",
        stage="validate",
        reason="r",
        product=Product.NODE,
        event_key="node:release:1",
    )
    rec = run(empty_failures(), other, runbook_fail())
    obs = Observation(
        failures=(fetch_fail(Product.NGINX),), fetch_failed=frozenset({Product.NGINX})
    )
    upd = update_failures(rec, obs, NOW + timedelta(hours=6))
    assert sorted(i.kind for i in upd.record.items) == ["fetch", "runbook"]
    assert {i.product for i in upd.record.items} == {Product.NGINX}


def test_a_carried_over_item_keeps_its_24_hour_clock() -> None:
    rec = run(empty_failures(), runbook_fail())
    obs = Observation(
        failures=(fetch_fail(Product.NGINX),), fetch_failed=frozenset({Product.NGINX})
    )
    upd = update_failures(rec, obs, NOW + timedelta(hours=25))
    assert {i.kind for i in upd.renotify} == {"runbook"}  # the new fetch item has no 24 hours yet
    runbook = next(i for i in upd.record.items if i.kind == "runbook")
    assert runbook.first_failed_at == NOW and runbook.renotified


def test_a_failed_fetch_keeps_the_count_so_three_in_a_row_is_not_restarted() -> None:
    rec = run(empty_failures(), runbook_fail())
    rec = run(rec, runbook_fail(), at=6)
    obs = Observation(
        failures=(fetch_fail(Product.NGINX),), fetch_failed=frozenset({Product.NGINX})
    )
    rec = update_failures(rec, obs, NOW + timedelta(hours=12)).record
    rec = run(rec, runbook_fail(), at=18)
    assert rec.generation_failures[KEY] == 3 and needs_human(rec, KEY)


def test_a_run_without_an_authentication_secret_does_not_count_a_generation() -> None:
    rec = empty_failures()
    for n in range(6):
        rec = run(
            rec,
            Observed(kind="auth", stage="claude", reason="no token"),
            runbook_fail(attempted=False),
            at=6 * n,
        )
    assert rec.generation_failures == {}
    assert not any(i.needs_human for i in rec.items)
    assert not needs_human(rec, KEY)


def test_a_notify_item_stays_until_that_target_sends_again() -> None:
    rec = run(empty_failures(), notify_fail("slack"), notify_fail("generic"))
    assert sorted(i.stage for i in rec.items) == ["generic", "slack"]
    # nothing observed, no target confirmed: both stay, unchanged
    upd = update_failures(rec, Observation(), NOW + timedelta(hours=6))
    assert upd.record.items == rec.items
    # slack sent fine later: its item goes, the other stays
    upd = update_failures(
        rec, Observation(notify_targets_ok=frozenset({"slack"})), NOW + timedelta(hours=12)
    )
    assert [i.stage for i in upd.record.items] == ["generic"]


def test_a_notify_failure_seen_again_is_counted_even_if_the_target_also_succeeded() -> None:
    rec = run(empty_failures(), notify_fail("slack", KEY))
    upd = update_failures(
        rec,
        Observation((notify_fail("slack", KEY),), notify_targets_ok=frozenset({"slack"})),
        NOW + timedelta(hours=6),
    )
    (item,) = upd.record.items
    assert item.consecutive == 2 and item.first_failed_at == NOW


def test_an_auth_item_is_never_carried_over() -> None:
    rec = run(empty_failures(), Observed(kind="auth", stage="claude", reason="no token"))
    obs = Observation(fetch_failed=frozenset(Product))
    assert update_failures(rec, obs, NOW + timedelta(hours=6)).record.items == ()


# ---- the file -----------------------------------------------------------------------------


def _record() -> Failures:
    rec = run(empty_failures(), runbook_fail(), fetch_fail())
    return run(rec, runbook_fail(), fetch_fail(), at=6)


def test_round_trip_and_stable_text() -> None:
    rec = _record()
    text = dump_failures(rec)
    assert parse_failures(text) == rec
    assert text.endswith("\n") and dump_failures(parse_failures(text)) == text


def test_missing_file_is_the_empty_record(tmp_path: Path) -> None:
    assert load_failures(tmp_path / "failures.json") == empty_failures()


def test_save_reports_a_change_and_does_not_rewrite_when_unchanged(tmp_path: Path) -> None:
    path = tmp_path / "deep" / "failures.json"
    rec = _record()
    assert save_failures(path, rec) is True
    assert load_failures(path) == rec
    mtime = path.stat().st_mtime_ns
    assert save_failures(path, rec) is False
    assert path.stat().st_mtime_ns == mtime
    assert save_failures(path, empty_failures()) is True
    assert not list(path.parent.glob("*.tmp"))


@pytest.mark.parametrize(
    "text",
    ["", "not json", "[]", "{}"],
)
def test_a_broken_file_is_an_error_and_never_an_empty_record(tmp_path: Path, text: str) -> None:
    path = tmp_path / "failures.json"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(FailuresError):
        load_failures(path)
    assert path.read_text(encoding="utf-8") == text  # untouched


def test_a_wrong_shape_is_an_error(tmp_path: Path) -> None:
    good = dump_failures(_record())
    cases = {
        "schema_version": good.replace('"schema_version": 1', '"schema_version": 2'),
        "unknown field": good.replace('"items"', '"extra": 1,\n  "items"'),
        "bad kind": good.replace('"kind": "fetch"', '"kind": "other"'),
        "zero count": good.replace('"consecutive": 2', '"consecutive": 0'),
        "bad generation": good.replace(f'"{KEY}": 2', f'"{KEY}": 0'),
    }
    for name, text in cases.items():
        assert text != good, name
        path = tmp_path / f"{name.replace(' ', '_')}.json"
        path.write_text(text, encoding="utf-8")
        with pytest.raises(FailuresError):
            load_failures(path)


def test_two_items_for_the_same_failure_are_an_error() -> None:
    item = _record().items[0]
    dup = FailureItem.model_validate(item.model_dump())
    with pytest.raises(ValueError, match="same failure"):
        Failures(schema_version=1, items=(item, dup), generation_failures={})


def test_unreadable_file_is_an_error(tmp_path: Path) -> None:
    path = tmp_path / "failures.json"
    path.mkdir()
    with pytest.raises(FailuresError):
        load_failures(path)
