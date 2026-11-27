"""Orchestration: collect every product, detect, and build the report.

``collect`` never lets one product stop another: any problem becomes a
``ProductFailure`` for that product. A failed product is **not** recorded, so the next
run fetches it again.
"""

from __future__ import annotations

import importlib
from collections.abc import Callable, Iterable, Mapping
from datetime import date, datetime
from pathlib import Path

from pydantic import AwareDatetime, ValidationError

from advisory_runbook.detect import Detection, detect, is_reportable, series_status
from advisory_runbook.errors import SourceError, SourceUnavailable
from advisory_runbook.events import (
    EXIT_OK,
    EXIT_PRODUCT_FAILED,
    EndingSeries,
    Event,
    NewRelease,
    ProductOutcome,
    Report,
)
from advisory_runbook.http import HttpClient
from advisory_runbook.models import Product, ProductFailure, ProductSuccess
from advisory_runbook.sources import FetchFn, ParseFn, RawBundle, SourceModule
from advisory_runbook.state import (
    ProductState,
    State,
    load_state,
    save_state,
    tool_initialized_at,
)

SourceRegistry = Callable[[Product], SourceModule]

ALL_PRODUCTS: tuple[Product, ...] = (Product.NGINX, Product.APACHE, Product.PHP, Product.NODE)
_REASON_LIMIT = 1500


def default_registry(product: Product) -> SourceModule:
    """Import ``advisory_runbook.sources.<product>`` and check it has ``fetch`` and ``parse``."""
    name = f"advisory_runbook.sources.{product.value}"
    try:
        module = importlib.import_module(name)
    except ModuleNotFoundError as exc:
        if exc.name == name:
            raise SourceUnavailable(f"no source module for {product.value} ({name})") from exc
        raise
    if not callable(getattr(module, "fetch", None)) or not callable(getattr(module, "parse", None)):
        raise SourceUnavailable(f"{name} lacks fetch() or parse()")
    return module


#: The products whose source reads GitHub's API (php-src's advisories, Apache's file listing) and
#: so takes a ``github_token``. The token is sent only to ``api.github.com`` by those modules.
GITHUB_TOKEN_PRODUCTS: frozenset[Product] = frozenset({Product.PHP, Product.APACHE})


class _TokenSource:
    """A source module with the GitHub token handed to its ``fetch`` (``parse`` is unchanged)."""

    def __init__(self, module: SourceModule, token: str) -> None:
        def fetch(client: HttpClient, now: datetime) -> RawBundle:
            return module.fetch(client, now, github_token=token)  # type: ignore[call-arg]

        self.fetch: FetchFn = fetch
        self.parse: ParseFn = module.parse


def registry_for(
    environ: Mapping[str, str], base: SourceRegistry = default_registry
) -> SourceRegistry:
    """``base`` with ``GITHUB_TOKEN`` (when set and not blank) given to the sources that call
    GitHub's API. Nothing else of the environment reaches a source; the value is never logged."""
    token = environ.get("GITHUB_TOKEN", "").strip()
    if not token:
        return base

    def registry(product: Product) -> SourceModule:
        module = base(product)
        return _TokenSource(module, token) if product in GITHUB_TOKEN_PRODUCTS else module

    return registry


def _clip(text: str) -> str:
    text = " ".join(text.split())
    return text if len(text) <= _REASON_LIMIT else text[:_REASON_LIMIT] + " ..."


def collect_one(
    product: Product, client: HttpClient, now: AwareDatetime, registry: SourceRegistry
) -> ProductSuccess | ProductFailure:
    """Fetch and parse one product; any problem is returned as a ``ProductFailure``."""
    try:
        source = registry(product)
        raw = source.fetch(client, now)
        result = source.parse(raw)
        if result.product is not product:
            raise SourceUnavailable(
                f"source for {product.value} returned data for {result.product.value}"
            )
        return result
    except SourceError as exc:
        return ProductFailure(
            product=product, fetched_at=now, stage=exc.stage, reason=_clip(str(exc) or repr(exc))
        )
    except ValidationError as exc:
        # A parser built a model from data that breaks a required rule: a parse failure.
        return ProductFailure(
            product=product,
            fetched_at=now,
            stage="parse",
            reason=_clip(f"invalid data: {exc}"),
        )
    except Exception as exc:  # one product must never stop the others
        return ProductFailure(
            product=product,
            fetched_at=now,
            stage="internal",
            reason=_clip(f"{type(exc).__name__}: {exc}"),
        )


def collect(
    products: Iterable[Product], client: HttpClient, now: AwareDatetime, registry: SourceRegistry
) -> dict[Product, ProductSuccess | ProductFailure]:
    return {p: collect_one(p, client, now, registry) for p in products}


def ending_series(
    results: dict[Product, ProductSuccess | ProductFailure], today: date
) -> tuple[EndingSeries, ...]:
    out: list[EndingSeries] = []
    for product, result in results.items():
        if isinstance(result, ProductFailure):
            continue
        for s in result.series:
            status = series_status(s.series, {s.series: s}, today)
            if status.support == "supported" and status.ending_soon:
                assert status.ends_on is not None and status.days_until_end is not None
                out.append(
                    EndingSeries(
                        product=product,
                        series=s.series,
                        ends_on=status.ends_on,
                        days_until_end=status.days_until_end,
                    )
                )
    return tuple(sorted(out, key=lambda e: (e.product.value, e.ends_on, e.series)))


