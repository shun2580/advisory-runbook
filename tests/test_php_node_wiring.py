"""PHP and Node.js are reached through ``run`` by name, with saved documents and no network.

The PHP documents and the Node.js schedule are made up (``tests/fixtures/synthetic/*/README.md``);
the Node.js vulnerability list is a saved copy (see ``THIRD_PARTY_NOTICES.md``).
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from pathlib import Path

from advisory_runbook.models import Product
from advisory_runbook.run import run_check, run_release
from advisory_runbook.sources import node as node_source
from tests.replay_client import ReplayClient

FIXTURES = Path(__file__).parent / "fixtures"
NOW = datetime(2026, 11, 27, 1, 30, tzinfo=UTC)
TODAY = date(2026, 11, 27)


def _client(*, node_vuln: bytes | None = None) -> ReplayClient:
    c = ReplayClient()
    php, node = FIXTURES / "synthetic" / "php", FIXTURES / "node"
    schedule = FIXTURES / "synthetic" / "node"
    c.serve(lambda u: "branches.php" in u, (php / "php_branches.json").read_bytes())
    c.serve(lambda u: "releases/index.php" in u, (php / "php_releases_v8_all.json").read_bytes())
    c.serve(
        lambda u: u.startswith("https://api.github.com/"),
        (php / "ghsa_php_src_p1.json").read_bytes(),
    )
    c.serve(
        lambda u: u == node_source.VULN_URL,
        node_vuln if node_vuln is not None else (node / "vuln_core_index.json").read_bytes(),
    )
    c.serve(lambda u: u == node_source.SCHEDULE_URL, (schedule / "schedule.json").read_bytes())
    return c


def test_run_check_first_run_records_php_and_node_and_reports_nothing(tmp_path: Path) -> None:
    report = run_check(
        [Product.PHP, Product.NODE],
        client=_client(),
        state_path=tmp_path / "state.json",
        now=NOW,
        today=TODAY,
    )
    assert report.exit_code == 0
    assert report.events == ()  # first run: record only
    assert report.products[Product.PHP].status == "ok"
    assert report.products[Product.PHP].initialized is True
    assert report.products[Product.NODE].status == "ok"
    assert report.products[Product.NODE].initialized is True
    assert report.state_written is True


def test_a_broken_node_document_fails_node_and_leaves_php_going(tmp_path: Path) -> None:
    report = run_check(
        [Product.PHP, Product.NODE],
        client=_client(node_vuln=b'{"1": {"cve": []}}'),
        state_path=tmp_path / "state.json",
        now=NOW,
        today=TODAY,
    )
    assert report.exit_code == 2
    assert report.products[Product.NODE].status == "failed"
    assert report.products[Product.NODE].failure_stage == "parse"
    assert report.products[Product.PHP].status == "ok"


def test_the_manual_run_reaches_a_php_release() -> None:
    report = run_release(Product.PHP, "8.4.28", client=_client(), now=NOW, today=TODAY)
    assert report.exit_code == 0
    assert len(report.events) >= 1
    assert {e.product for e in report.events} == {Product.PHP}
