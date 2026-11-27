"""Small helpers to read JSON from a source without ever filling a missing field in.

Every helper raises ``ParseError`` naming *where* (``what``) and *which key*, so a
failed product says exactly what was missing.
"""

from __future__ import annotations

import json
import re
from datetime import date
from typing import Any

from advisory_runbook.errors import ParseError
from advisory_runbook.sources import RawBundle

_ISO_DATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})(?:T[\d:.+\-Z]+)?$")


def document_text(raw: RawBundle, name: str) -> str:
    """The named raw document as UTF-8 text. An absent or undecodable one is a ``ParseError``."""
    doc = raw.documents.get(name)
    if doc is None:
        raise ParseError(f"raw document {name!r} is missing (fetch did not bring it)")
    try:
        return doc.body.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ParseError(f"{doc.url}: body is not valid UTF-8: {exc}") from exc


def load_json(text: str, what: str) -> Any:
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise ParseError(f"{what}: not valid JSON: {exc}") from exc


def as_object(value: Any, what: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ParseError(f"{what}: expected a JSON object, got {type(value).__name__}")
    return value


def as_array(value: Any, what: str) -> list[Any]:
    if not isinstance(value, list):
        raise ParseError(f"{what}: expected a JSON array, got {type(value).__name__}")
    return value


def req_str(obj: dict[str, Any], key: str, what: str, *, allow_blank: bool = False) -> str:
    """A required string field. Missing / null / not a string / blank (unless allowed) fails."""
    if key not in obj:
        raise ParseError(f"{what}: required field {key!r} is missing")
    value = obj[key]
    if not isinstance(value, str):
        raise ParseError(f"{what}: field {key!r} must be a string, got {type(value).__name__}")
    if not allow_blank and not value.strip():
        raise ParseError(f"{what}: required field {key!r} is blank")
    return value


def opt_str(obj: dict[str, Any], key: str, what: str) -> str | None:
    """An optional string field: absent or null -> None; any other non-string fails."""
    value = obj.get(key)
    if value is None:
        return None
    if not isinstance(value, str):
        raise ParseError(f"{what}: field {key!r} must be a string or null")
    return value


def req_array(obj: dict[str, Any], key: str, what: str) -> list[Any]:
    if key not in obj:
        raise ParseError(f"{what}: required field {key!r} is missing")
    return as_array(obj[key], f"{what}.{key}")


def req_str_array(obj: dict[str, Any], key: str, what: str) -> list[str]:
    items = req_array(obj, key, what)
    for item in items:
        if not isinstance(item, str):
            raise ParseError(f"{what}.{key}: every element must be a string")
    return [str(item) for item in items]


def iso_date(text: str, what: str) -> date:
    """``2026-12-31`` or ``2026-12-31T00:00:00+00:00`` -> the date written (no tz shift)."""
    m = _ISO_DATE_RE.match(text.strip())
    if m is None:
        raise ParseError(f"{what}: not an ISO date: {text!r}")
    try:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError as exc:
        raise ParseError(f"{what}: not a calendar date: {text!r}") from exc
