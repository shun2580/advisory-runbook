"""The words of an issue that the script writes: its title, its labels, the line that says the
text goes on in the comments, and the note on a replaced issue. See ``docs/issue.md``.

Nothing here says how urgent anything is: a title names the product, the version or advisory and
the number of CVEs, nothing more.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final, Literal

from advisory_runbook.events import AdvisoryUpdate, NewCve, NewRelease
from advisory_runbook.runbook.header import PRODUCT_NAMES

Lang = Literal["ja", "en"]

LABEL_BASE: Final = "advisory-runbook"
LABEL_NEEDS_REVIEW: Final = "needs-review"
LABEL_UNVERIFIED: Final = "unverified-command"
LABEL_UPDATE: Final = "advisory-update"
TITLE_PREFIX: Final = "[advisory-runbook]"

#: A title longer than this is cut (GitHub's own limit is 256 characters).
MAX_TITLE_CHARS: Final = 200


@dataclass(frozen=True)
class _Words:
    release: str  # {product} {version} {cves}
    new_cve: str  # {product} {advisory} {cves}
    update: str  # {product} {advisory}
    cves_n: str  # {n}
    cves_one: str
    cves_none: str
    continues: str
    superseded: str
    replaced_by: str  # {url}


_JA = _Words(
    release="{product} {version} セキュリティリリース({cves})",
    new_cve="{product} 既存リリースに付いた新しい CVE: {advisory}({cves})",
    update="{product} アドバイザリ {advisory} の更新",
    cves_n="CVE {n} 件",
    cves_one="CVE 1 件",
    cves_none="CVE 番号なし",
    continues="続きはコメントにあります。",
    superseded=(
        "この Issue は、続きのコメントが揃っていなかったため、新しい Issue に置き換えました。"
        "読むのは新しい Issue です。"
    ),
    replaced_by="この Issue は新しい Issue に置き換えました。読むのは新しい Issue です: {url}",
)

_EN = _Words(
    release="{product} {version} security release ({cves})",
    new_cve="{product} new CVE on an existing release: {advisory} ({cves})",
    update="{product} advisory {advisory} updated",
    cves_n="{n} CVEs",
    cves_one="1 CVE",
    cves_none="no CVE id",
    continues="The rest continues in the comments below.",
    superseded=(
        "This issue was replaced by a new one because its continuation comments were"
        " incomplete. Read the new issue."
    ),
    replaced_by="This issue was replaced by a new one. Read the new issue: {url}",
)

_WORDS: Final[dict[str, _Words]] = {"ja": _JA, "en": _EN}


def words(lang: Lang) -> _Words:
    return _WORDS[lang]


def cve_count(event: NewRelease | NewCve) -> int:
    advisories = event.advisories if isinstance(event, NewRelease) else (event.advisory,)
    return len({c for a in advisories for c in a.cve_ids})


def _one_line(text: str) -> str:
    return " ".join(text.split())


def issue_title(event: NewRelease | NewCve | AdvisoryUpdate, lang: Lang) -> str:
    """The issue title for ``event`` in ``lang`` (one line, at most ``MAX_TITLE_CHARS``).

    Public: a notice about the issue uses the same text as its title."""
    w = _WORDS[lang]
    product = PRODUCT_NAMES[event.product]
    if isinstance(event, AdvisoryUpdate):
        text = w.update.format(product=product, advisory=_one_line(event.advisory.advisory_id))
    else:
        n = cve_count(event)
        cves = w.cves_none if n == 0 else w.cves_one if n == 1 else w.cves_n.format(n=n)
        if isinstance(event, NewRelease):
            text = w.release.format(product=product, version=event.release.version, cves=cves)
        else:
            text = w.new_cve.format(
                product=product, advisory=_one_line(event.advisory.advisory_id), cves=cves
            )
    title = f"{TITLE_PREFIX} {text}"
    if len(title) > MAX_TITLE_CHARS:
        title = title[: MAX_TITLE_CHARS - 1] + "…"
    return title


def labels_of(
    event: NewRelease | NewCve | AdvisoryUpdate, *, needs_review: bool, unverified_commands: int
) -> list[str]:
    """The labels of a new issue: always ``advisory-runbook`` and ``product:<product>``;
    ``needs-review`` and ``unverified-command`` from the two facts the runbook was built with;
    ``advisory-update`` for the issue of an update alone."""
    labels = [LABEL_BASE, f"product:{event.product.value}"]
    if needs_review:
        labels.append(LABEL_NEEDS_REVIEW)
    if unverified_commands > 0:
        labels.append(LABEL_UNVERIFIED)
    if isinstance(event, AdvisoryUpdate):
        labels.append(LABEL_UPDATE)
    return labels
