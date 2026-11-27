"""A small world for the tests of ``run-scheduled`` and ``run-manual``: fake sources that can be
changed between runs, a GitHub that lives in memory, a fake skill, and the folder of the record.

Nothing here starts a real ``claude``, reaches GitHub or Slack, or uses the network.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import timedelta
from pathlib import Path

from advisory_runbook.cli import main
from advisory_runbook.failures import Failures, load_failures
from advisory_runbook.issues import markers
from advisory_runbook.models import Product, Severity
from advisory_runbook.notify import Notifier, notifiers_from_env
from advisory_runbook.runbook.claude import ClaudeError
from advisory_runbook.state import State, load_state
from tests.factories import advisory, release, success
from tests.fake_webhook import FakeWebhook
from tests.fakes import FakeRegistry, NoNetwork
from tests.memory_github import MemoryGitHub
from tests.runbook_helpers import TEXT_B, FakeClaude, components, fails

LOGIN: Mapping[str, str] = {"CLAUDE_CODE_OAUTH_TOKEN": "test-token"}
NGINX_KEY = "nginx:release:1.2.5"
PHP_KEY = "php:release:1.2.5"
DAY = timedelta(hours=24)


def nginx_new_cve_key() -> str:
    return "nginx:cve:CVE-2026-100009"


class World:
    """Sources, GitHub, the skill and the record folder for one test."""

    def __init__(self, tmp: Path) -> None:
        self.tmp = tmp
        self.state_dir = tmp / "record"
        self.gh = MemoryGitHub()
        self.claude = FakeClaude()
        self.reg = FakeRegistry()
        self.runs = 0
        self.out_dir = tmp / "out0"
        self.serve()

    # -- what the sources say -----------------------------------------------------------------

    def serve(
        self,
        *,
        nginx_new: bool = False,
        php_new: bool = False,
        nginx_severity: Severity = Severity.HIGH,
        new_cve: bool = False,
        php_error: Exception | None = None,
    ) -> None:
        """Four products, each with release 1.2.4. ``nginx_new`` / ``php_new`` add release 1.2.5
        (a new event); ``nginx_severity`` changes the severity of nginx's first advisory after
        the first run (an ``advisory_update`` event); ``new_cve`` adds an advisory to the
        recorded release 1.2.4 (a ``new_cve`` event); ``php_error`` makes php fail to be read."""
        self.reg = FakeRegistry()
        for p in Product:
            base = advisory(
                f"CVE-2026-1{len(p.value)}0001",
                product=p,
                fixed=("1.2.4",),
                severity=nginx_severity if p is Product.NGINX else Severity.HIGH,
            )
            advs = [base]
            rels = [release("1.2.4", product=p, advisories=(base,))]
            if (p is Product.NGINX and nginx_new) or (p is Product.PHP and php_new):
                extra = advisory(
                    "CVE-2026-100002" if p is Product.NGINX else "CVE-2026-100003",
                    product=p,
                    fixed=("1.2.5",),
                    text=TEXT_B,
                )
                advs.append(extra)
                rels.append(release("1.2.5", product=p, advisories=(extra,)))
            if p is Product.NGINX and new_cve:
                advs.append(advisory("CVE-2026-100009", product=p, fixed=("1.2.4",), text=TEXT_B))
            if p is Product.PHP and php_error is not None:
                self.reg.serve(p, php_error)
            else:
                self.reg.serve(p, success(p, releases=tuple(rels), advisories=tuple(advs)))

    def skill_fails(self, reason: str = "the skill failed") -> None:
        self.claude = FakeClaude(fails(ClaudeError(reason)))

    def skill_works(self) -> None:
        self.claude = FakeClaude()

    # -- running ------------------------------------------------------------------------------

    def _next_out(self) -> Path:
        self.runs += 1
        self.out_dir = self.tmp / f"out{self.runs}"
        return self.out_dir

    def scheduled(
        self,
        *,
        environ: Mapping[str, str] = LOGIN,
        notifiers: Sequence[Notifier] = (),
        lang: str = "ja",
    ) -> int:
        out = self._next_out()
        return main(
            [
                "run-scheduled",
                "--state-dir",
                str(self.state_dir),
                "--out-dir",
                str(out),
                "--lang",
                lang,
            ],
            client=NoNetwork(),
            registry=self.reg,
            components=components(self.claude),
            api=self.gh,
            notifiers=list(notifiers),
            environ=environ,
        )

    def manual(
        self,
        product: str = "nginx",
        version: str = "1.2.5",
        *,
        environ: Mapping[str, str] = LOGIN,
        notifiers: Sequence[Notifier] = (),
        lang: str = "ja",
    ) -> int:
        out = self._next_out()
        return main(
            [
                "run-manual",
                "--product",
                product,
                "--version",
                version,
                "--out-dir",
                str(out),
                "--lang",
                lang,
            ],
            client=NoNetwork(),
            registry=self.reg,
            components=components(self.claude),
            api=self.gh,
            notifiers=list(notifiers),
            environ=environ,
        )

    # -- looking -------------------------------------------------------------------------------

    def state(self) -> State:
        return load_state(self.state_dir / "state.json")

    def failures(self) -> Failures:
        return load_failures(self.state_dir / "failures.json")

    def recorded_releases(self, product: Product) -> set[str]:
        record = self.state().products.get(product)
        return set(record.releases) if record is not None else set()

    def issue_numbers(self, label: str) -> list[int]:
        return sorted(n for n, s in self.gh.issues.items() if label in s.labels)

    def runbook_issues(self) -> list[int]:
        return self.issue_numbers("advisory-runbook")

    def failure_issues(self) -> list[int]:
        return self.issue_numbers("advisory-runbook-failure")

    def seed_event_issue(self, event_key: str) -> int:
        """An Issue as an earlier run (or a person) left it: the mark of ``event_key`` in it."""
        return self.gh.seed(f"{markers.event_key_mark(event_key)}\n\nmade earlier\n")


def hook_notifiers(
    hook: FakeWebhook, *, slack: bool = True, generic: bool = True
) -> list[Notifier]:
    """The real notifiers, pointed at the fake receiver (127.0.0.1)."""
    env: dict[str, str] = {}
    if slack:
        env["SLACK_WEBHOOK_URL"] = hook.url("/slack")
    if generic:
        env["GENERIC_WEBHOOK_URL"] = hook.url("/generic")
    return notifiers_from_env(env, lang="ja")
