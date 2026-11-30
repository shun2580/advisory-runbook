"""nginx and Apache httpd are reached through ``run`` by name, with saved documents and no network.

The nginx documents are saved copies (see ``THIRD_PARTY_NOTICES.md``); the Apache documents are
made up (``tests/fixtures/synthetic/apache/README.md``).

This is the wiring check: ``run_check`` imports ``advisory_runbook.sources.<product>``, calls its
``fetch`` with the client and its ``parse`` with the result, hands the outcome to the detection and
the state file. The "second run" tests build an older snapshot by removing one release from the
saved documents, so the newer snapshot's extra release is the only new arrival.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from datetime import UTC, date, datetime
from pathlib import Path

from advisory_runbook.models import Product
from advisory_runbook.run import run_check, run_release
from advisory_runbook.sources import apache, nginx
from tests.replay_client import ReplayClient

FIXTURES = Path(__file__).parent / "fixtures"
NOW = datetime(2026, 11, 27, 1, 30, tzinfo=UTC)
LATER = datetime(2026, 11, 27, 7, 30, tzinfo=UTC)
TODAY = date(2026, 11, 27)

NGINX_MASTER = nginx.CHANGES_URL.format(ref="master")
NGINX_STABLE = nginx.CHANGES_URL.format(ref="stable-1.30")
APACHE_NEW_CVES = ("CVE-0000-0018", "CVE-0000-0019", "CVE-0000-0020")  # all fixed in 2.4.71


def _nginx_files(*, without_latest: bool = False) -> dict[str, bytes]:
    d = FIXTURES / "nginx"
    advisories = (d / "security_advisories.xml").read_text(encoding="utf-8")
    master = (d / "changes_master.xml").read_text(encoding="utf-8")
    stable = (d / "changes_stable-1.30.xml").read_text(encoding="utf-8")
    if without_latest:  # the snapshot before 1.31.10 / 1.30.8 (CVE-2026-132779)
        advisories, n = re.subn(
            r'<item name="Excessive CPU usage in TLS 1.3[^>]*>\s*</item>\s*', "", advisories
        )
        assert n == 1
        master, n = re.subn(r'<changes ver="1\.31\.10".*?</changes>\s*', "", master, flags=re.S)
        assert n == 1
        stable, n = re.subn(r'<changes ver="1\.30\.8".*?</changes>\s*', "", stable, flags=re.S)
        assert n == 1
    return {
        nginx.ADVISORIES_URL: advisories.encode(),
        NGINX_MASTER: master.encode(),
        NGINX_STABLE: stable.encode(),
    }


def _apache_files(*, without_latest: bool = False) -> dict[str, bytes]:
    d = FIXTURES / "synthetic" / "apache"
    listing = json.loads((d / "git_tree_json_dir.json").read_bytes())
    gone = {f"{c}.json" for c in APACHE_NEW_CVES} if without_latest else set()
    listing["tree"] = [t for t in listing["tree"] if t["path"] not in gone]
    files = {apache.LISTING_URL: json.dumps(listing).encode()}
    for entry in listing["tree"]:
        name = entry["path"]
        files[apache.RAW_URL.format(name=name)] = (d / "cve_json" / name).read_bytes()
    return files


def _is(url: str) -> Callable[[str], bool]:
    return lambda u: u == url


def _client(files: dict[str, bytes]) -> ReplayClient:
    c = ReplayClient()
    for url, body in files.items():
        c.serve(_is(url), body)
    return c


def _old() -> dict[str, bytes]:
    return {**_nginx_files(without_latest=True), **_apache_files(without_latest=True)}


def _new() -> dict[str, bytes]:
    return {**_nginx_files(), **_apache_files()}


BOTH = [Product.NGINX, Product.APACHE]


def test_first_run_records_both_and_reports_nothing(tmp_path: Path) -> None:
    report = run_check(
        BOTH, client=_client(_new()), state_path=tmp_path / "s.json", now=NOW, today=TODAY
    )
    assert report.exit_code == 0
    assert report.events == ()  # first run: record only
    nginx_out, apache_out = report.products[Product.NGINX], report.products[Product.APACHE]
    assert nginx_out.status == apache_out.status == "ok"
    assert nginx_out.initialized and apache_out.initialized
    assert nginx_out.recorded_advisories == 79
    assert apache_out.recorded_advisories == 20
    assert report.state_written is True
    state = json.loads((tmp_path / "s.json").read_text(encoding="utf-8"))
    assert set(state["products"]) == {"nginx", "apache"}


def test_second_run_reports_only_the_releases_added_since(tmp_path: Path) -> None:
    state = tmp_path / "s.json"
    first = run_check(BOTH, client=_client(_old()), state_path=state, now=NOW, today=TODAY)
    assert first.exit_code == 0 and first.events == ()
    second = run_check(BOTH, client=_client(_new()), state_path=state, now=LATER, today=TODAY)
    assert second.exit_code == 0
    got = {
        (e.product, e.release.version): sorted(e.release.cve_ids)
        for e in second.events
        if e.kind == "new_release"
    }
    assert got == {
        (Product.NGINX, "1.31.10"): ["CVE-2026-132779"],
        (Product.NGINX, "1.30.8"): ["CVE-2026-132779"],
        (Product.APACHE, "2.4.71"): sorted(APACHE_NEW_CVES),
    }
    assert [e.kind for e in second.events] == ["new_release"] * 3  # nothing else is new
    third = run_check(BOTH, client=_client(_new()), state_path=state, now=LATER, today=TODAY)
    assert third.events == ()


def test_a_changed_apache_severity_is_reported_as_an_update(tmp_path: Path) -> None:
    state = tmp_path / "s.json"
    files = _new()
    run_check([Product.APACHE], client=_client(files), state_path=state, now=NOW, today=TODAY)
    url = apache.RAW_URL.format(name="CVE-0000-0016.json")
    data = json.loads(files[url])
    data["containers"]["cna"]["metrics"][0]["other"]["content"]["text"] = "important"
    files[url] = json.dumps(data, indent=2).encode()
    report = run_check(
        [Product.APACHE], client=_client(files), state_path=state, now=LATER, today=TODAY
    )
    assert [e.kind for e in report.events] == ["advisory_update"]
    (event,) = report.events
    assert event.kind == "advisory_update"
    assert event.advisory.advisory_id == "CVE-0000-0016"
    assert [(c.field, c.old, c.new) for c in event.changes] == [
        ("severity", "moderate", "important")
    ]


def test_a_broken_nginx_document_fails_nginx_and_leaves_apache_going(tmp_path: Path) -> None:
    files = _new()
    files[nginx.ADVISORIES_URL] = files[nginx.ADVISORIES_URL].replace(
        b'good="1.31.10+, 1.30.8+"', b""
    )
    state = tmp_path / "s.json"
    report = run_check(BOTH, client=_client(files), state_path=state, now=NOW, today=TODAY)
    assert report.exit_code == 2
    assert report.products[Product.NGINX].status == "failed"
    assert report.products[Product.NGINX].failure_stage == "parse"
    assert "'good' is missing" in (report.products[Product.NGINX].failure_reason or "")
    assert report.products[Product.APACHE].status == "ok"
    recorded = json.loads(state.read_text(encoding="utf-8"))["products"]
    assert set(recorded) == {"apache"}  # the failed product is not marked processed


def test_a_broken_apache_record_fails_apache_and_leaves_nginx_going(tmp_path: Path) -> None:
    files = _new()
    url = apache.RAW_URL.format(name="CVE-0000-0016.json")
    files[url] = b"<html>rate limited</html>"
    state = tmp_path / "s.json"
    report = run_check(BOTH, client=_client(files), state_path=state, now=NOW, today=TODAY)
    assert report.exit_code == 2
    assert report.products[Product.APACHE].status == "failed"
    assert report.products[Product.APACHE].failure_stage == "parse"
    assert report.products[Product.NGINX].status == "ok"
    assert set(json.loads(state.read_text(encoding="utf-8"))["products"]) == {"nginx"}


def test_an_unreachable_source_is_a_fetch_failure(tmp_path: Path) -> None:
    files = _new()
    del files[NGINX_STABLE]
    report = run_check(
        BOTH, client=_client(files), state_path=tmp_path / "s.json", now=NOW, today=TODAY
    )
    assert report.exit_code == 2
    assert report.products[Product.NGINX].failure_stage == "fetch"
    assert report.products[Product.APACHE].status == "ok"


def test_the_manual_run_reaches_an_nginx_and_an_apache_release() -> None:
    nginx_report = run_release(
        Product.NGINX, "1.30.7", client=_client(_new()), now=NOW, today=TODAY
    )
    assert nginx_report.exit_code == 0
    assert {e.product for e in nginx_report.events} == {Product.NGINX}
    apache_report = run_release(
        Product.APACHE, "2.4.69", client=_client(_new()), now=NOW, today=TODAY
    )
    assert apache_report.exit_code == 0
    assert {e.product for e in apache_report.events} == {Product.APACHE}


def test_the_manual_run_of_an_nginx_release_without_a_security_fix_gives_no_event() -> None:
    report = run_release(Product.NGINX, "1.31.8", client=_client(_new()), now=NOW, today=TODAY)
    assert report.exit_code == 0
    assert report.events == ()


def test_the_manual_run_of_an_unlisted_apache_release_is_a_failure() -> None:
    report = run_release(Product.APACHE, "2.4.70", client=_client(_new()), now=NOW, today=TODAY)
    assert report.exit_code == 2
