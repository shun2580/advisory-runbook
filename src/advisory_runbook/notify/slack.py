"""Slack Incoming Webhook (``docs/notify.md`` has the checked facts and their sources).

One JSON object ``{"text": "..."}`` is POSTed. The text is a short summary and the Issue's
URL; nothing from the runbook body is sent. Every piece of text that comes from a source or
from Claude (the title, the product, a CVE's severity word) is escaped for ``&``, ``<`` and
``>`` first, because Slack treats those three as control characters (so ``<!channel>`` or
``<@U123>`` in a title cannot become a mention).
"""

from __future__ import annotations

import json
import re
from collections import Counter
from collections.abc import Mapping

from advisory_runbook.issues.layout import TITLE_PREFIX
from advisory_runbook.models import Severity
from advisory_runbook.notify.base import (
    DEFAULT_TIMEOUT_SECONDS,
    Lang,
    Notice,
    NoticeKind,
    NotifyError,
    post,
)

NAME = "slack"
#: The title is cut here (with a visible ``…``); everything else in the text is short and fixed.
MAX_TITLE_CHARS = 300
#: The ``text`` field is documented as best under 4,000 characters (section blocks: 3,000).
#: A message that would pass this is refused, not cut.
MAX_TEXT_CHARS = 3000
#: Slack's own error words are lower snake case; only such a word is ever repeated in an error.
_ERROR_WORD = re.compile(r"^[a-z][a-z_]{0,59}$")
#: The prefix on the first line of every message: the same constant as the Issue title prefix.
_PREFIX = TITLE_PREFIX

_HEADER: dict[Lang, dict[NoticeKind, str]] = {
    "ja": {
        "issue_created": "手順書の Issue を作成しました",
        "update_commented": "アドバイザリの更新を Issue のコメントに追記しました",
        "failure_issue": "失敗用の Issue を作成しました",
        "failure_renotify": "失敗が 24 時間以上続いています(再通知)",
    },
    "en": {
        "issue_created": "A runbook issue was created",
        "update_commented": "An advisory update was added as an issue comment",
        "failure_issue": "A failure issue was created",
        "failure_renotify": "A failure has continued for over 24 hours (reminder)",
    },
}
_WORDS: dict[Lang, dict[str, str]] = {
    "ja": {
        "product": "製品",
        "cve": "CVE",
        "count": "{n} 件",
        "no_severity": "深刻度の記載なし",
        "needs_review": "要確認",
        "yes": "あり",
        "no": "なし",
        "issue": "Issue",
        "sep": "・",
        "open": "(",
        "close": ")",
    },
    "en": {
        "product": "Product",
        "cve": "CVEs",
        "count": "{n}",
        "no_severity": "no severity published",
        "needs_review": "Needs review",
        "yes": "yes",
        "no": "no",
        "issue": "Issue",
        "sep": ", ",
        "open": " (",
        "close": ")",
    },
}
_SEVERITY_ORDER = {s.value: i for i, s in enumerate(Severity)}
#: Kinds that describe one release or advisory (the rest are about failures).
_ABOUT_AN_ADVISORY: frozenset[NoticeKind] = frozenset({"issue_created", "update_commented"})


def escape_text(text: str) -> str:
    """Escape the three characters Slack parses (``&`` first, so it is not doubled)."""
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _one_line(text: str, limit: int) -> str:
    flat = " ".join(text.split())
    return flat if len(flat) <= limit else flat[: limit - 1] + "…"


def severity_breakdown(cves: tuple[tuple[str, str | None], ...]) -> list[tuple[str | None, int]]:
    """Count CVEs per severity word: known words in source order, then others, then none."""
    counts: Counter[str | None] = Counter(sev for _id, sev in cves)

    def order(word: str | None) -> tuple[int, int, str]:
        if word is None:
            return (2, 0, "")
        if word in _SEVERITY_ORDER:
            return (0, _SEVERITY_ORDER[word], word)
        return (1, 0, word)

    return [(word, counts[word]) for word in sorted(counts, key=order)]


def build_text(notice: Notice, lang: Lang) -> str:
    """The message text, already escaped. Raises ``NotifyError`` if it is too long."""
    w = _WORDS[lang]
    lines = [f"{_PREFIX} {_HEADER[lang][notice.kind]}"]
    # The header already carries the prefix; an Issue title that starts with it is shown without it.
    title = _one_line(notice.title, MAX_TITLE_CHARS).removeprefix(f"{_PREFIX} ")
    lines.append(escape_text(title))
    if notice.product:
        subject = notice.product if not notice.version else f"{notice.product} {notice.version}"
        lines.append(f"{w['product']}: {escape_text(_one_line(subject, MAX_TITLE_CHARS))}")
    if notice.kind in _ABOUT_AN_ADVISORY:
        parts = [
            f"{escape_text(word) if word else w['no_severity']} {n}"
            for word, n in severity_breakdown(notice.cves)
        ]
        detail = f"{w['open']}{w['sep'].join(parts)}{w['close']}" if parts else ""
        lines.append(f"{w['cve']}: {w['count'].format(n=len(notice.cves))}{detail}")
        lines.append(f"{w['needs_review']}: {w['yes'] if notice.needs_review else w['no']}")
    lines.append(f"{w['issue']}: {escape_text(notice.issue_url)}")
    text = "\n".join(lines)
    if len(text) > MAX_TEXT_CHARS:
        raise NotifyError(f"{NAME}: the message is longer than {MAX_TEXT_CHARS} characters")
    return text


class SlackNotifier:
    name = NAME

    def __init__(self, url: str, *, lang: Lang, timeout: float = DEFAULT_TIMEOUT_SECONDS) -> None:
        self._url = url
        self._lang: Lang = lang
        self._timeout = timeout

    def __repr__(self) -> str:  # the URL is a secret
        return "SlackNotifier()"

    def send(self, notice: Notice) -> None:
        body = json.dumps({"text": build_text(notice, self._lang)}, ensure_ascii=False).encode()
        result = post(
            target=NAME,
            url=self._url,
            body=body,
            headers={"Content-Type": "application/json; charset=utf-8"},
            timeout=self._timeout,
        )
        if 200 <= result.status < 300:
            return
        message = f"{NAME}: HTTP {result.status}"
        word = result.body.decode("utf-8", errors="replace").strip()
        if _ERROR_WORD.match(word):
            message += f" ({word})"
        raise NotifyError(message)


def from_env(environ: Mapping[str, str], *, lang: Lang, timeout: float) -> SlackNotifier | None:
    url = environ.get("SLACK_WEBHOOK_URL", "").strip()
    return SlackNotifier(url, lang=lang, timeout=timeout) if url else None
