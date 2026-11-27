"""A short Markdown note of what changed in an advisory that was already recorded.

An ``advisory_update`` event is not a runbook (the specification posts it as a comment on the
existing issue). The note is built from the event alone -- the ``changes`` the collection step
found -- and never from the language model. The same event gives the same text.

It says *what* changed (field, old value, new value), not whether the change matters: judging is
left to the reader. A change of the official text is shown as the digests the record keeps (the
record holds no text, so the difference itself cannot be shown here).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

from advisory_runbook.events import AdvisoryUpdate, FieldChange
from advisory_runbook.runbook.header import DISCLAIMER_EN, DISCLAIMER_JA, PRODUCT_NAMES, Lang
from advisory_runbook.runbook.mdtext import code, inline


@dataclass(frozen=True)
class _Words:
    disclaimer: str
    h_section: str
    h_changes: str
    product: str
    advisory: str
    cves: str
    releases: str
    review: str
    none_value: str
    arrow: str  # {old} {new}
    no_cve_yet: str
    digest_note: str
    fields: dict[str, str]


_JA = _Words(
    disclaimer=DISCLAIMER_JA,
    h_section="## アドバイザリの更新",
    h_changes="### 変わった内容",
    product="製品",
    advisory="アドバイザリ",
    cves="CVE",
    releases="結び付くリリース",
    review="要確認",
    none_value="なし",
    arrow="{old} → {new}",
    no_cve_yet="CVE 未割当(要確認)",
    digest_note=(
        "公式の本文が変わりました。記録には本文でなく要約値(ダイジェスト)だけがあるため、"
        "差分の中身はここに出せません。根拠のリンク先の原文を確認してください。"
    ),
    fields={
        "severity": "深刻度",
        "cve_ids": "CVE",
        "affected_versions": "影響バージョン",
        "fixed_versions": "修正バージョン",
        "no_fix_stated": "修正版なしの明記",
        "title": "題",
        "workaround": "回避策(ダイジェスト)",
        "evidence_text": "公式の本文(ダイジェスト)",
        "evidence_urls": "根拠 URL",
        "review_reasons": "要確認の理由",
        "content_hash": "内容のハッシュ(どの欄が変わったかは特定できなかった)",
    },
)

_EN = _Words(
    disclaimer=DISCLAIMER_EN,
    h_section="## Advisory update",
    h_changes="### What changed",
    product="Product",
    advisory="Advisory",
    cves="CVE",
    releases="Linked releases",
    review="Needs review",
    none_value="none",
    arrow="{old} → {new}",
    no_cve_yet="no CVE assigned (to be verified)",
    digest_note=(
        "The official text changed. The record keeps only a digest of the text, not the text,"
        " so the difference itself cannot be shown here. Check the original at the linked sources."
    ),
    fields={
        "severity": "Severity",
        "cve_ids": "CVE",
        "affected_versions": "Affected versions",
        "fixed_versions": "Fixed versions",
        "no_fix_stated": "Stated no fix",
        "title": "Title",
        "workaround": "Workaround (digest)",
        "evidence_text": "Official text (digest)",
        "evidence_urls": "Source URLs",
        "review_reasons": "Reasons to review",
        "content_hash": "Content hash (the changed field could not be told)",
    },
)

_WORDS: Final[dict[str, _Words]] = {"ja": _JA, "en": _EN}

#: Fields whose value is a digest of a text: the note adds a sentence about them.
_DIGEST_FIELDS: Final = frozenset({"evidence_text", "workaround"})


def _value(value: str | None, w: _Words) -> str:
    return w.none_value if value is None else code(value)


def _change_line(change: FieldChange, w: _Words) -> str:
    label = w.fields.get(change.field, code(change.field))
    values = w.arrow.format(old=_value(change.old, w), new=_value(change.new, w))
    return f"- {label}: {values}"


def build_update(event: AdvisoryUpdate, lang: Lang = "ja") -> str:
    """Return the short Markdown note for ``event`` (ends with one newline).

    Raises ``ValueError`` for an unknown language and ``TypeError`` for any other kind of event.
    """
    if not isinstance(event, AdvisoryUpdate):
        raise TypeError(f"an update note needs advisory_update, got {type(event)!r}")
    try:
        w = _WORDS[lang]
    except KeyError:
        raise ValueError(f"unsupported language: {lang!r} (expected 'ja' or 'en')") from None
    adv = event.advisory
    cves = ", ".join(code(c) for c in adv.cve_ids) if adv.cve_ids else w.no_cve_yet
    context = [
        f"- {w.product}: {PRODUCT_NAMES[event.product]}",
        f"- {w.advisory}: {code(adv.advisory_id)}",
        f"- {w.cves}: {cves}",
    ]
    if event.release_versions:
        context.append(f"- {w.releases}: {', '.join(code(v) for v in event.release_versions)}")
    blocks = [
        w.h_section,
        f"> {w.disclaimer}",
        "\n".join(context),
        w.h_changes,
        "\n".join(_change_line(c, w) for c in event.changes),
    ]
    if any(c.field in _DIGEST_FIELDS for c in event.changes):
        blocks.append(w.digest_note)
    if event.review_note:
        blocks.append(f"**{w.review}**: {inline(event.review_note)}")
    return "\n\n".join(blocks) + "\n"
