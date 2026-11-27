"""Build a ``Notice`` for tests (every field has a plain default; override what matters)."""

from __future__ import annotations

from datetime import UTC, datetime

from advisory_runbook.notify.base import Lang, Notice, NoticeKind

ISSUE_URL = "https://github.com/example/repo/issues/12"


def make_notice(
    *,
    kind: NoticeKind = "issue_created",
    event_key: str | None = "nginx:release:1.30.3",
    product: str | None = "nginx",
    version: str | None = "1.30.3",
    title: str = "nginx 1.30.3 security release",
    cves: tuple[tuple[str, str | None], ...] = (("CVE-2026-0001", None), ("CVE-2026-0002", None)),
    needs_review: bool = False,
    issue_url: str = ISSUE_URL,
    generated_at: datetime | None = None,
    lang: Lang = "en",
) -> Notice:
    return Notice(
        kind=kind,
        event_key=event_key,
        product=product,
        version=version,
        title=title,
        cves=cves,
        needs_review=needs_review,
        issue_url=issue_url,
        generated_at=generated_at or datetime(2026, 11, 27, 6, 30, 0, tzinfo=UTC),
        lang=lang,
    )
