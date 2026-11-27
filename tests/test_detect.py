"""``detect``: the rules of new-arrival detection, on fake product results."""

from __future__ import annotations

from datetime import UTC, date, datetime

from advisory_runbook.detect import Detection, detect
from advisory_runbook.events import AdvisoryUpdate, NewCve, NewRelease
from advisory_runbook.models import Product, ProductSuccess, Severity
from tests.factories import NOW, TODAY, advisory, release, series, success

LATER = datetime(2026, 11, 28, 12, 0, tzinfo=UTC)


def _first(product: Product = Product.NGINX):  # type: ignore[no-untyped-def]
    a1 = advisory("CVE-2026-100001")
    r1 = release("1.2.4", advisories=(a1,))
    result = success(product, releases=(r1,), advisories=(a1,))
    return detect(None, result, now=NOW, today=TODAY), a1, r1


def test_first_run_records_and_reports_nothing() -> None:
    det, a1, _ = _first()
    assert det.events == ()
    assert det.initialized
    assert set(det.state.releases) == {"1.2.4"}
    assert set(det.state.advisories) == {a1.advisory_id}
    assert det.state.advisories[a1.advisory_id].content_hash == a1.content_hash()


def test_first_run_does_not_record_releases_without_security_fix() -> None:
    plain = release("1.2.5")
    det = detect(None, success(releases=(plain,)), now=NOW, today=TODAY)
    assert det.state.releases == {}


def test_second_run_reports_only_the_added_release() -> None:
    first, a1, r1 = _first()
    a2 = advisory("CVE-2026-100002", fixed=("1.2.5",))
    r2 = release("1.2.5", advisories=(a2,))
    again = detect(
        first.state,
        success(releases=(r1, r2), advisories=(a1, a2)),
        now=LATER,
        today=TODAY,
    )
    assert not again.initialized
    assert len(again.events) == 1
    ev = again.events[0]
    assert isinstance(ev, NewRelease)
    assert ev.release.version == "1.2.5"
    assert ev.advisories == (a2,)
    assert set(again.state.releases) == {"1.2.4", "1.2.5"}
    # the advisory that came with the release is not also reported on its own
    assert not [e for e in again.events if isinstance(e, NewCve)]


def test_unchanged_input_reports_nothing_and_changes_nothing() -> None:
    first, a1, r1 = _first()
    again = detect(first.state, success(releases=(r1,), advisories=(a1,)), now=LATER, today=TODAY)
    assert again.events == ()
    assert again.state == first.state


def test_changed_severity_is_an_update() -> None:
    first, _a1, r1 = _first()
    changed = advisory("CVE-2026-100001", severity=Severity.CRITICAL)
    again = detect(
        first.state, success(releases=(r1,), advisories=(changed,)), now=LATER, today=TODAY
    )
    (ev,) = again.events
    assert isinstance(ev, AdvisoryUpdate)
    assert [(c.field, c.old, c.new) for c in ev.changes] == [("severity", "high", "critical")]
    assert ev.release_versions == ("1.2.4",)
    rec = again.state.advisories["CVE-2026-100001"]
    assert rec.first_seen_at == NOW
    assert rec.updated_at == LATER
    # the update is reported once: the record now holds the new hash
    third = detect(
        again.state, success(releases=(r1,), advisories=(changed,)), now=LATER, today=TODAY
    )
    assert third.events == ()


def test_cve_added_later_is_an_update_with_the_new_cve_in_the_changes() -> None:
    ghsa = advisory("GHSA-aaaa-bbbb-cccc", cve_ids=(), reasons=("CVE not assigned yet",))
    r = release("1.2.4", advisories=(ghsa,))
    first = detect(None, success(releases=(r,), advisories=(ghsa,)), now=NOW, today=TODAY)
    later = advisory("GHSA-aaaa-bbbb-cccc", cve_ids=("CVE-2026-100077",))
    r2 = release("1.2.4", advisories=(later,))
    again = detect(
        first.state, success(releases=(r2,), advisories=(later,)), now=LATER, today=TODAY
    )
    (ev,) = again.events
    assert isinstance(ev, AdvisoryUpdate)
    fields = {c.field: (c.old, c.new) for c in ev.changes}
    assert fields["cve_ids"] == ("(none)", "CVE-2026-100077")
    assert "review_reasons" in fields


