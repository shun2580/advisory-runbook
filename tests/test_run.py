"""``run_check`` / ``run_release`` with fake sources and a real state file in a temp dir."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from advisory_runbook.errors import FetchError, SourceUnavailable
from advisory_runbook.events import EXIT_OK, EXIT_PRODUCT_FAILED, NewRelease
from advisory_runbook.models import Product, Severity
from advisory_runbook.run import ALL_PRODUCTS, run_check, run_release
from advisory_runbook.sources import SourceModule
from advisory_runbook.state import StateError, load_state
from tests.factories import NOW, TODAY, advisory, release, success
from tests.fakes import FakeRegistry, NoNetwork, parse_error

LATER = datetime(2026, 11, 28, 12, 0, tzinfo=UTC)


def _serve_all(reg: FakeRegistry, *, extra: int = 0) -> None:
    for p in ALL_PRODUCTS:
        first = "1.2.4" if p in (Product.NGINX, Product.APACHE, Product.PHP) else "22.1.0"
        advs = [advisory(f"CVE-2026-1{p.value.__len__()}0001", product=p, fixed=(first,))]
        rels = [release(first, product=p, advisories=(advs[0],))]
        if extra:
            nxt = "1.2.5" if first == "1.2.4" else "22.1.1"
            a = advisory(f"CVE-2026-1{len(p.value)}0002", product=p, fixed=(nxt,))
            advs.append(a)
            rels.append(release(nxt, product=p, advisories=(a,)))
        reg.serve(p, success(p, releases=tuple(rels), advisories=tuple(advs)))


def _check(reg: FakeRegistry, state: Path, now: datetime, **kw):  # type: ignore[no-untyped-def]
    return run_check(
        ALL_PRODUCTS, client=NoNetwork(), state_path=state, now=now, today=TODAY, registry=reg, **kw
    )


def test_first_run_records_then_second_run_reports_only_the_added(tmp_path: Path) -> None:
    state = tmp_path / "state" / "state.json"
    reg = FakeRegistry()
    _serve_all(reg)
    r1 = _check(reg, state, NOW)
    assert r1.exit_code == EXIT_OK
    assert r1.events == ()
    assert r1.state_written
    assert all(o.initialized and o.status == "ok" for o in r1.products.values())
    assert {p.value for p in load_state(state).products} == {"nginx", "apache", "php", "node"}
    before = state.read_text(encoding="utf-8")

    r1b = _check(reg, state, LATER)  # same input again: nothing new, file untouched
    assert r1b.events == ()
    assert not r1b.state_written
    assert state.read_text(encoding="utf-8") == before

    # one release is added to a single product
    p = Product.PHP
    a_old = advisory("CVE-2026-130001", product=p, fixed=("1.2.4",))
    a_new = advisory("CVE-2026-139999", product=p, fixed=("1.2.5",))
    reg.serve(
        p,
        success(
            p,
            releases=(
                release("1.2.4", product=p, advisories=(a_old,)),
                release("1.2.5", product=p, advisories=(a_new,)),
            ),
            advisories=(a_old, a_new),
        ),
    )
    r2 = _check(reg, state, LATER)
    assert [e.kind for e in r2.events] == ["new_release"]
    (ev,) = r2.events
    assert isinstance(ev, NewRelease)
    assert (ev.product, ev.release.version) == (Product.PHP, "1.2.5")
    assert r2.exit_code == EXIT_OK
    assert r2.products[Product.PHP].events == 1
    assert r2.products[Product.NGINX].events == 0


def test_failed_product_is_not_recorded_and_others_go_on(tmp_path: Path) -> None:
    state = tmp_path / "state.json"
    reg = FakeRegistry()
    _serve_all(reg)
    reg.serve(Product.PHP, parse_error("php: required field 'patched_versions' is missing"))
    reg.serve(Product.NODE, FetchError("https://example.invalid/x: HTTP 503"))
    r = _check(reg, state, NOW)
    assert r.exit_code == EXIT_PRODUCT_FAILED
    assert r.products[Product.PHP].status == "failed"
    assert r.products[Product.PHP].failure_stage == "parse"
    assert "patched_versions" in (r.products[Product.PHP].failure_reason or "")
    assert r.products[Product.NODE].failure_stage == "fetch"
    assert r.products[Product.NGINX].status == "ok"
    assert r.products[Product.APACHE].initialized
    recorded = {p for p in load_state(state).products}
    assert recorded == {Product.NGINX, Product.APACHE}  # the failed ones are not processed
    # next run: both recover. They are not "first runs": the tool already ran, so a
    # release that is not older than the tool's first run would be reported (here none is).
    _serve_all(reg)
    r2 = _check(reg, state, LATER)
    assert r2.exit_code == EXIT_OK
    assert r2.events == ()
    assert r2.products[Product.PHP].initialized
    assert not r2.products[Product.NGINX].initialized
    assert {p for p in load_state(state).products} == set(ALL_PRODUCTS)


def test_a_failed_product_keeps_its_old_record_and_reports_nothing_new(tmp_path: Path) -> None:
    state = tmp_path / "state.json"
    reg = FakeRegistry()
    _serve_all(reg)
    _check(reg, state, NOW)
    before = load_state(state).products[Product.PHP]
    reg.serve(Product.PHP, RuntimeError("boom"))
    r = _check(reg, state, LATER)
    assert r.products[Product.PHP].failure_stage == "internal"
    assert "RuntimeError: boom" in (r.products[Product.PHP].failure_reason or "")
    assert load_state(state).products[Product.PHP] == before


def test_updated_severity_shows_as_update_through_run_check(tmp_path: Path) -> None:
    state = tmp_path / "state.json"
    reg = FakeRegistry()
    _serve_all(reg)
    _check(reg, state, NOW)
    p = Product.NGINX
    served = reg.sources[p].result
    assert not isinstance(served, Exception)
    old = served.advisories[0]
    changed = advisory(old.advisory_id, product=p, fixed=("1.2.4",), severity=Severity.CRITICAL)
    release_ = release("1.2.4", product=p, advisories=(changed,))
    reg.serve(p, success(p, releases=(release_,), advisories=(changed,)))
    r = _check(reg, state, LATER)
    assert [e.kind for e in r.events] == ["advisory_update"]


def test_no_write_state_leaves_the_file_alone(tmp_path: Path) -> None:
    state = tmp_path / "state.json"
    reg = FakeRegistry()
    _serve_all(reg)
    r = _check(reg, state, NOW, write_state=False)
    assert not r.state_written
    assert not state.exists()


def test_invalid_state_file_stops_before_fetching(tmp_path: Path) -> None:
    state = tmp_path / "state.json"
    state.write_text("{not json", encoding="utf-8")
    reg = FakeRegistry()
    _serve_all(reg)
    with pytest.raises(StateError):
        _check(reg, state, NOW)
    assert all(s.calls == 0 for s in reg.sources.values())
    assert state.read_text(encoding="utf-8") == "{not json"


def test_state_file_is_stable_sorted_json(tmp_path: Path) -> None:
    state = tmp_path / "state.json"
    reg = FakeRegistry()
    _serve_all(reg)
    _check(reg, state, NOW)
    text = state.read_text(encoding="utf-8")
    assert text.endswith("}\n")
    data = json.loads(text)
    assert data["schema_version"] == 1
    assert list(data["products"]) == sorted(data["products"])


def test_missing_source_module_is_a_failure_of_that_product(tmp_path: Path) -> None:
    reg = FakeRegistry()
    reg.serve(Product.NGINX, success(Product.NGINX))

    def registry(product: Product) -> SourceModule:
        if product is Product.NGINX:
            return reg(product)
        raise SourceUnavailable(f"no source module for {product.value}")

    r = run_check(
        [Product.NGINX, Product.APACHE],
        client=NoNetwork(),
        state_path=tmp_path / "s.json",
        now=NOW,
        today=TODAY,
        registry=registry,
    )
    assert r.products[Product.NGINX].status == "ok"
    assert r.products[Product.APACHE].failure_stage == "internal"
    assert r.exit_code == EXIT_PRODUCT_FAILED


def test_manual_release_reports_the_named_release_and_leaves_state(tmp_path: Path) -> None:
    reg = FakeRegistry()
    _serve_all(reg)
    r = run_release(Product.PHP, "1.2.4", client=NoNetwork(), now=NOW, today=TODAY, registry=reg)
    assert r.exit_code == EXIT_OK
    (ev,) = r.events
    assert isinstance(ev, NewRelease)
    assert ev.release.version == "1.2.4"
    assert not r.state_written


def test_manual_release_not_listed_is_a_failure(tmp_path: Path) -> None:
    reg = FakeRegistry()
    _serve_all(reg)
    r = run_release(Product.PHP, "9.9.9", client=NoNetwork(), now=NOW, today=TODAY, registry=reg)
    assert r.exit_code == EXIT_PRODUCT_FAILED
    assert r.events == ()
    assert "not listed" in (r.products[Product.PHP].failure_reason or "")


def test_manual_release_without_security_fix_gives_no_event_and_a_note() -> None:
    reg = FakeRegistry()
    p = Product.PHP
    reg.serve(p, success(p, releases=(release("1.2.9", product=p),)))
    r = run_release(p, "1.2.9", client=NoNetwork(), now=NOW, today=TODAY, registry=reg)
    assert r.exit_code == EXIT_OK
    assert r.events == ()
    assert any("no security fix" in n for n in r.notes)


def test_a_product_that_fails_on_the_first_run_reports_what_came_out_meanwhile(
    tmp_path: Path,
) -> None:
    state = tmp_path / "state.json"
    reg = FakeRegistry()
    _serve_all(reg)
    reg.serve(Product.PHP, FetchError("https://example.invalid/x: HTTP 503"))
    r1 = _check(reg, state, NOW)
    assert r1.products[Product.PHP].status == "failed"
    assert load_state(state).initialized_at == NOW
    assert Product.PHP not in load_state(state).products

    p = Product.PHP
    published_before = advisory("CVE-2026-130001", product=p, fixed=("1.2.4",))
    published_meanwhile = advisory("CVE-2026-130002", product=p, fixed=("1.2.5",))
    reg.serve(
        p,
        success(
            p,
            releases=(
                release(
                    "1.2.4",
                    product=p,
                    advisories=(published_before,),
                    released_on=date(2026, 11, 20),
                ),
                release(
                    "1.2.5",
                    product=p,
                    advisories=(published_meanwhile,),
                    released_on=date(2026, 11, 28),
                ),
            ),
            advisories=(published_before, published_meanwhile),
        ),
    )
    r2 = _check(reg, state, LATER)
    assert r2.products[p].initialized
    (ev,) = r2.events
    assert isinstance(ev, NewRelease)
    assert (ev.product, ev.release.version) == (p, "1.2.5")
    r3 = _check(reg, state, LATER)
    assert r3.events == ()  # reported once


def test_the_tools_first_run_is_recorded_even_when_every_product_fails(tmp_path: Path) -> None:
    state = tmp_path / "state.json"
    reg = FakeRegistry()
    for p in ALL_PRODUCTS:
        reg.serve(p, FetchError("https://example.invalid/x: HTTP 503"))
    r1 = _check(reg, state, NOW)
    assert r1.exit_code == EXIT_PRODUCT_FAILED
    loaded = load_state(state)
    assert loaded.initialized_at == NOW
    assert loaded.products == {}
    _serve_all(reg, extra=1)  # now everything answers; the release dates are before NOW
    r2 = _check(reg, state, LATER)
    assert r2.exit_code == EXIT_OK
    assert all(o.initialized for o in r2.products.values())
    assert load_state(state).initialized_at == NOW  # the first run stays the first run
