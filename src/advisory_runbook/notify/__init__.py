"""Notifications: a short summary and the Issue's URL, to every destination that is set up.

``notifiers_from_env`` is the only way the rest of the tool gets a destination. To add one,
see ``docs/notify.md`` ("Adding a destination").
"""

from __future__ import annotations

from collections.abc import Mapping

from advisory_runbook.notify import slack, webhook
from advisory_runbook.notify.base import (
    DEFAULT_TIMEOUT_SECONDS,
    Lang,
    Notice,
    NoticeKind,
    Notifier,
    NotifyError,
)

__all__ = [
    "Lang",
    "Notice",
    "NoticeKind",
    "Notifier",
    "NotifyError",
    "notifiers_from_env",
]


def notifiers_from_env(
    environ: Mapping[str, str],
    *,
    lang: Lang,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
) -> list[Notifier]:
    """The destinations whose secret is set, in a fixed order (Slack, then generic).

    An empty list is normal (nothing is sent, and that is not a failure): the e-mail from
    GitHub's own Issue notification still arrives. A value that is empty or only spaces counts
    as not set. ``lang`` has no default (a caller that forgets it
    fails instead of silently getting Japanese) and only changes the wording of the Slack text.
    """
    found: list[Notifier] = []
    slack_part = slack.from_env(environ, lang=lang, timeout=timeout)
    if slack_part is not None:
        found.append(slack_part)
    generic_part = webhook.from_env(environ, timeout=timeout)
    if generic_part is not None:
        found.append(generic_part)
    return found