def test_text_change_shows_digests_not_the_text() -> None:
    first, _a1, r1 = _first()
    changed = advisory("CVE-2026-100001", text="A different text.")
    (ev,) = detect(
        first.state, success(releases=(r1,), advisories=(changed,)), now=LATER, today=TODAY
    ).events
    assert isinstance(ev, AdvisoryUpdate)
    (c,) = ev.changes
    assert c.field == "evidence_text"
    assert c.old is not None and c.old.startswith("sha256:")
    assert "different" not in str(c.new)


def test_new_advisory_for_a_recorded_release_is_a_new_cve() -> None:
    first, a1, _r1 = _first()
    a2 = advisory("CVE-2026-100002")
    r1b = release("1.2.4", advisories=(a1, a2))
    again = detect(
        first.state, success(releases=(r1b,), advisories=(a1, a2)), now=LATER, today=TODAY
    )
    (ev,) = again.events
    assert isinstance(ev, NewCve)
    assert ev.advisory.advisory_id == "CVE-2026-100002"
    assert ev.release_versions == ("1.2.4",)


def test_release_without_security_fix_is_never_reported() -> None:
    first, a1, r1 = _first()
    plain = release("1.2.5")
    again = detect(
        first.state, success(releases=(r1, plain), advisories=(a1,)), now=LATER, today=TODAY
    )
    assert again.events == ()
    assert "1.2.5" not in again.state.releases  # so it is new if it later gains the tag


def test_release_that_gains_the_security_tag_later_is_new() -> None:
    first, a1, r1 = _first()
    plain = release("1.2.5")
    mid = detect(
        first.state, success(releases=(r1, plain), advisories=(a1,)), now=LATER, today=TODAY
    )
    a2 = advisory("CVE-2026-100002", fixed=("1.2.5",))
    tagged = release("1.2.5", advisories=(a2,))
    again = detect(
        mid.state, success(releases=(r1, tagged), advisories=(a1, a2)), now=LATER, today=TODAY
    )
    (ev,) = again.events
    assert isinstance(ev, NewRelease)
    assert ev.release.version == "1.2.5"


def test_only_supported_series_are_reported_but_everything_is_recorded() -> None:
    first, a1, r1 = _first()
    a_old = advisory("CVE-2026-100010", fixed=("0.9.9",))
    r_old = release("0.9.9", advisories=(a_old,))
    ended = series("0.9", ends_on=date(2026, 6, 30))
    live = series("1.2")
    result = success(releases=(r1, r_old), advisories=(a1, a_old), series_list=(ended, live))
    again = detect(first.state, result, now=LATER, today=TODAY)
    assert again.events == ()
    assert "0.9.9" in again.state.releases
    assert "CVE-2026-100010" in again.state.advisories
    # the same advisory changing later is not reported either (its series is over)
    a_old2 = advisory("CVE-2026-100010", fixed=("0.9.9",), severity=Severity.LOW)
    r_old2 = release("0.9.9", advisories=(a_old2,))
    third = detect(
        again.state,
        success(releases=(r1, r_old2), advisories=(a1, a_old2), series_list=(ended, live)),
        now=LATER,
        today=TODAY,
    )
    assert third.events == ()


def test_series_not_in_the_support_table_is_reported_as_unknown_not_dropped() -> None:
    first, a1, r1 = _first()
    a2 = advisory("CVE-2026-100002", fixed=("1.3.0",))
    r2 = release("1.3.0", advisories=(a2,))
    result = success(releases=(r1, r2), advisories=(a1, a2), series_list=(series("1.2"),))
    (ev,) = detect(first.state, result, now=LATER, today=TODAY).events
    assert isinstance(ev, NewRelease)
    assert ev.series.support == "unknown"


