"""Section 0 of the runbook: built from saved documents and from small hand-made events.

The nginx and Node.js vulnerability documents are saved copies (see ``THIRD_PARTY_NOTICES.md``);
the Apache and PHP documents and the Node.js schedule are made up
(``tests/fixtures/synthetic/*/README.md``).
The events come from ``run_release`` over the saved documents (no network). The warning
window is exercised with ``today`` overrides, so the same saved documents give an ending series.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from advisory_runbook.events import AdvisoryUpdate, EndingSeries, NewCve, NewRelease, SeriesStatus
from advisory_runbook.models import Advisory, Product, Severity
from advisory_runbook.run import run_release
from advisory_runbook.runbook.header import (
    DISCLAIMER_EN,
    DISCLAIMER_JA,
    ENDING_WARNING_EN,
    ENDING_WARNING_JA,
    build_header,
)
from advisory_runbook.sources import apache, nginx
from advisory_runbook.sources import node as node_source
from tests.factories import advisory, release
from tests.replay_client import ReplayClient

FIXTURES = Path(__file__).parent / "fixtures"
NOW = datetime(2026, 11, 27, 1, 30, tzinfo=UTC)
TODAY = date(2026, 11, 27)

# The wording of the specification, spelled out once more here on purpose: a typo in the
# constant must not be able to hide behind the constant itself.
SPEC_DISCLAIMER = (
    "この手順書は公式アドバイザリをもとに自動生成した判断の補助です。"
    "正確さは保証しません。"
    "最終的な判断は、根拠のリンク先の原文を確認したうえで行ってください。"
)
SPEC_ENDING = (
    "この系列のサポート終了まで残り{days}日。"
    "修正版への更新とあわせて、新しい系列への移行を検討してください"
)

# Words that would amount to judging urgency or priority (the specification forbids it).
URGENCY_WORDS = ("緊急", "優先", "urgent", "priority", "immediately", "至急")


# ---------------------------------------------------------------------------
# real events (saved documents, no network)
# ---------------------------------------------------------------------------


def _is(url: str) -> Callable[[str], bool]:
    return lambda u: u == url


def _client() -> ReplayClient:
    c = ReplayClient()
    ng, node = (FIXTURES / d for d in ("nginx", "node"))
    ap, php, schedule = (FIXTURES / "synthetic" / d for d in ("apache", "php", "node"))
    c.serve(lambda u: u == nginx.ADVISORIES_URL, (ng / "security_advisories.xml").read_bytes())
    c.serve(
        lambda u: u == nginx.CHANGES_URL.format(ref="master"),
        (ng / "changes_master.xml").read_bytes(),
    )
    c.serve(
        lambda u: u == nginx.CHANGES_URL.format(ref="stable-1.30"),
        (ng / "changes_stable-1.30.xml").read_bytes(),
    )
    listing = json.loads((ap / "git_tree_json_dir.json").read_bytes())
    c.serve(lambda u: u == apache.LISTING_URL, json.dumps(listing).encode())
    for entry in listing["tree"]:
        name = entry["path"]
        c.serve(_is(apache.RAW_URL.format(name=name)), (ap / "cve_json" / name).read_bytes())
    c.serve(lambda u: "branches.php" in u, (php / "php_branches.json").read_bytes())
    c.serve(lambda u: "releases/index.php" in u, (php / "php_releases_v8_all.json").read_bytes())
    c.serve(
        lambda u: u.startswith("https://api.github.com/"),
        (php / "ghsa_php_src_p1.json").read_bytes(),
    )
    c.serve(lambda u: u == node_source.VULN_URL, (node / "vuln_core_index.json").read_bytes())
    c.serve(lambda u: u == node_source.SCHEDULE_URL, (schedule / "schedule.json").read_bytes())
    return c


def _real(
    product: Product, version: str, today: date = TODAY, now: datetime = NOW
) -> tuple[NewRelease, tuple[EndingSeries, ...]]:
    report = run_release(product, version, client=_client(), now=now, today=today)
    assert report.exit_code == 0
    assert len(report.events) == 1
    event = report.events[0]
    assert isinstance(event, NewRelease)
    return event, report.ending_series


REAL = [
    (Product.NGINX, "1.30.8", "nginx"),
    (Product.APACHE, "2.4.71", "Apache httpd"),
    (Product.PHP, "8.4.28", "PHP"),
    (Product.NODE, "22.23.4", "Node.js"),
]


@pytest.mark.parametrize("lang", ["ja", "en"])
@pytest.mark.parametrize(("product", "version", "name"), REAL)
def test_every_product_gets_its_facts_from_the_collected_data(
    product: Product, version: str, name: str, lang: str
) -> None:
    event, ending = _real(product, version)
    out = build_header(event, ending, lang)  # type: ignore[arg-type]

    assert out.startswith("## 0. ")
    assert out.endswith("\n") and not out.endswith("\n\n")
    assert (SPEC_DISCLAIMER if lang == "ja" else DISCLAIMER_EN) in out
    assert name in out
    assert f"`{version}`" in out
    assert event.release.released_on is None or event.release.released_on.isoformat() in out
    for adv in event.advisories:
        assert adv.advisory_id in out
        for cve in adv.cve_ids:
            assert cve in out
        for v in adv.affected_versions:
            assert v in out
        for v in adv.fixed_versions:
            assert v in out
        if adv.severity is not None:
            assert adv.severity.value in out
    lowered = out.lower()
    assert not any(w in lowered for w in URGENCY_WORDS)


def test_the_disclaimer_is_the_specification_word_for_word_and_comes_first() -> None:
    assert DISCLAIMER_JA == SPEC_DISCLAIMER
    event, ending = _real(Product.APACHE, "2.4.71")
    lines = build_header(event, ending, "ja").splitlines()
    # the first thing after the heading is the disclaimer, as one unbroken sentence
    assert lines[0] == "## 0. 冒頭"
    assert lines[2] == f"> {SPEC_DISCLAIMER}"


def test_english_text_is_a_complete_translation_with_no_japanese_in_it() -> None:
    for product, version, _ in REAL:
        event, ending = _real(product, version)
        out = build_header(event, ending, "en")
        assert not re.search(r"[぀-ヿ一-鿿]", out), product


def test_severity_is_the_sources_own_word_and_nginx_has_none() -> None:
    ev, ending = _real(Product.APACHE, "2.4.71")
    out = build_header(ev, ending, "ja")
    assert {a.severity for a in ev.advisories} == {
        Severity.IMPORTANT,
        Severity.LOW,
        Severity.CRITICAL,
    }
    for word in ("important", "low", "critical"):
        assert f"| {word} |" in out

    ng, ending = _real(Product.NGINX, "1.30.8")
    assert all(a.severity is None for a in ng.advisories)
    out = build_header(ng, ending, "ja")
    assert "不明(取得元が示していない)" in out
    assert "不明(取得元が示していない)" not in build_header(ev, ending, "ja")


# ---------------------------------------------------------------------------
# the end-of-support warning
# ---------------------------------------------------------------------------


def test_the_warning_uses_the_specification_sentence_with_the_days_left() -> None:
    event, ending = _real(Product.PHP, "8.2.36")  # 8.2 ends 2026-12-31: 34 days from TODAY
    assert event.series.days_until_end == 34 and event.series.ending_soon
    ja = build_header(event, ending, "ja")
    assert SPEC_ENDING.format(days=34) in ja
    assert ENDING_WARNING_JA.format(days=34) in ja
    assert "**PHP `8.2`**(終了日 2026-12-31)" in ja
    en = build_header(event, ending, "en")
    assert ENDING_WARNING_EN.format(days=34) in en
    assert "ends on 2026-12-31" in en


def test_no_warning_for_a_series_that_is_not_near_its_end() -> None:
    # 8.4 is supported until 2028; 8.2 is near its end, but this release is not 8.2's
    event, ending = _real(Product.PHP, "8.4.28")
    assert [e.series for e in ending] == ["8.2"]
    out = build_header(event, ending, "ja")
    assert "サポート終了まで残り" not in out
    assert "サポート終了が近い系列" not in out


def test_node_warns_only_from_ninety_days_before_the_end() -> None:
    far, ending = _real(Product.NODE, "22.23.4", today=date(2026, 11, 27))  # 154 days left
    assert "サポート終了まで残り" not in build_header(far, ending, "ja")
    near, ending = _real(Product.NODE, "22.23.4", today=date(2027, 2, 15))  # 74 days left
    out = build_header(near, ending, "ja")
    assert SPEC_ENDING.format(days=74) in out
    assert "**Node.js `22`**(終了日 2027-04-30)" in out


def _status(series: str, **kw: object) -> SeriesStatus:
    base: dict[str, object] = {
        "series": series,
        "support": "supported",
        "ends_on": None,
        "days_until_end": None,
        "ending_soon": False,
    }
    base.update(kw)
    return SeriesStatus(**base)  # type: ignore[arg-type]


def _php_event(status: SeriesStatus) -> NewRelease:
    a = advisory("GHSA-aaaa-bbbb-cccc", product=Product.PHP, cve_ids=("CVE-2026-100001",))
    return NewRelease(
        product=Product.PHP,
        release=release("8.2.36", product=Product.PHP, advisories=(a,)),
        advisories=(a,),
        series=status,
    )


@pytest.mark.parametrize(
    ("days", "warned"), [(0, True), (1, True), (89, True), (90, True), (91, False)]
)
def test_the_window_edges(days: int, warned: bool) -> None:
    ends = date(2026, 12, 31)
    status = _status("8.2", ends_on=ends, days_until_end=days, ending_soon=0 <= days <= 90)
    out = build_header(_php_event(status), (), "ja")
    assert (SPEC_ENDING.format(days=days) in out) is warned


def test_a_series_the_report_lists_is_warned_even_if_the_event_status_does_not_say_so() -> None:
    status = _status("8.2", ends_on=date(2026, 12, 31), days_until_end=34, ending_soon=False)
    listed = (
        EndingSeries(
            product=Product.PHP, series="8.2", ends_on=date(2026, 12, 31), days_until_end=34
        ),
    )
    assert SPEC_ENDING.format(days=34) in build_header(_php_event(status), listed, "ja")
    assert "サポート終了まで残り" not in build_header(_php_event(status), (), "ja")
    # a listed series of another product, or another series, does not count
    other = (
        EndingSeries(
            product=Product.NODE, series="8.2", ends_on=date(2026, 12, 31), days_until_end=34
        ),
        EndingSeries(
            product=Product.PHP, series="8.3", ends_on=date(2026, 12, 31), days_until_end=34
        ),
    )
    assert "サポート終了まで残り" not in build_header(_php_event(status), other, "ja")


def test_nginx_and_apache_never_warn_because_they_publish_no_end_date() -> None:
    for product, version in ((Product.NGINX, "1.30.8"), (Product.APACHE, "2.4.71")):
        event, ending = _real(product, version)
        assert ending == ()
        out = build_header(event, ending, "ja")
        assert "サポート終了まで残り" not in out
        assert "サポート終了日は公表なし" in out


# ---------------------------------------------------------------------------
# nginx: "fixes only in these 2 series"
# ---------------------------------------------------------------------------


def test_nginx_lists_the_two_series_from_the_fixed_versions() -> None:
    event, ending = _real(Product.NGINX, "1.30.8")
    assert event.advisories[0].fixed_versions == ("1.31.10", "1.30.8")
    ja = build_header(event, ending, "ja")
    assert "修正が出ているのはこの2系列のみ: `1.30`、`1.31`" in ja
    en = build_header(event, ending, "en")
    assert "fixes were released for these 2 series only: `1.30`, `1.31`" in en


def test_the_nginx_section_is_for_nginx_only() -> None:
    for product, version, _ in REAL[1:]:
        event, ending = _real(product, version)
        assert "修正が出ている系列(nginx)" not in build_header(event, ending, "ja")


def _nginx_event(*fixed_sets: tuple[str, ...], no_fix: bool = False) -> NewRelease:
    advs = tuple(
        advisory(
            f"CVE-2026-20000{i}",
            product=Product.NGINX,
            fixed=fixed,
            severity=None,
            no_fix_stated=no_fix and not fixed,
            reasons=() if fixed or no_fix else ("no fixed version could be read",),
        )
        for i, fixed in enumerate(fixed_sets)
    )
    return NewRelease(
        product=Product.NGINX,
        release=release("1.30.8", product=Product.NGINX, advisories=advs),
        advisories=advs,
        series=_status("1.30"),
    )


def test_nginx_does_not_fake_the_number_two() -> None:
    one = build_header(_nginx_event(("1.30.8",)), (), "ja")
    assert (
        "修正が出ているのは次の1系列のみ(2系列とは限らない。取得元のデータのとおり): `1.30`" in one
    )
    assert "この2系列のみ" not in one

    three = build_header(_nginx_event(("1.31.10", "1.30.8", "1.28.5")), (), "ja")
    assert "次の3系列のみ" in three
    assert "`1.28`、`1.30`、`1.31`" in three  # numeric order, not text order

    ten_after_nine = build_header(_nginx_event(("1.9.1", "1.10.3")), (), "ja")
    assert "`1.9`、`1.10`" in ten_after_nine

    two = build_header(_nginx_event(("1.31.10",), ("1.30.8",)), (), "ja")  # union over CVEs
    assert "この2系列のみ: `1.30`、`1.31`" in two


def test_nginx_with_no_readable_fix_says_so() -> None:
    stated = build_header(_nginx_event((), no_fix=True), (), "ja")
    assert "読み取れなかった(要確認)" in stated
    assert "修正版なし(取得元が明記)" in stated
    assert "完全でない可能性" not in stated

    unread = build_header(_nginx_event(("1.30.8",), ()), (), "ja")
    assert "完全でない可能性がある(要確認)" in unread
    assert "要確認(修正版を取得元から読み取れなかった)" in unread
    assert "Some CVE has no readable fixed version" in build_header(
        _nginx_event(("1.30.8",), ()), (), "en"
    )


# ---------------------------------------------------------------------------
# missing values are said, never blanked or guessed
# ---------------------------------------------------------------------------


def test_missing_values_are_written_as_unknown() -> None:
    a = advisory(
        "node-vuln-999",
        product=Product.NODE,
        cve_ids=(),
        severity=None,
        fixed=(),
        reasons=("no CVE number yet", "no fixed version could be read"),
    )
    rel = release(
        "22.1.0",
        product=Product.NODE,
        advisories=(a,),
        released_on=None,
        reasons=("date unknown",),
    )
    event = NewRelease(
        product=Product.NODE,
        release=rel,
        advisories=(a,),
        series=_status("22", support="unknown"),
        review_note="look closer",
    )
    ja = build_header(event, (), "ja")
    assert "公開日: 不明(取得元に日付がない)" in ja
    assert "CVE 未割当(要確認)" in ja
    assert "不明(取得元が示していない)" in ja
    assert "要確認(修正版を取得元から読み取れなかった)" in ja
    assert "サポート期間は不明(取得元のサポート表に行がない)" in ja
    # what the collection step flagged is carried over
    assert "### 要確認の事項" in ja
    for text in ("look closer", "date unknown", "no CVE number yet", "no fixed version"):
        assert text in ja
    en = build_header(event, (), "en")
    assert "Release date: unknown" in en
    assert "no CVE assigned (to be verified)" in en
    assert "### Items to verify" in en
    # an empty cell never appears
    assert "|  |" not in ja and "| |" not in ja


def test_a_clean_event_has_no_items_to_verify_section() -> None:
    event, ending = _real(Product.APACHE, "2.4.71")
    assert not event.review_note
    assert "要確認の事項" not in build_header(event, ending, "ja")


def test_a_new_cve_names_the_releases_it_was_attached_to() -> None:
    a = advisory("CVE-2026-300001", product=Product.APACHE, fixed=("2.4.71",))
    ev = NewCve(
        product=Product.APACHE,
        advisory=a,
        release_versions=("2.4.71", "2.4.70"),
        series=(_status("2.4"),),
    )
    out = build_header(ev, (), "ja")
    assert "CVE が後から付いた既存のリリース: `2.4.71`, `2.4.70`" in out
    assert "CVE-2026-300001" in out
    assert "公開日" not in out

    unknown = NewCve(
        product=Product.APACHE,
        advisory=advisory(
            "CVE-2026-300002",
            product=Product.APACHE,
            fixed=(),
            reasons=("the timeline text names no version",),
        ),
        release_versions=(),
        series=(),
        review_note="no fixed version could be read",
    )
    out = build_header(unknown, (), "ja")
    assert "不明(結び付くリリースを取得元から読み取れなかった)" in out
    assert "系列: 要確認(修正版を取得元から読み取れなかった)" in out
    assert "the timeline text names no version" in out


def test_support_states_are_stated_for_a_named_release() -> None:
    cases = {
        "ended": "サポート終了済み(終了日 2024-11-26)",
        "not_started": "サポート開始前",
    }
    for support, text in cases.items():
        status = _status("8.1", support=support, ends_on=date(2024, 11, 26))
        out = build_header(_php_event(status), (), "ja")
        assert text in out
        assert "サポート終了まで残り" not in out  # no 90-day sentence for these


# ---------------------------------------------------------------------------
# Markdown safety: the source's text stays inside its cell
# ---------------------------------------------------------------------------


def _table_rows(out: str) -> list[str]:
    return [line for line in out.splitlines() if line.startswith("|")]


def test_pipes_and_backticks_in_source_text_do_not_break_the_table() -> None:
    a = advisory(
        "GHSA-pipe-test",
        product=Product.NODE,
        cve_ids=("CVE-2026-400001",),
        affected=("22.x || 24.x", "a `b` c", "``", "<script>alert(1)</script>"),
        fixed=("22.23.4",),
    )
    event = NewRelease(
        product=Product.NODE,
        release=release("22.23.4", product=Product.NODE, advisories=(a,)),
        advisories=(a,),
        series=_status("22"),
    )
    rows = _table_rows(build_header(event, (), "ja"))
    assert len(rows) == 3  # header, separator, one advisory
    for row in rows:
        assert len(re.findall(r"(?<!\\)\|", row)) == 6  # five cells -> six unescaped pipes
    body = rows[2]
    assert r"22.x \|\| 24.x" in body
    assert "``a `b` c``" in body  # a longer fence keeps the inner backticks literal
    assert "`<script>alert(1)</script>`" in body  # inside a code span: shown, not rendered


def test_a_reason_text_is_escaped_in_a_list_item() -> None:
    a = advisory(
        "CVE-2026-500001",
        product=Product.APACHE,
        reasons=("see [link](http://x.invalid) <b>bold</b>\n and `code`",),
    )
    ev = NewCve(
        product=Product.APACHE, advisory=a, release_versions=("2.4.71",), series=(_status("2.4"),)
    )
    out = build_header(ev, (), "ja")
    assert r"see \[link\](http://x.invalid) \<b\>bold\</b\> and \`code\`" in out


# ---------------------------------------------------------------------------
# same input -> same text; unknown language
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(("product", "version", "_name"), REAL)
def test_the_same_input_gives_the_same_text(product: Product, version: str, _name: str) -> None:
    first, ending = _real(product, version, now=NOW)
    again, ending_again = _real(product, version, now=datetime(2026, 12, 1, 9, 0, tzinfo=UTC))
    assert first.release.retrieved_at != again.release.retrieved_at  # the run's time differs
    for lang in ("ja", "en"):
        a = build_header(first, ending, lang)
        assert a == build_header(first, ending, lang)
        assert a == build_header(again, ending_again, lang)


def test_the_text_holds_no_time_of_the_run() -> None:
    event, ending = _real(Product.PHP, "8.2.36")
    out = build_header(event, ending, "ja")
    assert not re.search(r"\d{2}:\d{2}", out)
    assert event.release.retrieved_at.isoformat() not in out


def test_an_unknown_language_is_an_error_not_a_silent_fallback() -> None:
    event, ending = _real(Product.APACHE, "2.4.71")
    with pytest.raises(ValueError, match="unsupported language"):
        build_header(event, ending, "fr")  # type: ignore[arg-type]


def test_an_advisory_update_is_refused_not_passed_off_as_a_runbook() -> None:
    a = advisory("CVE-2026-600001", product=Product.APACHE)
    update = AdvisoryUpdate(
        product=Product.APACHE,
        advisory=a,
        changes=(),
        release_versions=("2.4.71",),
        series=(_status("2.4"),),
    )
    with pytest.raises(TypeError, match="new_release or new_cve"):
        build_header(update, (), "ja")  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# The CVE table: the advisory ID column is left out only when every row repeats its CVE
# ---------------------------------------------------------------------------


def _cve_event(*advisories: Advisory) -> NewRelease:
    return NewRelease(
        product=Product.NODE,
        release=release("22.23.4", product=Product.NODE, advisories=advisories),
        advisories=advisories,
        series=_status("22"),
    )


def test_the_advisory_id_column_is_left_out_when_every_row_repeats_its_cve() -> None:
    a = advisory(
        "CVE-2026-600001",
        product=Product.NODE,
        cve_ids=("CVE-2026-600001",),
        affected=("22.x",),
        fixed=("22.23.4",),
    )
    b = advisory(
        "CVE-2026-600002",
        product=Product.NODE,
        cve_ids=("CVE-2026-600002",),
        affected=("22.x",),
        fixed=("22.23.4",),
    )
    rows = _table_rows(build_header(_cve_event(a, b), (), "ja"))
    assert len(rows) == 4  # header, separator, two advisories
    assert "アドバイザリ ID" not in rows[0]
    assert rows[0] == "| CVE | 深刻度 | 影響バージョン | 修正バージョン |"
    for row in rows:
        assert len(re.findall(r"(?<!\\)\|", row)) == 5  # four cells -> five unescaped pipes
    assert rows[3].startswith("| CVE-2026-600002 |")


def test_one_differing_row_keeps_both_columns_in_every_row() -> None:
    same = advisory(
        "CVE-2026-600003",
        product=Product.NODE,
        cve_ids=("CVE-2026-600003",),
        affected=("22.x",),
        fixed=("22.23.4",),
    )
    other = advisory(
        "GHSA-diff-600004",
        product=Product.NODE,
        cve_ids=("CVE-2026-600004",),
        affected=("22.x",),
        fixed=("22.23.4",),
    )
    rows = _table_rows(build_header(_cve_event(same, other), (), "ja"))
    assert rows[0].startswith("| アドバイザリ ID | CVE |")
    for row in rows:
        assert len(re.findall(r"(?<!\\)\|", row)) == 6  # five cells -> six unescaped pipes
    assert "`GHSA-diff-600004`" in rows[3]


def test_a_row_with_no_cve_keeps_both_columns() -> None:
    no_cve = advisory(
        "GHSA-none-600005",
        product=Product.NODE,
        cve_ids=(),
        reasons=("CVE 番号が無い",),
        affected=("22.x",),
        fixed=("22.23.4",),
    )
    rows = _table_rows(build_header(_cve_event(no_cve), (), "ja"))
    assert rows[0].startswith("| アドバイザリ ID | CVE |")


def test_the_english_table_follows_the_same_rule() -> None:
    same = advisory(
        "CVE-2026-600006",
        product=Product.NODE,
        cve_ids=("CVE-2026-600006",),
        affected=("22.x",),
        fixed=("22.23.4",),
    )
    rows = _table_rows(build_header(_cve_event(same), (), "en"))
    assert rows[0] == "| CVE | Severity | Affected versions | Fixed versions |"
    other = advisory(
        "GHSA-diff-600007",
        product=Product.NODE,
        cve_ids=("CVE-2026-600007",),
        affected=("22.x",),
        fixed=("22.23.4",),
    )
    rows = _table_rows(build_header(_cve_event(same, other), (), "en"))
    assert rows[0].startswith("| Advisory ID | CVE |")
