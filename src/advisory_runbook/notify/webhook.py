"""Generic webhook: a JSON object POSTed, optionally signed (``docs/notify.md`` shows the shape).

The body is built once as bytes and those exact bytes are both sent and signed, so a receiver
that hashes the raw request body gets the same value.
"""

from __future__ import annotations

import hashlib
import hmac
import json
from collections.abc import Mapping
from datetime import UTC
from typing import Any

from advisory_runbook.notify.base import DEFAULT_TIMEOUT_SECONDS, Notice, NotifyError, post

NAME = "generic"
SCHEMA_VERSION = 1
SIGNATURE_HEADER = "X-Advisory-Runbook-Signature"
SIGNATURE_PREFIX = "sha256="


def payload_of(notice: Notice) -> dict[str, Any]:
    """The JSON object. Exactly these keys, in every ``kind``."""
    generated = notice.generated_at.astimezone(UTC).isoformat(timespec="seconds")
    return {
        "schema_version": SCHEMA_VERSION,
        "kind": notice.kind,
        "event_key": notice.event_key,
        "product": notice.product,
        "version": notice.version,
        "cves": [{"id": cve_id, "severity": severity} for cve_id, severity in notice.cves],
        "needs_review": notice.needs_review,
        "issue_url": notice.issue_url,
        "generated_at": generated.replace("+00:00", "Z"),
    }


def encode_body(notice: Notice) -> bytes:
    """UTF-8, compact separators, keys in the order of ``payload_of``, non-ASCII kept as is."""
    return json.dumps(payload_of(notice), ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def sign(secret: str, body: bytes) -> str:
    """``sha256=`` + lower-case hex of HMAC-SHA256 (key: the secret as UTF-8; message: ``body``)."""
    digest = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return SIGNATURE_PREFIX + digest


class WebhookNotifier:
    name = NAME

    def __init__(
        self, url: str, *, secret: str | None = None, timeout: float = DEFAULT_TIMEOUT_SECONDS
    ) -> None:
        self._url = url
        self._secret = secret or None
        self._timeout = timeout

    def __repr__(self) -> str:  # the URL and the key are secrets
        return "WebhookNotifier()"

    def send(self, notice: Notice) -> None:
        body = encode_body(notice)
        headers = {"Content-Type": "application/json; charset=utf-8"}
        if self._secret:
            headers[SIGNATURE_HEADER] = sign(self._secret, body)
        result = post(target=NAME, url=self._url, body=body, headers=headers, timeout=self._timeout)
        if not 200 <= result.status < 300:
            raise NotifyError(f"{NAME}: HTTP {result.status}")


def from_env(environ: Mapping[str, str], *, timeout: float) -> WebhookNotifier | None:
    url = environ.get("GENERIC_WEBHOOK_URL", "").strip()
    if not url:
        return None
    secret = environ.get("GENERIC_WEBHOOK_SECRET", "").strip() or None
    return WebhookNotifier(url, secret=secret, timeout=timeout)