def test_series_ending_within_90_days_is_marked() -> None:
    first, a1, r1 = _first()
    a2 = advisory("CVE-2026-100002", fixed=("1.2.5",))
    r2 = release("1.2.5", advisories=(a2,))

    def status(ends_on: date):  # type: ignore[no-untyped-def]
        result = success(
            releases=(r1, r2), advisories=(a1, a2), series_list=(series("1.2", ends_on=ends_on),)
        )
        (ev,) = detect(first.state, result, now=LATER, today=TODAY).events
        assert isinstance(ev, NewRelease)
        return ev.series

    s = status(date(2027, 2, 25))  # exactly 90 days after 2026-11-27
    assert (s.days_until_end, s.ending_soon) == (90, True)
    s = status(date(2027, 2, 26))
    assert (s.days_until_end, s.ending_soon) == (91, False)
    s = status(TODAY)  # last day
    assert (s.days_until_end, s.ending_soon) == (0, True)
    s = status(date(2099, 1, 1))
    assert s.ending_soon is False
    open_ended = success(
        releases=(r1, r2), advisories=(a1, a2), series_list=(series("1.2", ends_on=None),)
    )
    (ev,) = detect(first.state, open_ended, now=LATER, today=TODAY).events
    assert isinstance(ev, NewRelease)
    assert (ev.series.days_until_end, ev.series.ending_soon) == (None, False)


# --- a product read for the first time after the tool's first run -------------------------


def _late(result: ProductSuccess) -> Detection:
    return detect(None, result, now=LATER, today=TODAY, tool_first_run=NOW)


def test_late_first_read_reports_what_came_out_since_the_tools_first_run() -> None:
    a_old = advisory("CVE-2026-100001", fixed=("1.2.3",))
    a_same_day = advisory("CVE-2026-100002", fixed=("1.2.4",))
    a_new = advisory("CVE-2026-100003", fixed=("1.2.5",))
    old = release("1.2.3", advisories=(a_old,), released_on=date(2026, 11, 26))
    same_day = release("1.2.4", advisories=(a_same_day,), released_on=date(2026, 11, 27))
    new = release("1.2.5", advisories=(a_new,), released_on=date(2026, 11, 28))
    result = success(releases=(old, same_day, new), advisories=(a_old, a_same_day, a_new))
    det = _late(result)
    assert [(type(e), e.release.version) for e in det.events if isinstance(e, NewRelease)] == [
        (NewRelease, "1.2.4"),
        (NewRelease, "1.2.5"),
    ]
    assert len(det.events) == 2  # the old release and its advisory are recorded only
    assert all(isinstance(e, NewRelease) and e.review_note is None for e in det.events)
    assert det.initialized
    assert set(det.state.releases) == {"1.2.3", "1.2.4", "1.2.5"}
    assert set(det.state.advisories) == {
        a_old.advisory_id,
        a_same_day.advisory_id,
        a_new.advisory_id,
    }
    again = detect(det.state, result, now=LATER, today=TODAY)
    assert again.events == ()  # each is reported once


def test_the_tools_very_first_run_still_only_records() -> None:
    a = advisory()
    r = release("1.2.4", advisories=(a,), released_on=date(2026, 11, 28))
    det = detect(None, success(releases=(r,), advisories=(a,)), now=NOW, today=TODAY)
    assert det.events == ()


def test_late_first_read_reports_an_undated_release_for_review() -> None:
    p = Product.NODE
    a = advisory("CVE-2026-100001", product=p, fixed=("22.1.0",))
    r = release("22.1.0", product=p, advisories=(a,), released_on=None)
    det = _late(success(p, releases=(r,), advisories=(a,)))
    (ev,) = det.events
    assert isinstance(ev, NewRelease)
    assert ev.release.version == "22.1.0"
    assert ev.review_note is not None and "date is not published" in ev.review_note


