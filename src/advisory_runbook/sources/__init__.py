"""Per-product source modules and their contract.

Each product has one module ``advisory_runbook.sources.<product>`` with
``<product>`` in ``nginx``, ``apache``, ``php``, ``node`` (the values of
``Product``). The module exposes exactly two functions:

``fetch(client: HttpClient, now: datetime) -> RawBundle``
    Does the network work and nothing else: gets every document the product needs
    through ``client`` and returns the bytes untouched. Raises ``FetchError``
    (network, HTTP status, a ``truncated`` listing, ...). ``now`` is timezone-aware
    and is the ``fetched_at`` to record; use it, do not call the clock.

``parse(raw: RawBundle) -> ProductSuccess``
    Pure: no network, no clock. Turns the raw documents into the common models.
    **A required field that is missing -> raise ``ParseError``** (the whole product
    fails; nothing is filled in). What the source legitimately does not give (no
    text, no CVE yet, no linked advisory) is kept with a review reason, never dropped
    and never invented. ``ProductSuccess.fetched_at`` is ``raw.fetched_at``.

Keeping fetch and parse apart is what lets tests parse saved real documents
(``tests/fixtures/``) with no network.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from types import MappingProxyType
from typing import Protocol

from advisory_runbook.http import HttpClient
from advisory_runbook.models import Product, ProductSuccess


@dataclass(frozen=True)
class RawDocument:
    """One fetched document, bytes untouched."""

    url: str
    body: bytes


@dataclass(frozen=True)
class RawBundle:
    """Everything ``fetch`` got for one product.

    ``documents`` maps a name chosen by the source module (``"advisories_xml"``,
    ``"changes_master"``, ``"ghsa_p1"``, ...) to the document. ``parse`` looks
    documents up by those names; a name that is absent is a ``ParseError``.
    """

    product: Product
    fetched_at: datetime
    documents: Mapping[str, RawDocument]

    @classmethod
    def of(
        cls, product: Product, fetched_at: datetime, documents: Mapping[str, RawDocument]
    ) -> RawBundle:
        return cls(product, fetched_at, MappingProxyType(dict(documents)))


FetchFn = Callable[[HttpClient, datetime], RawBundle]
ParseFn = Callable[[RawBundle], ProductSuccess]


class SourceModule(Protocol):
    """The shape of ``advisory_runbook.sources.<product>``."""

    fetch: FetchFn
    parse: ParseFn
