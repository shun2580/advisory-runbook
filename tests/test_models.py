"""The common models: what they accept, what they refuse, and the content hash."""

from __future__ import annotations

from datetime import date

import pytest
from pydantic import ValidationError

from advisory_runbook.models import (
    Advisory,
    Product,
    ProductFailure,
    ProductSuccess,
    Release,
    Severity,
    series_of,
)
from tests.factories import NOW, TODAY, advisory, release, series, success


def test_series_of() -> None:
    assert series_of(Product.NGINX, "1.30.8") == "1.30"
    assert series_of(Product.APACHE, "2.4.69") == "2.4"
    assert series_of(Product.PHP, "8.4.28") == "8.4"
    assert series_of(Product.NODE, "22.23.4") == "22"


@pytest.mark.parametrize("bad", ["8.5.0RC1", "2.4.x", "8.4", "1.30.8.", " 8.4.28", "v22.1.2"])
def test_series_of_refuses_non_release_versions(bad: str) -> None:
    with pytest.raises(ValueError, match="not a release version"):
        series_of(Product.PHP, bad)


def test_advisory_hash_is_stable_and_ignores_order() -> None:
    a = advisory(cve_ids=("CVE-2026-100001", "CVE-2026-100002"), fixed=("1.2.4", "1.3.1"))
    b = advisory(cve_ids=("CVE-2026-100002", "CVE-2026-100001"), fixed=("1.3.1", "1.2.4"))
    assert a.content_hash() == b.content_hash()
    assert len(a.content_hash()) == 64


@pytest.mark.parametrize(
    "change",
    [
        {"severity": Severity.CRITICAL},
        {"affected": ("1.0.0-1.2.4",)},
        {"fixed": ("1.2.5",)},
        {"text": "Something else."},
        {"cve_ids": ("CVE-2026-100001", "CVE-2026-100009")},
    ],
)
def test_advisory_hash_changes_on_any_real_update(change: dict[str, object]) -> None:
    assert advisory().content_hash() != advisory(**change).content_hash()  # type: ignore[arg-type]


def test_title_and_workaround_are_part_of_the_hash_and_refuse_blank() -> None:
    base = advisory().content_hash()
    assert advisory(title="Buffer overflow in the resolver").content_hash() != base
    assert advisory(workaround="Disable the module.").content_hash() != base
    with pytest.raises(ValidationError):
        advisory(title="  ")
    with pytest.raises(ValidationError):
        advisory(workaround="")


def test_no_fix_stated_is_part_of_the_hash() -> None:
    stated = advisory(fixed=(), no_fix_stated=True, reasons=("see the notes",))
    unread = advisory(fixed=(), no_fix_stated=False, reasons=("see the notes",))
    assert stated.content_hash() != unread.content_hash()


def test_no_fix_stated_cannot_come_with_a_fixed_version() -> None:
    with pytest.raises(ValidationError, match="no_fix_stated"):
        advisory(fixed=("1.2.4",), no_fix_stated=True)


def test_an_empty_fixed_list_that_is_not_a_stated_no_fix_needs_a_reason() -> None:
    with pytest.raises(ValidationError, match="what could not be read"):
        advisory(fixed=(), no_fix_stated=False)
    assert advisory(fixed=(), no_fix_stated=True).no_fix_stated
    assert advisory(fixed=(), reasons=("the fix text could not be read",)).needs_review


def test_advisory_requires_a_reason_when_text_is_missing() -> None:
    with pytest.raises(ValidationError, match="review_reasons must say why"):
        advisory(text=None)
    ok = advisory(text=None, reasons=("not in changes.xml",))
    assert ok.needs_review
    assert ok.evidence_text is None


def test_advisory_requires_a_reason_when_cve_is_missing() -> None:
    with pytest.raises(ValidationError, match="no CVE id"):
        advisory("GHSA-aaaa-bbbb-cccc")
    ok = advisory("GHSA-aaaa-bbbb-cccc", reasons=("CVE not assigned yet",))
    assert ok.cve_ids == ()