def test_late_first_read_reports_an_advisory_no_release_explains_for_review() -> None:
    a_linked_old = advisory("CVE-2026-100001", fixed=("1.2.3",))
    old = release("1.2.3", advisories=(a_linked_old,), released_on=date(2026, 11, 1))
    a_loose = advisory("CVE-2026-100002", fixed=("1.2.9",))  # no release in the list has it
    det = _late(success(releases=(old,), advisories=(a_linked_old, a_loose)))
    (ev,) = det.events
    assert isinstance(ev, NewCve)
    assert ev.advisory.advisory_id == "CVE-2026-100002"
    assert ev.review_note is not None and "no date" in ev.review_note


def test_late_first_read_reports_an_unreadable_fix_even_when_its_release_is_old() -> None:
    unread = advisory("CVE-2026-100001", fixed=(), reasons=("the fix text could not be read",))
    stated = advisory("CVE-2026-100002", fixed=(), no_fix_stated=True)
    det = _late(success(advisories=(unread, stated), series_list=(series("1.2"),)))
    (ev,) = det.events
    assert isinstance(ev, NewCve)
    assert ev.advisory.advisory_id == "CVE-2026-100001"
    assert ev.series == ()
    assert ev.review_note is not None and "no fixed version could be read" in ev.review_note


# --- an advisory without a named fixed version --------------------------------------------


def test_an_advisory_that_states_there_is_no_fix_is_recorded_not_reported() -> None:
    first = _first()[0]
    a = advisory("CVE-2026-100009", fixed=(), no_fix_stated=True, reasons=("no fix yet",))
    result = success(
        releases=(release("1.2.4", advisories=(advisory("CVE-2026-100001"),)),),
        advisories=(advisory("CVE-2026-100001"), a),
    )
    det = detect(first.state, result, now=LATER, today=TODAY)
    assert det.events == ()
    assert a.advisory_id in det.state.advisories
    assert det.state.advisories[a.advisory_id].no_fix_stated


def test_an_advisory_whose_fix_could_not_be_read_is_reported_for_review() -> None:
    first = _first()[0]
    a = advisory("CVE-2026-100009", fixed=(), reasons=("fixed-in text could not be read",))
    base = advisory("CVE-2026-100001")
    result = success(releases=(release("1.2.4", advisories=(base,)),), advisories=(base, a))
    det = detect(first.state, result, now=LATER, today=TODAY)
    (ev,) = det.events
    assert isinstance(ev, NewCve)
    assert ev.advisory.advisory_id == "CVE-2026-100009"
    assert ev.series == ()
    assert ev.review_note is not None and "no fixed version could be read" in ev.review_note
    again = detect(det.state, result, now=LATER, today=TODAY)
    assert again.events == ()  # reported once


def test_an_unreadable_fix_that_changes_is_reported_as_an_update() -> None:
    a1 = advisory("CVE-2026-100009", fixed=(), reasons=("fixed-in text could not be read",))
    first = detect(
        None, success(advisories=(a1,), series_list=(series("1.2"),)), now=NOW, today=TODAY
    )
    a2 = advisory(
        "CVE-2026-100009",
        fixed=(),
        reasons=("fixed-in text could not be read",),
        severity=Severity.CRITICAL,
    )
    det = detect(
        first.state, success(advisories=(a2,), series_list=(series("1.2"),)), now=LATER, today=TODAY
    )
    (ev,) = det.events
    assert isinstance(ev, AdvisoryUpdate)
    assert ev.series == () and ev.review_note is not None


def test_a_changed_title_and_workaround_show_as_an_update() -> None:
    first = _first()[0]
    a = advisory("CVE-2026-100001", title="A new title", workaround="Disable the module.")
    result = success(
        releases=(release("1.2.4", advisories=(advisory("CVE-2026-100001"),)),), advisories=(a,)
    )
    (ev,) = detect(first.state, result, now=LATER, today=TODAY).events
    assert isinstance(ev, AdvisoryUpdate)
    assert {c.field for c in ev.changes} == {"title", "workaround"}
