"""``detect``: the rules of new-arrival detection, on fake product results."""

from __future__ import annotations

from datetime import UTC, date, datetime

from advisory_runbook.detect import detect
from advisory_runbook.events import AdvisoryUpdate, NewCve, NewRelease
from advisory_runbook.models import Product, Severity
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