def test_needs_review_must_match_reasons() -> None:
    with pytest.raises(ValidationError, match="exactly when"):
        Advisory(
            product=Product.PHP,
            advisory_id="CVE-2026-1000",
            cve_ids=("CVE-2026-1000",),
            severity=None,
            affected_versions=("<1",),
            fixed_versions=(),
            evidence_text="x",
            evidence_urls=("https://example.invalid/a",),
            needs_review=True,
            review_reasons=(),
        )


def test_advisory_refuses_unclean_values() -> None:
    with pytest.raises(ValidationError):
        advisory(fixed=(" 8.1.28",))
    with pytest.raises(ValidationError):
        advisory(fixed=("8.3.8.",))
    with pytest.raises(ValidationError):
        advisory("CVE-2026-1")
    with pytest.raises(ValidationError):
        advisory(affected=())
    with pytest.raises(ValidationError):
        advisory(text="   ")


def test_models_are_strict_and_frozen() -> None:
    a = advisory()
    with pytest.raises(ValidationError):
        a.severity = Severity.LOW  # type: ignore[misc]
    with pytest.raises(ValidationError):
        series("1.2", product="nginx")  # type: ignore[arg-type]  # strict: no str -> enum
    with pytest.raises(ValidationError):
        Advisory.model_validate({**a.model_dump(), "extra": 1})


def test_release_series_must_match_version() -> None:
    r = release("1.2.4", advisories=(advisory(),))
    with pytest.raises(ValidationError, match="does not match"):
        Release(**{**r.model_dump(), "series": "1.3"})


def test_security_release_without_advisory_needs_a_reason() -> None:
    with pytest.raises(ValidationError, match="say why"):
        release("8.4.28", product=Product.PHP, security=True)
    r = release("8.4.28", product=Product.PHP, security=True, reasons=("tagged security, no GHSA",))
    assert r.has_security_fix
    assert r.advisory_ids == ()


def test_release_without_fix_cannot_carry_advisories() -> None:
    a = advisory()
    with pytest.raises(ValidationError, match="cannot carry"):
        type(release("1.2.4"))(
            **{**release("1.2.4", advisories=(a,)).model_dump(), "has_security_fix": False}
        )


def test_release_date_may_be_none_for_node_style_sources() -> None:
    a = advisory(product=Product.NODE)
    r = release("22.23.4", product=Product.NODE, advisories=(a,), released_on=None)
    assert r.released_on is None
    assert r.key == "node:22.23.4"


def test_series_support_window() -> None:
    s = series("22", product=Product.NODE, starts_on=date(2024, 4, 24), ends_on=date(2027, 4, 30))
    assert s.is_supported(TODAY)
    assert s.days_until_end(TODAY) == 154
    assert not s.is_supported(date(2027, 5, 1))
    assert not s.is_supported(date(2024, 4, 23))
    assert s.is_supported(date(2027, 4, 30))
    open_ended = series("1.30")
    assert open_ended.is_supported(TODAY)
    assert open_ended.days_until_end(TODAY) is None


def test_product_success_links_must_close() -> None:
    a = advisory()
    r = release("1.2.4", advisories=(a,))
    assert success(releases=(r,), advisories=(a,)).releases == (r,)
    with pytest.raises(ValidationError, match="unknown advisories"):
        success(releases=(r,), advisories=())
    with pytest.raises(ValidationError, match="duplicate advisory_id"):
        success(advisories=(a, a))
    with pytest.raises(ValidationError, match="another product"):
        success(Product.PHP, advisories=(a,))


def test_result_union_round_trips_through_json() -> None:
    from pydantic import TypeAdapter

    from advisory_runbook.models import ProductResult

    adapter: TypeAdapter[ProductSuccess | ProductFailure] = TypeAdapter(ProductResult)
    a = advisory()
    ok = success(releases=(release("1.2.4", advisories=(a,)),), advisories=(a,))
    bad = ProductFailure(product=Product.PHP, fetched_at=NOW, stage="parse", reason="x missing")
    for original in (ok, bad):
        again = adapter.validate_json(adapter.dump_json(original))
        assert again == original