def run_check(
    products: Iterable[Product],
    *,
    client: HttpClient,
    state_path: Path,
    now: AwareDatetime,
    today: date,
    registry: SourceRegistry = default_registry,
    write_state: bool = True,
    pending_state_path: Path | None = None,
) -> Report:
    """Fetch the products, detect new arrivals against the record, update the record.

    ``write_state=False`` leaves the record untouched, with one exception below.
    ``pending_state_path`` (only with ``write_state=False``) is where the **whole updated
    record** is written instead, in the same form as the record (see ``docs/state.md`` §7).
    ``commit_state`` later moves it into the real record, event by event. The exception is the
    tool's very first run (no record yet): the record itself is written then, because no event
    can fail after it (there are none) and otherwise every run would be a first run.

    Raises ``StateError`` (before any fetch) if the record is unreadable.
    """
    if pending_state_path is not None and write_state:
        raise ValueError("pending_state_path goes with write_state=False")
    state = load_state(state_path)  # may raise StateError: nothing has been touched yet
    # None = this is the tool's very first run (every product is only recorded).
    tool_first_run = tool_initialized_at(state)
    plist = list(dict.fromkeys(products))
    results = collect(plist, client, now, registry)

    new_products: dict[Product, ProductState] = dict(state.products)
    events: list[Event] = []
    outcomes: dict[Product, ProductOutcome] = {}
    for product, result in results.items():
        if isinstance(result, ProductFailure):
            outcomes[product] = ProductOutcome(
                status="failed", failure_stage=result.stage, failure_reason=result.reason
            )
            continue
        det: Detection = detect(
            state.products.get(product),
            result,
            now=now,
            today=today,
            tool_first_run=tool_first_run,
        )
        new_products[product] = det.state
        events.extend(det.events)
        outcomes[product] = ProductOutcome(
            status="ok",
            initialized=det.initialized,
            events=len(det.events),
            recorded_releases=len(det.state.releases),
            recorded_advisories=len(det.state.advisories),
        )

    written = False
    # The tool's first run is recorded even if every product failed in it, so a
    # product that recovers later is read against that time, not treated as a first run.
    updated = State(initialized_at=tool_first_run or now, products=new_products)
    if write_state:
        written = save_state(state_path, updated)
    elif pending_state_path is not None:
        if tool_first_run is None:
            written = save_state(state_path, updated)
        save_state(pending_state_path, updated)

    failed = any(o.status == "failed" for o in outcomes.values())
    return Report(
        mode="check",
        generated_at=now,
        today=today,
        exit_code=EXIT_PRODUCT_FAILED if failed else EXIT_OK,
        state_written=written,
        products=outcomes,
        events=tuple(_sorted_events(events)),
        ending_series=ending_series(results, today),
    )


def run_release(
    product: Product,
    version: str,
    *,
    client: HttpClient,
    now: AwareDatetime,
    today: date,
    registry: SourceRegistry = default_registry,
) -> Report:
    """Manual run: report the named release whatever the record says. The record is untouched.

    A release the source does not list is a failure (exit 2), not an empty success. A
    release without a security fix yields no event and a note. The support filter is not
    applied (it was asked for by name); its status is shown on the event instead.
    """
    result = collect_one(product, client, now, registry)
    if isinstance(result, ProductFailure):
        return Report(
            mode="release",
            generated_at=now,
            today=today,
            exit_code=EXIT_PRODUCT_FAILED,
            state_written=False,
            products={
                product: ProductOutcome(
                    status="failed", failure_stage=result.stage, failure_reason=result.reason
                )
            },
            events=(),
            ending_series=(),
        )
    release = next((r for r in result.releases if r.version == version), None)
    if release is None:
        reason = f"{product.value} {version} is not listed by the source"
        return Report(
            mode="release",
            generated_at=now,
            today=today,
            exit_code=EXIT_PRODUCT_FAILED,
            state_written=False,
            products={
                product: ProductOutcome(
                    status="failed", failure_stage="not_found", failure_reason=reason
                )
            },
            events=(),
            ending_series=ending_series({product: result}, today),
        )
    notes: list[str] = []
    events: list[Event] = []
    support = {s.series: s for s in result.series}
    status = series_status(release.series, support, today)
    if not release.has_security_fix:
        notes.append(f"{product.value} {version} has no security fix: no event")
    else:
        adv = {a.advisory_id: a for a in result.advisories}
        events.append(
            NewRelease(
                product=product,
                release=release,
                advisories=tuple(adv[i] for i in release.advisory_ids),
                series=status,
            )
        )
        if not is_reportable(status):
            notes.append(f"series {release.series} is {status.support} at {today}")
    return Report(
        mode="release",
        generated_at=now,
        today=today,
        exit_code=EXIT_OK,
        state_written=False,
        products={product: ProductOutcome(status="ok", events=len(events))},
        events=tuple(events),
        ending_series=ending_series({product: result}, today),
        notes=tuple(notes),
    )


_KIND_ORDER = {"new_release": 0, "new_cve": 1, "advisory_update": 2}


def _sorted_events(events: list[Event]) -> list[Event]:
    order = {p: i for i, p in enumerate(ALL_PRODUCTS)}

    def key(e: Event) -> tuple[int, int, str]:
        if isinstance(e, NewRelease):
            ident = ".".join(f"{int(p):06d}" for p in e.release.version.split("."))
        else:
            ident = e.advisory.advisory_id
        return (order[e.product], _KIND_ORDER[e.kind], ident)

    return sorted(events, key=key)
