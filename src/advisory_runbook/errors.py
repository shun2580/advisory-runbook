"""Errors raised by the per-product source modules.

A source module reports any problem by raising a ``SourceError``. The caller
(``run.collect``) turns it into a ``ProductFailure`` for that product only; the
other products keep going. Nothing is ever filled in silently.
"""

from __future__ import annotations

from typing import ClassVar, Literal


class SourceError(Exception):
    """Base class: this product could not be collected."""

    #: "fetch" or "parse"; copied into ``ProductFailure.stage``.
    stage: ClassVar[Literal["fetch", "parse", "internal"]] = "fetch"


class FetchError(SourceError):
    """The network or the server failed (timeout, HTTP error, oversized body, ...)."""

    stage = "fetch"


class ParseError(SourceError):
    """The data arrived but a required field is missing or the shape is not as expected."""

    stage = "parse"


class SourceUnavailable(SourceError):
    """There is no usable source module for the product (not installed / wrong shape)."""

    stage = "internal"
