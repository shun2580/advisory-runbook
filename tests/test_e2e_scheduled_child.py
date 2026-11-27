"""The program the end-to-end tests of ``run-scheduled`` and ``run-manual`` start as a process.

``python -P -m tests.test_e2e_scheduled_child <spec.json> <tool arguments...>`` runs
``advisory_runbook.cli.main`` with the arguments after the spec. Two things only are replaced, and
only because the tool has no command-line way to replace them:

* **where the four sources are read from**: the saved documents of the four sources (the same
  ``ReplayClient`` the other end-to-end tests use). A URL with no saved document is a failed
  fetch; nothing here can reach the network. ``fail_products`` in the spec makes every URL of
  those products fail.
* **the clock**: ``now`` in the spec. The saved documents are of one day, and the 24-hour rules
  (the renotice) need the clock to move between two runs.

Everything else is real and comes from the process environment, as in Actions: ``claude`` is found
on ``PATH`` (the fake of ``tests/fake_claude``), the GitHub API is ``GITHUB_API_URL`` (the fake on
127.0.0.1), the notices go to ``SLACK_WEBHOOK_URL`` / ``GENERIC_WEBHOOK_URL`` (fake receivers).

``crash_at`` in the spec names a function of ``advisory_runbook.scheduled`` (``save_failures`` or
``commit_state_files``) that ends the process on the spot when called: the job dies after the
Issues and notices and before the record is saved.

After a run that ends by itself the child writes ``<spec>.done.json``: the exit code, the file the
tool was imported from (so a test can check that the tool under test is the one of this tree) and
how many documents of each product were read.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from advisory_runbook.errors import FetchError
from advisory_runbook.http import HttpResponse

#: The URLs each product is read from (``sources/*.py``); ``fail_products`` fails all of them.
SOURCE_PREFIXES: dict[str, tuple[str, ...]] = {
    "nginx": ("https://raw.githubusercontent.com/nginx/",),
    "apache": (
        "https://api.github.com/repos/apache/",
        "https://raw.githubusercontent.com/apache/",
        "https://httpd.apache.org/",
    ),
    "php": ("https://www.php.net/", "https://api.github.com/repos/php/"),
    "node": ("https://raw.githubusercontent.com/nodejs/",),
}


class SavedSources:
    """The saved documents, with the products named in ``fail_products`` always failing."""

    def __init__(self, inner: Any, fail_urls: Any) -> None:
        self._inner = inner
        self._fail = fail_urls
        self.requested: list[str] = []

    def get(self, url: str, *, headers: Mapping[str, str] | None = None) -> HttpResponse:
        self.requested.append(url)
        if self._fail(url):
            raise FetchError(f"{url}: HTTP 503 Service Unavailable")
        response: HttpResponse = self._inner.get(url, headers=headers)
        return response


def main(argv: list[str]) -> int:
    spec_path = Path(argv[0])
    spec = json.loads(spec_path.read_text(encoding="utf-8"))
    tool_args = argv[1:]

    import advisory_runbook
    import advisory_runbook.cli as cli
    from tests.test_runbook_header import _client

    fixed = datetime.fromisoformat(spec["now"]).astimezone(UTC)

    class FixedClock(datetime):
        @classmethod
        def now(cls, tz: Any = None) -> FixedClock:
            return cls.fromtimestamp(fixed.timestamp(), tz)

    vars(cli)["datetime"] = FixedClock  # the clock of the command line

    crash_at = spec.get("crash_at")
    if crash_at is not None:
        import os

        import advisory_runbook.scheduled as scheduled

        def die(*args: Any, **kwargs: Any) -> None:
            os._exit(137)  # the process is gone: nothing after this point runs, nothing is saved

        setattr(scheduled, crash_at, die)

    failing = tuple(spec.get("fail_products", ()))
    client = SavedSources(
        _client(), lambda url: any(url.startswith(SOURCE_PREFIXES[p]) for p in failing)
    )
    code = cli.main(tool_args, client=client)
    spec_path.with_suffix(".done.json").write_text(
        json.dumps(
            {
                "exit_code": code,
                "tool": advisory_runbook.__file__,
                "fetched": {
                    p: sum(1 for u in client.requested if u.startswith(prefixes))
                    for p, prefixes in SOURCE_PREFIXES.items()
                },
            }
        ),
        encoding="utf-8",
    )
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
