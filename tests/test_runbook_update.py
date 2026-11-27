"""The short note for an ``advisory_update`` event: built from the event's ``changes`` alone."""

from __future__ import annotations

import re
from datetime import UTC, datetime

import pytest

from advisory_runbook.detect import detect
from advisory_runbook.events import AdvisoryUpdate, FieldChange, NewRelease, SeriesStatus
from advisory_runbook.models import Product, Severity
from advisory_runbook.runbook.header import DISCLAIMER_EN, DISCLAIMER_JA
from advisory_runbook.runbook.update import build_update
from tests.factories import NOW, TODAY, advisory, release, success

LATER = datetime(2026, 11, 28, 12, 0, tzinfo=UTC)
URGENCY_WORDS = ("緊急", "優先", "urgent", "priority", "immediately", "至急")


def _real_update(product: Product, **changed: object) -> AdvisoryUpdate:
    """A real ``advisory_update``: record an advisory, then see it again with a change."""
    old = advisory("CVE-2026-100001", product=product)
    rel = release("1.2.4", product=product, advisories=(old,))
    first = detect(None, success(product, releases=(rel,), advisories=(old,)), now=NOW, today=TODAY)
    assert not first.events
    new = advisory("CVE-2026-100001", product=product, **changed)  # type: ignore[arg-type]
    again = detect(
        first.state,
        success(product, releases=(rel,), advisories=(new,)),
        now=LATER,
        today=TODAY,
    )
    (event,) = again.events
    assert isinstance(event, AdvisoryUpdate)
    return event


@pytest.mark.parametrize("lang", ["ja", "en"])
@pytest.mark.parametrize("product", list(Product))
def test_every_product_gets_a_short_note_from_the_changes(product: Product, lang: str) -> None:
    event = _real_update(product, severity=Severity.CRITICAL)
    text = build_update(event, lang)  # type: ignore[arg-type]
    names = {
        Product.NGINX: "nginx",
        Product.APACHE: "Apache httpd",
        Product.PHP: "PHP",
        Product.NODE: "Node.js",
    }
    assert names[product] in text
    assert "`CVE-2026-100001`" in text
    assert "`1.2.4`" in text
    assert "`high` → `critical`" in text
    assert text.endswith("\n") and not text.endswith("\n\n")
    lowered = text.lower()
    assert not any(w in lowered for w in URGENCY_WORDS)
    if lang == "en":
        assert not re.search(r"[぀-ヿ一-鿿]", text)


def test_the_disclaimer_comes_first_under_the_heading_and_only_once() -> None:
    event = _real_update(Product.NGINX, severity=Severity.CRITICAL)
    for lang, disclaimer, heading in (
        ("ja", DISCLAIMER_JA, "## アドバイザリの更新"),
        ("en", DISCLAIMER_EN, "## Advisory update"),
    ):
        lines = build_update(event, lang).splitlines()  # type: ignore[arg-type]
        assert lines[0] == heading
        assert lines[1] == ""
        assert lines[2] == f"> {disclaimer}"
        assert "\n".join(lines).count(disclaimer) == 1


def test_the_same_event_gives_the_same_text_and_no_clock_is_read() -> None:
    event = _real_update(Product.PHP, severity=Severity.LOW, fixed=("1.2.5",))
    assert build_update(event, "ja") == build_update(event, "ja")
    assert build_update(event, "en") == build_update(event, "en")
    assert not re.search(r"\d{4}-\d{2}-\d{2}T", build_update(event, "ja"))


def test_every_changed_field_is_listed_once_in_the_events_order() -> None:
    event = _real_update(
        Product.NGINX,
        severity=Severity.CRITICAL,
        cve_ids=("CVE-2026-100001", "CVE-2026-100099"),
        affected=("1.0.0-1.2.9",),
        fixed=("1.2.5",),
        title="A new title",
        workaround="Turn it off.",
        text="A different text.",
        reasons=("looks odd",),
    )
    fields = [c.field for c in event.changes]
    assert fields == [
        "severity",
        "cve_ids",
        "affected_versions",
        "fixed_versions",
        "title",
        "workaround",
        "evidence_text",
        "review_reasons",
    ]
    text = build_update(event, "ja")
    lines = [ln for ln in text.splitlines() if ln.startswith("- ")]
    labels = [ln.split(":")[0] for ln in lines if "→" in ln]
    assert labels == [
        "- 深刻度",
        "- CVE",
        "- 影響バージョン",
        "- 修正バージョン",
        "- 題",
        "- 回避策(ダイジェスト)",
        "- 公式の本文(ダイジェスト)",
        "- 要確認の理由",
    ]
    assert "- 深刻度: `high` → `critical`" in text
    assert "- 修正バージョン: `1.2.4` → `1.2.5`" in text
    assert "- 題: なし → `A new title`" in text  # a missing value is said, not left blank
    assert "- CVE: `CVE-2026-100001` → `CVE-2026-100001, CVE-2026-100099`" in text


