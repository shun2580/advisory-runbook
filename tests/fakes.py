"""A fake source registry: each product serves whatever the test put in its slot."""

from __future__ import annotations

from datetime import datetime

from advisory_runbook.errors import FetchError, ParseError
from advisory_runbook.http import HttpClient, HttpResponse
from advisory_runbook.models import Product, ProductSuccess
from advisory_runbook.sources import RawBundle, SourceModule


class NoNetwork:
    """An ``HttpClient`` that fails the test if anything tries to fetch."""

    def get(self, url: str, *, headers: object = None) -> HttpResponse:
        raise AssertionError(f"unexpected network access: {url}")


class FakeSource:
    def __init__(self, product: Product, result: ProductSuccess | Exception) -> None:
        self.product = product
        self.result = result
        self.calls = 0

    def fetch(self, client: HttpClient, now: datetime) -> RawBundle:
        self.calls += 1
        if isinstance(self.result, FetchError):
            raise self.result
        return RawBundle.of(self.product, now, {})

    def parse(self, raw: RawBundle) -> ProductSuccess:
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


class FakeRegistry:
    def __init__(self) -> None:
        self.sources: dict[Product, FakeSource] = {}

    def serve(self, product: Product, result: ProductSuccess | Exception) -> None:
        self.sources[product] = FakeSource(product, result)

    def __call__(self, product: Product) -> SourceModule:
        return self.sources[product]  # type: ignore[return-value]


def parse_error(message: str = "required field 'x' is missing") -> ParseError:
    return ParseError(message)
