"""Section 0 of the runbook ("Overview"), built from the collected data alone.

Nothing here comes from the language model. The input is one event of the run report (a
``new_release`` or a ``new_cve``), the report's ``ending_series`` and a language; the output is
a Markdown string. The same input gives the same string: no time, no random value is read, and
the only date shown is a date the report already carries.

What the section holds (see ``docs/runbook-markdown.md`` for the field-by-field source):

* the fixed disclaimer;
* the target release and the CVE table (severity, affected versions, fixed versions);
* the "items to verify" the collection step raised;
* a warning for a series near the end of its support;
* for nginx, which series got a fix.

It never states an urgency or a priority: judging is left to the reader.
A value the data does not give is written as "unknown" / "to be verified"; it is never left
empty and never guessed.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Final, Literal

from advisory_runbook.events import EndingSeries, NewCve, NewRelease, SeriesStatus
from advisory_runbook.models import Advisory, Product, series_of

Lang = Literal["ja", "en"]

#: The fixed disclaimer, word for word as the specification gives it.
DISCLAIMER_JA: Final = (
    "この手順書は公式アドバイザリをもとに自動生成した判断の補助です。"
    "正確さは保証しません。"
    "最終的な判断は、根拠のリンク先の原文を確認したうえで行ってください。"
)
#: English rendering of the disclaimer (the specification has none): same meaning, nothing added.
DISCLAIMER_EN: Final = (
    "This runbook is an aid to judgment, generated automatically from the official advisories. "
    "Its accuracy is not guaranteed. "
    "Make the final judgment only after reading the original text at the linked sources."
)

#: The end-of-support warning, as the specification gives it (``{days}`` = days left).
ENDING_WARNING_JA: Final = (
    "この系列のサポート終了まで残り{days}日。"
    "修正版への更新とあわせて、新しい系列への移行を検討してください"
)
ENDING_WARNING_EN: Final = (
    "This series reaches the end of its support in {days} days. "
    "Along with updating to the fixed version, consider moving to a newer series"
)

PRODUCT_NAMES: Final[dict[Product, str]] = {
    Product.NGINX: "nginx",
    Product.APACHE: "Apache httpd",
    Product.PHP: "PHP",
    Product.NODE: "Node.js",
}


@dataclass(frozen=True)
class _Words:
    """Every sentence of the section in one language."""

    disclaimer: str
    ending_warning: str
    h_section: str
    h_target: str
    h_cves: str
    h_review: str
    h_ending: str
    h_nginx: str
    product: str
    release: str
    release_for_cve: str  # "the existing releases the CVE was attached to later"
    released_on: str
    series: str
    no_date: str
    no_release_versions: str
    no_series_fixed: str
    support_until: str
    support_no_end_date: str
    support_unknown: str
    support_ended: str
    support_not_started: str
    col_advisory: str
    col_cve: str
    col_severity: str
    col_affected: str
    col_fixed: str
    cve_unassigned: str
    severity_unknown: str
    fixed_none_stated: str
    fixed_unreadable: str
    ending_line: str  # {product} {series} {ends_on} {sentence}
    nginx_two: str
    nginx_n: str
    nginx_none: str
    nginx_incomplete: str
    list_sep: str


_JA = _Words(
    disclaimer=DISCLAIMER_JA,
    ending_warning=ENDING_WARNING_JA,
    h_section="## 0. 冒頭",
    h_target="### 対象のリリース",
    h_cves="### CVE の一覧",
    h_review="### 要確認の事項",
    h_ending="### サポート終了が近い系列",
    h_nginx="### 修正が出ている系列(nginx)",
    product="製品",
    release="リリース",
    release_for_cve="CVE が後から付いた既存のリリース",
    released_on="公開日",
    series="系列",
    no_date="不明(取得元に日付がない)",
    no_release_versions="不明(結び付くリリースを取得元から読み取れなかった)",
    no_series_fixed="要確認(修正版を取得元から読み取れなかった)",
    support_until="サポート終了日 {ends_on}",
    support_no_end_date="サポート終了日は公表なし",
    support_unknown="サポート期間は不明(取得元のサポート表に行がない)",
    support_ended="サポート終了済み(終了日 {ends_on})",
    support_not_started="サポート開始前",
    col_advisory="アドバイザリ ID",
    col_cve="CVE",
    col_severity="深刻度",
    col_affected="影響バージョン",
    col_fixed="修正バージョン",
    cve_unassigned="CVE 未割当(要確認)",
    severity_unknown="不明(取得元が示していない)",
    fixed_none_stated="修正版なし(取得元が明記)",
    fixed_unreadable="要確認(修正版を取得元から読み取れなかった)",
    ending_line="- **{product} {series}**(終了日 {ends_on}): {sentence}",
    nginx_two="この一覧の CVE について、修正が出ているのはこの2系列のみ: {series}",
    nginx_n=(
        "この一覧の CVE について、修正が出ているのは次の{n}系列のみ"
        "(2系列とは限らない。取得元のデータのとおり): {series}"
    ),
    nginx_none="修正が出ている系列は、取得元のデータから読み取れなかった(要確認)",
    nginx_incomplete=(
        "修正版を読み取れなかった CVE があるため、この系列の一覧は完全でない可能性がある(要確認)"
    ),
    list_sep="、",
)

_EN = _Words(
    disclaimer=DISCLAIMER_EN,
    ending_warning=ENDING_WARNING_EN,
    h_section="## 0. Overview",
    h_target="### Target release",
    h_cves="### CVEs",
    h_review="### Items to verify",
    h_ending="### Series near the end of support",
    h_nginx="### Series with a fix (nginx)",
    product="Product",
    release="Release",
    release_for_cve="Existing releases the CVE was attached to later",
    released_on="Release date",
    series="Series",
    no_date="unknown (the source gives no date)",
    no_release_versions="unknown (the linked releases could not be read from the source)",
    no_series_fixed="to be verified (no fixed version could be read from the source)",
    support_until="support ends on {ends_on}",
    support_no_end_date="no end-of-support date is published",
    support_unknown="support period unknown (no row in the source's support table)",
    support_ended="support has ended (on {ends_on})",
    support_not_started="support has not started",
    col_advisory="Advisory ID",
    col_cve="CVE",
    col_severity="Severity",
    col_affected="Affected versions",
    col_fixed="Fixed versions",
    cve_unassigned="no CVE assigned (to be verified)",
    severity_unknown="unknown (the source does not give one)",
    fixed_none_stated="no fix (stated by the source)",
    fixed_unreadable="to be verified (no fixed version could be read from the source)",
    ending_line="- **{product} {series}** (ends on {ends_on}): {sentence}",
    nginx_two="For the CVEs listed above, fixes were released for these 2 series only: {series}",
    nginx_n=(
        "For the CVEs listed above, fixes were released for these {n} series only"
        " (not necessarily 2; as the source's data shows): {series}"
    ),
    nginx_none="The series with a fix could not be read from the source's data (to be verified)",
    nginx_incomplete=(
        "Some CVE has no readable fixed version, so this list of series may be incomplete"
        " (to be verified)"
    ),
    list_sep=", ",
)

_WORDS: Final[dict[str, _Words]] = {"ja": _JA, "en": _EN}


# ---------------------------------------------------------------------------
# Markdown helpers: external text is data, so it is escaped / put in a code span
# ---------------------------------------------------------------------------

_ESCAPE_RE = re.compile(r"([\\`*_\[\]<>|&])")


def _inline(text: str) -> str:
    """Text for a sentence or a list item: whitespace collapsed, Markdown specials escaped."""
    return _ESCAPE_RE.sub(r"\\\1", " ".join(text.split()))


def _code(text: str) -> str:
    """A code span that holds ``text`` literally, whatever backticks it contains."""
    body = " ".join(text.split())
    longest = max((len(run) for run in re.findall(r"`+", body)), default=0)
    fence = "`" * (longest + 1)
    pad = " " if body.startswith("`") or body.endswith("`") else ""
    return f"{fence}{pad}{body}{pad}{fence}"


def _cell(text: str) -> str:
    return text.replace("|", "\\|")


def _row(cells: Iterable[str]) -> str:
    return "| " + " | ".join(_cell(c) for c in cells) + " |"


def _series_key(name: str) -> tuple[int, ...]:
    return tuple(int(p) for p in name.split("."))


# ---------------------------------------------------------------------------
# parts of the section
# ---------------------------------------------------------------------------


def _support_text(s: SeriesStatus, w: _Words) -> str:
    ends = s.ends_on.isoformat() if s.ends_on is not None else ""
    if s.support == "ended":
        return w.support_ended.format(ends_on=ends or "?")
    if s.support == "not_started":
        return w.support_not_started
    if s.support == "unknown":
        return w.support_unknown
    if s.ends_on is None:
        return w.support_no_end_date
    return w.support_until.format(ends_on=ends)


def _target_lines(event: NewRelease | NewCve, w: _Words) -> list[str]:
    lines = [f"- {w.product}: {PRODUCT_NAMES[event.product]}"]
    if isinstance(event, NewRelease):
        rel = event.release
        lines.append(f"- {w.release}: {_code(rel.version)}")
        when = rel.released_on.isoformat() if rel.released_on is not None else w.no_date
        lines.append(f"- {w.released_on}: {when}")
        statuses: Sequence[SeriesStatus] = (event.series,)
    else:
        versions = ", ".join(_code(v) for v in event.release_versions)
        lines.append(f"- {w.release_for_cve}: {versions or w.no_release_versions}")
        statuses = event.series
    if statuses:
        for s in statuses:
            lines.append(f"- {w.series} {_code(s.series)}: {_support_text(s, w)}")
    else:
        lines.append(f"- {w.series}: {w.no_series_fixed}")
    return lines


def _advisories(event: NewRelease | NewCve) -> tuple[Advisory, ...]:
    return event.advisories if isinstance(event, NewRelease) else (event.advisory,)


def _fixed_cell(a: Advisory, w: _Words) -> str:
    if a.fixed_versions:
        return "<br>".join(_code(v) for v in a.fixed_versions)
    return w.fixed_none_stated if a.no_fix_stated else w.fixed_unreadable


def _cve_table(advisories: Sequence[Advisory], w: _Words) -> list[str]:
    lines = [
        _row([w.col_advisory, w.col_cve, w.col_severity, w.col_affected, w.col_fixed]),
        _row(["---"] * 5),
    ]
    for a in advisories:
        lines.append(
            _row(
                [
                    _code(a.advisory_id),
                    ", ".join(a.cve_ids) if a.cve_ids else w.cve_unassigned,
                    a.severity.value if a.severity is not None else w.severity_unknown,
                    "<br>".join(_code(v) for v in a.affected_versions),
                    _fixed_cell(a, w),
                ]
            )
        )
    return lines


def _review_lines(event: NewRelease | NewCve) -> list[str]:
    """What the collection step itself flagged, carried over word for word."""
    lines: list[str] = []
    if event.review_note:
        lines.append(f"- {_inline(event.review_note)}")
    if isinstance(event, NewRelease):
        lines.extend(f"- {_inline(r)}" for r in event.release.review_reasons)
    for a in _advisories(event):
        lines.extend(f"- {_code(a.advisory_id)}: {_inline(r)}" for r in a.review_reasons)
    return lines


def _event_series(event: NewRelease | NewCve) -> tuple[SeriesStatus, ...]:
    return (event.series,) if isinstance(event, NewRelease) else event.series


def _ending_lines(
    event: NewRelease | NewCve, ending_series: Sequence[EndingSeries], w: _Words
) -> list[str]:
    """A warning for each series the event concerns that is within the warning window.

    A series qualifies when the event's own status says ``ending_soon`` or the report's
    ``ending_series`` lists it for the same product; the days left come from the event's status
    when it has them.
    """
    listed = {(e.product, e.series): e for e in ending_series}
    found: dict[str, tuple[date | None, int]] = {}
    for s in _event_series(event):
        entry = listed.get((event.product, s.series))
        if not s.ending_soon and entry is None:
            continue
        days = s.days_until_end
        ends_on = s.ends_on
        if entry is not None:
            days = days if days is not None else entry.days_until_end
            ends_on = ends_on if ends_on is not None else entry.ends_on
        if days is None:  # an ending_soon status always carries days; nothing to say otherwise
            continue
        found[s.series] = (ends_on, days)
    lines: list[str] = []
    for name in sorted(found, key=_series_key):
        ends_on, days = found[name]
        lines.append(
            w.ending_line.format(
                product=PRODUCT_NAMES[event.product],
                series=_code(name),
                ends_on=ends_on.isoformat() if ends_on is not None else "?",
                sentence=w.ending_warning.format(days=days),
            )
        )
    return lines


def _nginx_lines(advisories: Sequence[Advisory], w: _Words) -> list[str]:
    names = {series_of(Product.NGINX, v) for a in advisories for v in a.fixed_versions}
    ordered = sorted(names, key=_series_key)
    listed = w.list_sep.join(_code(n) for n in ordered)
    if not ordered:
        lines = [w.nginx_none]
    elif len(ordered) == 2:
        lines = [w.nginx_two.format(series=listed)]
    else:
        lines = [w.nginx_n.format(n=len(ordered), series=listed)]
    if any(not a.fixed_versions and not a.no_fix_stated for a in advisories):
        lines.append(w.nginx_incomplete)
    return [f"- {line}" for line in lines]


# ---------------------------------------------------------------------------
# entry point
# ---------------------------------------------------------------------------


def build_header(
    event: NewRelease | NewCve,
    ending_series: Sequence[EndingSeries],
    lang: Lang = "ja",
) -> str:
    """Return section 0 of the runbook for ``event`` as Markdown (ends with a newline).

    ``ending_series`` is the report's list of supported series within the warning window.
    Raises ``ValueError`` for an unknown language and ``TypeError`` for any other kind of event
    (an ``advisory_update`` is not a runbook: it must not be passed off as one).
    """
    if not isinstance(event, NewRelease | NewCve):
        raise TypeError(f"a runbook overview needs new_release or new_cve, got {type(event)!r}")
    try:
        w = _WORDS[lang]
    except KeyError:
        raise ValueError(f"unsupported language: {lang!r} (expected 'ja' or 'en')") from None
    advisories = _advisories(event)

    blocks: list[list[str]] = [
        [w.h_section],
        [f"> {w.disclaimer}"],
        [w.h_target, "", *_target_lines(event, w)],
        [w.h_cves, "", *_cve_table(advisories, w)],
    ]
    review = _review_lines(event)
    if review:
        blocks.append([w.h_review, "", *review])
    ending = _ending_lines(event, ending_series, w)
    if ending:
        blocks.append([w.h_ending, "", *ending])
    if event.product is Product.NGINX:
        blocks.append([w.h_nginx, "", *_nginx_lines(advisories, w)])
    return "\n\n".join("\n".join(b) for b in blocks) + "\n"