def test_a_change_of_the_text_shows_the_digests_and_says_the_difference_is_not_here() -> None:
    event = _real_update(Product.NODE, text="A different text.")
    digest_old, digest_new = event.changes[0].old, event.changes[0].new
    assert digest_old is not None and digest_new is not None
    for lang, fragment in (("ja", "差分の中身はここに出せません"), ("en", "cannot be shown here")):
        text = build_update(event, lang)  # type: ignore[arg-type]
        assert f"`{digest_old}` → `{digest_new}`" in text
        assert fragment in text
        assert "different" not in text  # the text itself is not in the event, nor in the note
    # a change of another field does not carry that sentence
    plain = build_update(_real_update(Product.NODE, severity=Severity.LOW), "ja")
    assert "差分の中身" not in plain


def test_what_the_note_says_about_a_change_is_only_what_changed() -> None:
    event = _real_update(Product.APACHE, severity=Severity.LOW)
    text = build_update(event, "en")
    assert "- Severity: `high` → `low`" in text
    for word in ("worse", "better", "increase", "decrease", "upgrade", "downgrade"):
        assert word not in text.lower()


def test_the_review_note_is_carried_over_as_text() -> None:
    event = _real_update(Product.NGINX, severity=Severity.LOW)
    noted = event.model_copy(update={"review_note": "No fix could be read *yet* <b>."})
    text = build_update(noted, "en")
    assert "**Needs review**: No fix could be read \\*yet\\* \\<b\\>." in text
    assert "Needs review" not in build_update(event, "en")


def test_values_from_the_source_are_code_and_cannot_break_the_note() -> None:
    adv = advisory("CVE-2026-100001")
    event = AdvisoryUpdate(
        product=Product.NGINX,
        advisory=adv,
        changes=(
            FieldChange(field="title", old="a | b `c`", new="# not a heading\n- not a list"),
            FieldChange(field="surprise", old=None, new="x"),
        ),
        release_versions=(),
        series=(),
    )
    text = build_update(event, "ja")
    assert "- 題: `` a | b `c` `` → `# not a heading - not a list`" in text
    assert "- `surprise`: なし → `x`" in text  # an unknown field is shown by its own name
    assert "結び付くリリース" not in text  # no linked release: no line, not an empty one
    assert re.search(r"^# ", text, flags=re.MULTILINE) is None


def test_an_advisory_without_a_cve_number_is_said_so() -> None:
    adv = advisory("GHSA-aaaa-bbbb-cccc", cve_ids=(), reasons=("CVE not assigned yet",))
    event = AdvisoryUpdate(
        product=Product.PHP,
        advisory=adv,
        changes=(FieldChange(field="title", old=None, new="t"),),
        release_versions=("8.4.28",),
        series=(),
    )
    assert "- CVE: CVE 未割当(要確認)" in build_update(event, "ja")
    assert "- CVE: no CVE assigned (to be verified)" in build_update(event, "en")


def test_other_events_and_other_languages_are_refused() -> None:
    event = _real_update(Product.NGINX, severity=Severity.LOW)
    with pytest.raises(ValueError, match="unsupported language"):
        build_update(event, "fr")  # type: ignore[arg-type]
    adv = advisory("CVE-2026-100001")
    release_event = NewRelease(
        product=Product.NGINX,
        release=release("1.2.4", advisories=(adv,)),
        advisories=(adv,),
        series=SeriesStatus(
            series="1.2", support="supported", ends_on=None, days_until_end=None, ending_soon=False
        ),
    )
    with pytest.raises(TypeError):
        build_update(release_event)  # type: ignore[arg-type]
