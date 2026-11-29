"""The definitions of the judgment tests are sound. None of this calls Docker.

These are ordinary tests. The containers themselves are run by hand (``run.py``,
``docs/judgment-tests.md``), never from here.
"""

from __future__ import annotations

import re
from collections import defaultdict
from datetime import UTC, datetime
from functools import cache
from pathlib import Path

import pytest

from advisory_runbook.sources import apache, nginx, node, php
from tests.judgment.cases import (
    CASES,
    EXPECTATIONS,
    IMAGES,
    LABEL,
    LEFT_OUT,
    NAME_PREFIX,
    SOURCES,
)
from tests.judgment.run import DOCKER_DIR, docker_args, write_reason
from tests.test_nginx_apache_wiring import _apache_files, _client, _nginx_files
from tests.test_php_node_wiring import _client as _php_node_client

ROOT = Path(__file__).resolve().parents[2]
DOC = ROOT / "docs" / "judgment-tests.md"
NOW = datetime(2026, 11, 27, 1, 30, tzinfo=UTC)
DIGEST = re.compile(r"^sha256:[0-9a-f]{64}$")
VERDICT_WORD = {"applicable": "該当", "not_applicable": "対象外"}


def _squash(text: str) -> str:
    return re.sub(r"\s+", " ", text)


@cache
def _saved_advisories() -> dict[tuple[str, str], str]:
    """(product, advisory id) -> the saved official text, read the way the tool reads it."""
    sources = {
        "nginx": (nginx, _client(_nginx_files())),
        "apache": (apache, _client(_apache_files())),
        "php": (php, _php_node_client()),
        "node": (node, _php_node_client()),
    }
    out: dict[tuple[str, str], str] = {}
    for product, (module, client) in sources.items():
        parsed = module.parse(module.fetch(client, NOW))
        for advisory in parsed.advisories:
            out[(product, advisory.advisory_id)] = advisory.evidence_text or ""
    return out


# --- images and containers -------------------------------------------------------------------


def test_every_image_is_pinned_by_a_digest() -> None:
    assert set(IMAGES) == {"nginx", "apache", "php", "node"}
    for image in IMAGES.values():
        assert DIGEST.match(image.digest), image
        assert image.reference == f"{image.repo}@{image.digest}"


def test_cases_use_a_known_product_and_unique_names() -> None:
    assert {c.product for c in CASES} == set(IMAGES)
    assert len({c.case_id for c in CASES}) == len(CASES)
    assert len({c.container for c in CASES}) == len(CASES)
    assert len({c.image_name for c in CASES}) == len(CASES)
    for case in CASES:
        assert case.container.startswith(f"{NAME_PREFIX}-")
        assert case.image_name.startswith(f"{NAME_PREFIX}/")


@pytest.mark.parametrize("case", CASES, ids=lambda c: c.case_id)
def test_a_container_is_started_without_network_ports_mounts_or_privilege(case) -> None:  # type: ignore[no-untyped-def]
    args = docker_args("run", case)
    assert args[:3] == ["docker", "run", "--detach"]
    i = args.index("--network")
    assert args[i + 1] == "none"
    assert args.count("--network") == 1
    assert "--label" in args and LABEL in args
    assert args[args.index("--name") + 1] == case.container
    banned = {
        "-p",
        "-P",
        "--publish",
        "--publish-all",
        "-v",
        "--volume",
        "--mount",
        "--privileged",
        "--pid",
        "--ipc",
        "--uts",
        "--userns",
        "--cap-add",
        "--device",
        "--add-host",
        "--link",
        "--net",
        "--env",
        "-e",
        "--env-file",
    }
    assert not banned & set(args), banned & set(args)
    assert not any(a.startswith(("--network=", "--net=", "--publish=")) for a in args)
    assert "--security-opt" in args
    # The image is the one built here, never a registry reference.
    assert case.image_name in args
    assert all("@sha256:" not in a for a in args)


@pytest.mark.parametrize("case", CASES, ids=lambda c: c.case_id)
def test_a_build_takes_the_pinned_base_and_no_network(case) -> None:  # type: ignore[no-untyped-def]
    args = docker_args("build", case)
    assert args[args.index("--network") + 1] == "none"
    assert f"BASE={IMAGES[case.product].reference}" in args
    assert f"VARIANT={case.variant}" in args
    assert args[-1] == str(DOCKER_DIR / case.product)
    assert (DOCKER_DIR / case.product / "Dockerfile").is_file()


def test_each_dockerfile_builds_only_from_the_pinned_base() -> None:
    for product in IMAGES:
        text = (DOCKER_DIR / product / "Dockerfile").read_text(encoding="utf-8")
        froms = [ln for ln in text.splitlines() if ln.startswith("FROM ")]
        assert froms == ["FROM ${BASE}"], (product, froms)
        assert "ARG BASE" in text and "ARG VARIANT" in text
        assert not re.search(r"^(EXPOSE|ADD)\b", text, flags=re.M), product


def test_a_start_command_of_node_is_the_permission_flags_the_expectations_assume() -> None:
    by_id = {c.case_id: c.command for c in CASES}
    assert "--allow-fs-write" not in " ".join(by_id["node-read"])
    assert "--allow-fs-read=/app" in by_id["node-read"]
    assert any(a.startswith("--allow-fs-write=") for a in by_id["node-rw"])
    assert any(a.startswith("--allow-fs-read=") for a in by_id["node-rw"])
    assert not any(a.startswith("--") for a in by_id["node-plain"])
    for name in ("node-read", "node-rw"):
        assert "--experimental-permission" in by_id[name]


