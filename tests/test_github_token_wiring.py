"""``GITHUB_TOKEN`` reaches the sources that call GitHub's API, and only ``api.github.com``.

Nothing here touches the network: the sources run against saved documents through a client that
records every request. The token is a made-up value.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from advisory_runbook import cli
from advisory_runbook.cli import main
from advisory_runbook.errors import FetchError
from advisory_runbook.events import EXIT_PRODUCT_FAILED
from advisory_runbook.http import HttpResponse
from advisory_runbook.models import Product
from advisory_runbook.run import collect_one, default_registry, registry_for
from advisory_runbook.sources import SourceModule
from advisory_runbook.sources import apache as apache_source
from advisory_runbook.sources import php as php_source
from tests.fakes import NoNetwork
from tests.memory_github import MemoryGitHub
from tests.replay_client import ReplayClient

FIXTURES = Path(__file__).parent / "fixtures" / "synthetic" / "php"
NOW = datetime(2026, 11, 27, 1, 30, tzinfo=UTC)
TOKEN = "test-token-do-not-leak"
ENV: Mapping[str, str] = {"GITHUB_TOKEN": TOKEN}


def _php_client() -> ReplayClient:
    client = ReplayClient()
    client.serve(lambda u: "branches.php" in u, (FIXTURES / "php_branches.json").read_bytes())
    client.serve(
        lambda u: "releases/index.php" in u, (FIXTURES / "php_releases_v8_all.json").read_bytes()
    )
    client.serve(
        lambda u: u.startswith("https://api.github.com/"),
        (FIXTURES / "ghsa_php_src_p1.json").read_bytes(),
    )
    return client


def _authorized(client: ReplayClient) -> list[str]:
    return [u for u, headers in client.requests if "Authorization" in headers]


# -- the registry ------------------------------------------------------------------------------


class _Module:
    """A stand-in source module: records what ``fetch`` was given."""

    def __init__(self, *, takes_token: bool) -> None:
        self.takes_token = takes_token
        self.calls: list[dict[str, Any]] = []
        self.parse = lambda raw: raw

    def fetch(self, client: object, now: datetime, **kwargs: Any) -> str:
        if kwargs and not self.takes_token:
            raise TypeError("this source takes no token")
        self.calls.append(kwargs)
        return "raw"


def _fake_base(modules: dict[Product, _Module]) -> Any:
    return lambda product: modules[product]


def _fakes() -> dict[Product, _Module]:
    return {p: _Module(takes_token=p in (Product.PHP, Product.APACHE)) for p in Product}


def test_without_a_token_the_registry_is_the_base_one_untouched() -> None:
    for environ in ({}, {"GITHUB_TOKEN": ""}, {"GITHUB_TOKEN": "   "}):
        assert registry_for(environ) is default_registry


def test_the_token_is_given_to_php_and_apache_and_to_no_other_source() -> None:
    modules = _fakes()
    registry = registry_for(ENV, _fake_base(modules))
    for product in Product:
        registry(product).fetch(object(), NOW)  # type: ignore[arg-type]
    assert modules[Product.PHP].calls == [{"github_token": TOKEN}]
    assert modules[Product.APACHE].calls == [{"github_token": TOKEN}]
    assert modules[Product.NGINX].calls == [{}]
    assert modules[Product.NODE].calls == [{}]


def test_parse_is_the_one_of_the_module() -> None:
    modules = _fakes()
    registry = registry_for(ENV, _fake_base(modules))
    source: SourceModule = registry(Product.PHP)
    assert source.parse is modules[Product.PHP].parse


# -- php ---------------------------------------------------------------------------------------


def test_the_real_php_source_sends_the_token_to_api_github_com_only() -> None:
    client = _php_client()
    source = registry_for(ENV)(Product.PHP)
    source.fetch(client, NOW)
    assert _authorized(client) == [php_source.GHSA_URL]
    assert [u for u, _ in client.requests if "php.net" in u]  # php.net was read, without it


def test_without_a_token_nothing_is_sent_as_before() -> None:
    client = _php_client()
    registry_for({})(Product.PHP).fetch(client, NOW)
    assert _authorized(client) == []


@pytest.mark.parametrize("command", ["check", "release"])
def test_the_commands_that_read_the_sources_give_php_the_token(
    tmp_path: Path, command: str
) -> None:
    client = _php_client()
    out = tmp_path / "report.json"
    if command == "check":
        args = ["check", "-p", "php", "--state", str(tmp_path / "state.json"), "-o", str(out)]
    else:
        args = ["release", "-p", "php", "-v", "8.4.28", "-o", str(out)]
    main([*args, "--today", "2026-11-27"], client=client, environ=ENV)
    assert _authorized(client) == [php_source.GHSA_URL]
    assert TOKEN not in out.read_text(encoding="utf-8")


def test_the_commands_send_nothing_when_no_token_is_set(tmp_path: Path) -> None:
    client = _php_client()
    args = ["check", "-p", "php", "--state", str(tmp_path / "state.json"), "-o"]
    main([*args, str(tmp_path / "r.json"), "--today", "2026-11-27"], client=client, environ={})
    assert _authorized(client) == []


@pytest.mark.parametrize("status", [401, 403])
def test_a_refused_token_fails_the_product_and_is_not_retried_without_it(
    tmp_path: Path, status: int, capsys: pytest.CaptureFixture[str]
) -> None:
    client = _php_client()
    seen: list[tuple[str, dict[str, str]]] = []

    class Refusing:
        def get(self, url: str, *, headers: Mapping[str, str] | None = None) -> HttpResponse:
            seen.append((url, dict(headers or {})))
            if url.startswith("https://api.github.com/"):
                raise FetchError(f"{url}: HTTP {status} Forbidden")
            return client.get(url, headers=headers)

    out = tmp_path / "report.json"
    args = ["check", "-p", "php", "--state", str(tmp_path / "s.json"), "-o", str(out)]
    code = main([*args, "--today", "2026-11-27"], client=Refusing(), environ=ENV)
    assert code == EXIT_PRODUCT_FAILED
    api = [h for u, h in seen if u.startswith("https://api.github.com/")]
    assert len(api) == 1 and api[0]["Authorization"] == f"Bearer {TOKEN}"  # one try, no fallback
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["products"]["php"]["status"] == "failed"
    assert f"HTTP {status}" in report["products"]["php"]["failure_reason"]
    shown = out.read_text(encoding="utf-8") + capsys.readouterr().err
    assert TOKEN not in shown


def test_a_refused_token_is_a_failure_of_the_product_through_collect_one() -> None:
    class Refusing:
        def get(self, url: str, *, headers: Mapping[str, str] | None = None) -> HttpResponse:
            if url.startswith("https://api.github.com/"):
                raise FetchError(f"{url}: HTTP 401 Unauthorized")
            return _php_client().get(url, headers=headers)

    result = collect_one(Product.PHP, Refusing(), NOW, registry_for(ENV))
    assert result.status == "failed" and "401" in result.reason and TOKEN not in result.reason


# -- apache ------------------------------------------------------------------------------------


_ENTRY = {"path": "CVE-2026-0001.json", "type": "blob", "mode": "100644"}


class _ListingClient:
    """Serves a listing of one file and records the requests (the files are not needed here)."""

    def __init__(self, status: int | None = None) -> None:
        self.status = status
        self.requests: list[tuple[str, dict[str, str]]] = []

    def get(self, url: str, *, headers: Mapping[str, str] | None = None) -> HttpResponse:
        self.requests.append((url, dict(headers or {})))
        if self.status is not None:
            raise FetchError(f"{url}: HTTP {self.status} Unauthorized")
        body = (
            json.dumps({"truncated": False, "tree": [_ENTRY]}).encode() if "api." in url else b"{}"
        )
        return HttpResponse(url=url, status=200, body=body)


def test_apache_sends_the_token_with_the_listing_call_only() -> None:
    client = _ListingClient()
    apache_source.fetch(client, NOW, github_token=TOKEN)
    api = [(u, h) for u, h in client.requests if u == apache_source.LISTING_URL]
    assert api == [
        (
            apache_source.LISTING_URL,
            {"Accept": "application/vnd.github+json", "Authorization": f"Bearer {TOKEN}"},
        )
    ]
    assert [u for u, h in client.requests if "Authorization" in h] == [apache_source.LISTING_URL]


def test_apache_sends_no_authorization_without_a_token() -> None:
    client = _ListingClient()
    apache_source.fetch(client, NOW)
    assert client.requests[0] == (
        apache_source.LISTING_URL,
        {"Accept": "application/vnd.github+json"},
    )
    assert [u for u, h in client.requests if "Authorization" in h] == []


@pytest.mark.parametrize("status", [401, 403])
def test_apache_listing_refused_with_the_token_fails_and_is_not_repeated(status: int) -> None:
    client = _ListingClient(status)
    with pytest.raises(FetchError, match=f"HTTP {status}") as info:
        apache_source.fetch(client, NOW, github_token=TOKEN)
    assert len(client.requests) == 1
    assert TOKEN not in str(info.value)


def test_the_real_apache_source_never_sends_the_token_to_the_raw_host() -> None:
    listing = json.dumps(
        {
            "truncated": False,
            "tree": [{"path": "CVE-2026-0001.json", "type": "blob", "mode": "100644"}],
        }
    ).encode()

    class Client:
        def __init__(self) -> None:
            self.requests: list[tuple[str, dict[str, str]]] = []

        def get(self, url: str, *, headers: Mapping[str, str] | None = None) -> HttpResponse:
            self.requests.append((url, dict(headers or {})))
            return HttpResponse(url=url, status=200, body=listing if "api." in url else b"{}")

    client = Client()
    registry_for(ENV)(Product.APACHE).fetch(client, NOW)
    by_host = {u.split("/")[2]: h for u, h in client.requests}
    assert set(by_host) == {"api.github.com", "raw.githubusercontent.com"}
    assert "Authorization" in by_host["api.github.com"]
    assert "Authorization" not in by_host["raw.githubusercontent.com"]


# -- the two chains ----------------------------------------------------------------------------


@pytest.mark.parametrize("command", ["run-scheduled", "run-manual"])
def test_the_two_chains_get_a_registry_that_carries_the_token(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, command: str
) -> None:
    seen: list[Any] = []

    def capture(**kwargs: Any) -> int:
        seen.append(kwargs["services"].registry)
        return 0

    monkeypatch.setattr(
        cli, "run_scheduled" if command == "run-scheduled" else "run_manual", capture
    )
    args = [command, "--out-dir", str(tmp_path / "out")]
    args += ["--state-dir", str(tmp_path)] if command == "run-scheduled" else []
    args += [] if command == "run-scheduled" else ["--product", "php", "--version", "8.4.28"]
    assert main(args, client=NoNetwork(), api=MemoryGitHub(), notifiers=[], environ=ENV) == 0
    client = _php_client()
    seen[0](Product.PHP).fetch(client, NOW)
    assert _authorized(client) == [php_source.GHSA_URL]