def test_the_configurations_have_what_the_expectations_say() -> None:
    nginx_a = (DOCKER_DIR / "nginx" / "a.conf").read_text(encoding="utf-8")
    nginx_b = (DOCKER_DIR / "nginx" / "b.conf").read_text(encoding="utf-8")
    assert "ignore_invalid_headers off;" in nginx_a
    assert re.search(r"large_client_header_buffers\s+\d+\s+1m;", nginx_a)
    assert "grpc_pass" in nginx_a
    assert not re.search(r"charset", nginx_a.replace("# ", "#").split("http {")[1])
    assert "ignore_invalid_headers" not in nginx_b.split("http {")[1]
    assert re.search(r"large_client_header_buffers\s+\d+\s+1m;", nginx_b)
    assert "grpc_pass" in nginx_b
    assert re.search(r"charset_map\s+koi8-r\s+utf-8\s*\{", nginx_b)
    assert "charset koi8-r;" in nginx_b and "source_charset utf-8;" in nginx_b

    apache = (DOCKER_DIR / "apache" / "Dockerfile").read_text(encoding="utf-8")
    assert "Require all denied/Require all granted" in apache  # variant a only
    assert "LoadModule http2_module" in apache and "Protocols h2 h2c http/1.1" in apache
    php_text = (DOCKER_DIR / "php" / "Dockerfile").read_text(encoding="utf-8")
    assert "catch_workers_output = ${VARIANT}" in php_text


# --- expectations ----------------------------------------------------------------------------


def test_each_cve_has_one_configuration_that_applies_and_one_that_does_not() -> None:
    verdicts: dict[str, set[str]] = defaultdict(set)
    for e in EXPECTATIONS:
        verdicts[e.cve].add(e.verdict)
    assert set(verdicts) == {s.cve for s in SOURCES}
    for cve, seen in verdicts.items():
        assert seen == {"applicable", "not_applicable"}, cve


def test_each_expectation_names_a_case_of_the_same_product_once() -> None:
    cases = {c.case_id: c for c in CASES}
    products = {s.cve: s.product for s in SOURCES}
    pairs = [(e.cve, e.case_id) for e in EXPECTATIONS]
    assert len(pairs) == len(set(pairs))
    for e in EXPECTATIONS:
        assert e.case_id in cases, e
        assert cases[e.case_id].product == products[e.cve], e
        assert e.reason.strip()
    # every container is used by at least one expectation
    assert {e.case_id for e in EXPECTATIONS} == set(cases)


def test_left_out_cves_are_not_expected() -> None:
    assert not set(LEFT_OUT) & {e.cve for e in EXPECTATIONS}
    assert all(reason.strip() for reason in LEFT_OUT.values())


def test_every_quote_is_in_the_saved_official_text() -> None:
    saved = _saved_advisories()
    for source in SOURCES:
        text = _squash(saved[(source.product, source.advisory_id)])
        assert source.url.startswith("https://")
        assert source.quotes
        for quote in source.quotes:
            assert _squash(quote) in text, (source.cve, quote)


# --- the document ----------------------------------------------------------------------------


def _doc_verdicts() -> dict[tuple[str, str], str]:
    """(cve, container) -> the verdict word, read from the expectation tables of the document."""
    found: dict[tuple[str, str], str] = {}
    cve = ""
    for line in DOC.read_text(encoding="utf-8").splitlines():
        heading = re.fullmatch(r"\*\*(CVE-\d{4}-\d{4,})\*\*", line.strip())
        if heading:
            cve = heading.group(1)
            continue
        if line.startswith("#"):
            cve = ""
        row = re.match(r"\| `([a-z0-9-]+)` \| \*\*(該当|対象外)\*\* \|", line)
        if row and cve:
            found[(cve, row.group(1))] = row.group(2)
    return found


def test_the_document_states_the_same_expectations_as_the_definitions() -> None:
    expected = {(e.cve, e.case_id): VERDICT_WORD[e.verdict] for e in EXPECTATIONS}
    assert _doc_verdicts() == expected


def test_the_document_names_every_cve_container_and_digest() -> None:
    text = DOC.read_text(encoding="utf-8")
    for source in SOURCES:
        assert source.cve in text
        assert source.url in text
        for quote in source.quotes:
            assert _squash(quote) in _squash(text), (source.cve, quote)
    for case in CASES:
        assert f"`{case.case_id}`" in text
    for image in IMAGES.values():
        assert image.digest in text
    for cve in LEFT_OUT:
        assert cve in text


# --- the refusal of commands that write ------------------------------------------------------


@pytest.mark.parametrize(
    "command",
    [
        "nginx -V",
        "nginx -T | grep -n ignore_invalid_headers",
        "apachectl -M 2>/dev/null",
        "php-fpm -tt 2>&1 | grep catch_workers_output",
        "cat /proc/1/cmdline | tr '\\0' ' '",
        "node -p process.versions",
        "grep -rn 'Require all' /usr/local/apache2/conf",
        "ls -l /etc/nginx",
        "ps aux > /dev/null",
    ],
)
def test_read_only_commands_are_not_refused(command: str) -> None:
    assert write_reason(command) is None


@pytest.mark.parametrize(
    "command",
    [
        "nginx -T > /tmp/out.txt",
        "nginx -T >> /tmp/out.txt",
        "nginx -T | tee /tmp/out.txt",
        "sed -i 's/off/on/' /etc/nginx/nginx.conf",
        "sed -n -i 1p /etc/hosts",
        "rm /tmp/x",
        "echo a; touch /tmp/x",
        "cd /tmp && mkdir y",
        "chmod 600 /etc/nginx/nginx.conf",
        "kill 1",
    ],
)
def test_commands_that_write_are_refused(command: str) -> None:
    assert write_reason(command) is not None
