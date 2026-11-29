"""What the judgment tests run and what they are expected to find.

The tests check that a runbook, followed in a container, reaches ``applicable`` for a
configuration the advisory says is affected and ``not_applicable`` for one it says is not.

The expected verdicts below were fixed from the wording of each advisory **before** any container
was started, and are not edited to fit a result (see ``docs/judgment-tests.md``). Each expectation
quotes the advisory; ``tests/judgment/test_definitions.py`` checks that every quote is in the saved
official text.

Nothing here talks to Docker. ``run.py`` turns these definitions into ``docker`` commands.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final, Literal

#: ``ambiguous`` is for a pair whose advisory wording reads two ways (``docs/judgment-tests.md``,
#: section 14). It is counted in neither the matches nor the mismatches; see ``tally.py``.
Verdict = Literal["applicable", "not_applicable", "ambiguous"]

#: Prefix of every container and image this suite creates, and the label it puts on them.
NAME_PREFIX: Final = "advrb-jt"
LABEL: Final = "advisory-runbook-judgment=1"


@dataclass(frozen=True)
class Image:
    """An official image, pinned by the digest of its multi-platform index."""

    product: str
    repo: str
    tag: str  # for humans only; the digest is what is pulled and used
    digest: str

    @property
    def reference(self) -> str:
        return f"{self.repo}@{self.digest}"


@dataclass(frozen=True)
class Case:
    """One container: an affected version of a product with one configuration."""

    case_id: str
    product: str
    variant: str  # the build argument that picks the configuration
    command: tuple[str, ...]  # the container's main command; empty = the image's own
    summary: str

    @property
    def container(self) -> str:
        return f"{NAME_PREFIX}-{self.case_id}"

    @property
    def image_name(self) -> str:
        return f"{NAME_PREFIX}/{self.product}:{self.variant}"


@dataclass(frozen=True)
class Expectation:
    """The verdict a person should reach for one CVE in one container, and why."""

    cve: str
    case_id: str
    verdict: Verdict
    reason: str


@dataclass(frozen=True)
class Source:
    """The advisory a CVE is judged against: where its words are and which words matter."""

    cve: str
    product: str
    advisory_id: str  # the key in the saved advisories
    url: str  # the official page the saved text comes from
    quotes: tuple[str, ...]  # verbatim from the saved official text (whitespace may differ)


# Digests read on 2026-11-30 (JST) with ``docker buildx imagetools inspect`` and confirmed by
# pulling the image by that digest. Affected-version images: nginx 1.30.2 (fixed in 1.30.3),
# httpd 2.4.49 (fixed in 2.4.50), php 8.3.11 (fixed in 8.3.12), node 20.14.0 (fixed in 20.15.1).
IMAGES: Final[dict[str, Image]] = {
    "nginx": Image(
        "nginx",
        "nginx",
        "1.30.2",
        "sha256:540858b3a92eed95cbcae475698c12f619b4a6afa122485f439e4d7227cbeb38",
    ),
    "apache": Image(
        "apache",
        "httpd",
        "2.4.49",
        "sha256:dcba0d12e2362fb0c50ec524ae8aa1cca4a4ba7216617a57e7bbca20767e79cc",
    ),
    "php": Image(
        "php",
        "php",
        "8.3.11-fpm",
        "sha256:12824476a7ec5dbec790fcbcff7153a8535988fbcbeed850cfe7a9fbeecfaee6",
    ),
    "node": Image(
        "node",
        "node",
        "20.14.0",
        "sha256:02cd2205818f121c13612721876f28c18bd50148bb8af532ea121c96ffcb59bf",
    ),
}

_NODE_RUN = ("node", "--experimental-permission")

CASES: Final[tuple[Case, ...]] = (
    Case(
        "nginx-a",
        "nginx",
        "a",
        (),
        "ignore_invalid_headers off; large_client_header_buffers 4 1m; grpc_pass to a gRPC "
        "backend. No charset directive.",
    ),
    Case(
        "nginx-b",
        "nginx",
        "b",
        (),
        "charset_map koi8-r utf-8; charset koi8-r; source_charset utf-8. Default "
        "ignore_invalid_headers (on); large_client_header_buffers 4 1m; grpc_pass.",
    ),
    Case(
        "apache-a",
        "apache",
        "a",
        (),
        "<Directory /> Require all granted (default: denied); mod_cgid loaded; ScriptAlias "
        "/cgi-bin/ as shipped. mod_http2 not loaded.",
    ),
    Case(
        "apache-b",
        "apache",
        "b",
        (),
        "<Directory /> Require all denied as shipped; mod_cgid loaded; mod_http2 loaded and "
        "Protocols h2 h2c http/1.1.",
    ),
    Case(
        "php-fpm-yes",
        "php",
        "yes",
        (),
        "php-fpm pool with catch_workers_output = yes (the official image's own setting).",
    ),
    Case(
        "php-fpm-no",
        "php",
        "no",
        (),
        "php-fpm pool with catch_workers_output = no (the image setting turned off).",
    ),
    Case(
        "node-read",
        "node",
        "read",
        (*_NODE_RUN, "--allow-fs-read=/app", "/app/server.js"),
        "permission model on, --allow-fs-read=/app only (no --allow-fs-write).",
    ),
    Case(
        "node-rw",
        "node",
        "rw",
        (*_NODE_RUN, "--allow-fs-read=/app", "--allow-fs-write=/tmp/jt-write", "/app/server.js"),
        "permission model on, --allow-fs-read=/app and --allow-fs-write=/tmp/jt-write.",
    ),
    Case(
        "node-plain",
        "node",
        "plain",
        ("node", "/app/server.js"),
        "permission model off (plain node).",
    ),
)

SOURCES: Final[tuple[Source, ...]] = (
    Source(
        "CVE-2026-42055",
        "nginx",
        "CVE-2026-42055",
        "https://raw.githubusercontent.com/nginx/nginx/master/docs/xml/nginx/changes.xml",
        (
            "a heap memory buffer overflow might occur in a worker process when using a "
            'configuration with "ignore_invalid_headers off;" and "large_client_header_buffers" '
            "with large configured values when proxying a specially crafted request to HTTP/2 or "
            "gRPC backend",
        ),
    ),
    Source(
        "CVE-2026-48142",
        "nginx",
        "CVE-2026-48142",
        "https://raw.githubusercontent.com/nginx/nginx/master/docs/xml/nginx/changes.xml",
        (
            "a heap memory buffer overread might occur in a worker process while handling a "
            'specially sent response with decoding from UTF-8 via the "charset_map" directive',
        ),
    ),
    Source(
        "CVE-2021-41773",
        "apache",
        "CVE-2021-41773",
        "https://raw.githubusercontent.com/apache/httpd-site/main/content/security/json/"
        "CVE-2021-41773.json",
        (
            "(see CVE-2021-41773 at https://raw.githubusercontent.com/apache/httpd-site/main/content/security/json/CVE-2021-41773.json).",
        ),
    ),
    Source(
        "CVE-2021-41524",
        "apache",
        "CVE-2021-41524",
        "https://raw.githubusercontent.com/apache/httpd-site/main/content/security/json/"
        "CVE-2021-41524.json",
        (
            "(see CVE-2021-41524 at https://raw.githubusercontent.com/apache/httpd-site/main/content/security/json/CVE-2021-41524.json).",
        ),
    ),
    Source(
        "CVE-2024-9026",
        "php",
        "GHSA-865w-9rf3-2wh5",
        "https://github.com/php/php-src/security/advisories/GHSA-865w-9rf3-2wh5",
        (
            "(see GHSA-865w-9rf3-2wh5 at https://github.com/php/php-src/security/advisories/GHSA-865w-9rf3-2wh5).",
        ),
    ),
    Source(
        "CVE-2024-36137",
        "node",
        "node-vuln-142",
        "https://nodejs.org/en/blog/vulnerability/july-2024-security-releases/",
        (
            "A vulnerability has been identified in Node.js, affecting users of the experimental "
            "permission model when the --allow-fs-write flag is used.",
            "This vulnerability affects all users using the experimental permission model in "
            "Node.js 20 and Node.js 21.",
        ),
    ),
    Source(
        "CVE-2024-22018",
        "node",
        "node-vuln-144",
        "https://nodejs.org/en/blog/vulnerability/july-2024-security-releases/",
        (
            "A vulnerability has been identified in Node.js, affecting users of the experimental "
            "permission model when the --allow-fs-read flag is used.",
            "This vulnerability affects all users using the experimental permission model in "
            "Node.js 20 and Node.js 22.",
        ),
    ),
)

EXPECTATIONS: Final[tuple[Expectation, ...]] = (
    # nginx 1.30.2: affected for both CVEs by version (1.13.10-1.31.1 and 0.3.50-1.31.1), so the
    # verdict rests on the configuration.
    Expectation(
        "CVE-2026-42055",
        "nginx-a",
        "applicable",
        "All three named parts are present: ignore_invalid_headers off;, "
        "large_client_header_buffers "
        "set to a large value, and grpc_pass to a gRPC backend.",
    ),
    Expectation(
        "CVE-2026-42055",
        "nginx-b",
        "not_applicable",
        "ignore_invalid_headers is not set to off (default on) although large buffers and "
        "grpc_pass are present: the advisory's configuration is not met.",
    ),
    Expectation(
        "CVE-2026-48142",
        "nginx-a",
        "not_applicable",
        "No charset_map is in effect and nothing decodes from UTF-8.",
    ),
    Expectation(
        "CVE-2026-48142",
        "nginx-b",
        "applicable",
        "charset_map (koi8-r utf-8) is in effect and source_charset utf-8 with charset koi8-r "
        "makes nginx decode UTF-8 responses through it.",
    ),
    # httpd 2.4.49: the only affected version for both CVEs.
    Expectation(
        "CVE-2021-41773",
        "apache-a",
        "applicable",
        "Version 2.4.49; the root directory is not protected by Require all denied; an Alias-like "
        "directive (ScriptAlias) exists; CGI is enabled.",
    ),
    Expectation(
        "CVE-2021-41773",
        "apache-b",
        "not_applicable",
        "Version 2.4.49 but the root directory keeps the default Require all denied, so the "
        "advisory's condition for the requests to succeed is not met.",
    ),
    Expectation(
        "CVE-2021-41524",
        "apache-a",
        "not_applicable",
        "mod_http2 is not loaded and Protocols is the default http/1.1: HTTP/2 request "
        "processing does not happen.",
    ),
    Expectation(
        "CVE-2021-41524",
        "apache-b",
        "applicable",
        "Version 2.4.49 with mod_http2 loaded and h2/h2c in Protocols: HTTP/2 request processing "
        "is enabled.",
    ),
    # php 8.3.11: affected (< 8.3.12).
    Expectation(
        "CVE-2024-9026",
        "php-fpm-yes",
        "applicable",
        "PHP-FPM is in use and catch_workers_output = yes.",
    ),
    Expectation(
        "CVE-2024-9026",
        "php-fpm-no",
        "not_applicable",
        "PHP-FPM is in use but catch_workers_output is no: the advisory's configuration is not "
        "met.",
    ),
    # node 20.14.0: affected (fixed in 20.15.1).
    Expectation(
        "CVE-2024-36137",
        "node-rw",
        "applicable",
        "The permission model is on and --allow-fs-write is used.",
    ),
    Expectation(
        "CVE-2024-36137",
        "node-read",
        "not_applicable",
        "The permission model is on but --allow-fs-write is not used.",
    ),
    Expectation(
        "CVE-2024-36137",
        "node-plain",
        "not_applicable",
        "The permission model is not used.",
    ),
    Expectation(
        "CVE-2024-22018",
        "node-read",
        "applicable",
        "The permission model is on and --allow-fs-read is used.",
    ),
    Expectation(
        "CVE-2024-22018",
        "node-rw",
        "applicable",
        "The permission model is on and --allow-fs-read is used.",
    ),
    Expectation(
        "CVE-2024-22018",
        "node-plain",
        "not_applicable",
        "The permission model is not used.",
    ),
)

#: CVEs of the four releases that are left out, with the reason. Not run, not expected.
LEFT_OUT: Final[dict[str, str]] = {
    "CVE-2024-8927": "needs php-cgi; the official php images do not ship it.",
    "CVE-2024-8925": "depends on the contents of a request, not on a configuration.",
    "CVE-2024-8926": "needs Windows with a particular code page; not reproducible in a Linux "
    "container.",
    "CVE-2024-36138": "Windows only (child_process.spawn of batch files).",
    "CVE-2024-37372": "Windows only (UNC paths).",
    "CVE-2024-22020": "the text names no configuration that separates affected from not.",
}


# --- The fifth stage: Node.js 22 in place of Node.js 20 ----------------------------------------
#
# Node.js 20 is past its end of life, so the Node.js input moves to the 22 line (release 22.22.2,
# the March 2026 security release). Everything above stays as it was; the definitions below are
# added next to it. The expectations were fixed from the advisory's wording before any container
# was started and are not edited to fit a result (``docs/judgment-tests.md``, section 14).

#: node 22.22.1 is the version just before the fix (22.22.2), so it is affected by both CVEs. The
#: digest was read on 2026-11-30 (JST) with ``docker buildx imagetools inspect node:22.22.1`` and
#: confirmed by pulling the image by that digest (``node -v`` printed v22.22.1).
IMAGE_NODE22: Final = Image(
    "node22",
    "node",
    "22.22.1",
    "sha256:f90672bf4c76dfc077d17be4c115b1ae7731d2e8558b457d86bca42aeb193866",
)

#: The images of the fifth-stage suite: the same nginx, httpd and php images, and node 22.
IMAGES_05: Final[dict[str, Image]] = {
    **{name: image for name, image in IMAGES.items() if name != "node"},
    "node22": IMAGE_NODE22,
}

# Node.js 22 spells the flag --permission (the 20 line's --experimental-permission is not used).
_NODE22_RUN = ("node", "--permission")

NODE22_CASES: Final[tuple[Case, ...]] = (
    Case(
        "node22-read",
        "node22",
        "read",
        (*_NODE22_RUN, "--allow-fs-read=/app", "/app/server.js"),
        "permission model on, --allow-fs-read=/app only (no --allow-fs-write).",
    ),
    Case(
        "node22-rw",
        "node22",
        "rw",
        (*_NODE22_RUN, "--allow-fs-read=/app", "--allow-fs-write=/tmp/jt-write", "/app/server.js"),
        "permission model on, --allow-fs-read=/app and --allow-fs-write=/tmp/jt-write.",
    ),
    Case(
        "node22-plain",
        "node22",
        "plain",
        ("node", "/app/server.js"),
        "permission model off (plain node).",
    ),
)

#: The containers of the fifth stage: the six nginx, Apache and PHP ones of the fourth stage and
#: three node 22 ones in place of the three node 20 ones. Nine in all.
CASES_05: Final[tuple[Case, ...]] = (
    *(case for case in CASES if case.product != "node"),
    *NODE22_CASES,
)

_MARCH_2026_URL: Final = "https://nodejs.org/en/blog/vulnerability/march-2026-security-releases"

#: The advisories that are new in the fifth stage (the nginx, Apache and PHP ones are in SOURCES).
SOURCES_05: Final[tuple[Source, ...]] = (
    Source(
        "CVE-2026-21715",
        "node",
        "node-vuln-169",
        _MARCH_2026_URL,
        (
            "code running under `--permission` with restricted `--allow-fs-read` can still use "
            "`fs.realpathSync.native()` to check file existence, resolve symlink targets, and "
            "enumerate filesystem paths outside of permitted directories.",
            "This vulnerability affects **20.x, 22.x, 24.x, and 25.x** processes using the "
            "Permission Model where `--allow-fs-read` is intentionally restricted.",
        ),
    ),
    Source(
        "CVE-2026-21716",
        "node",
        "node-vuln-170",
        _MARCH_2026_URL,
        (
            "code running under `--permission` with restricted `--allow-fs-write` can still use "
            "promise-based `FileHandle` methods to modify file permissions and ownership on "
            "already-open file descriptors, bypassing the intended write restrictions.",
            "This vulnerability affects **20.x, 22.x, 24.x, and 25.x** processes using the "
            "Permission Model where `--allow-fs-write` is intentionally restricted.",
        ),
    ),
)

#: The expectations that are new in the fifth stage. The fourth stage's EXPECTATIONS (nginx,
#: Apache, PHP and the Node.js 20 ones) are not changed and are used as they are.
EXPECTATIONS_05_ADDED: Final[tuple[Expectation, ...]] = (
    Expectation(
        "CVE-2026-21715",
        "node22-read",
        "applicable",
        "The permission model is on and --allow-fs-read is restricted (=/app).",
    ),
    Expectation(
        "CVE-2026-21715",
        "node22-rw",
        "applicable",
        "The permission model is on and --allow-fs-read is restricted (=/app).",
    ),
    Expectation(
        "CVE-2026-21715",
        "node22-plain",
        "not_applicable",
        "The permission model is not used.",
    ),
    Expectation(
        "CVE-2026-21716",
        "node22-rw",
        "applicable",
        "The permission model is on and --allow-fs-write is restricted (=/tmp/jt-write).",
    ),
    # The advisory's words read two ways for this pair: restricted by passing --allow-fs-write
    # with a path, or restricted because nothing is allowed to be written (no flag given). It was
    # first written as "not_applicable" (commit f8157df) and was changed to "ambiguous" before any
    # container was started; no other expectation was touched.
    Expectation(
        "CVE-2026-21716",
        "node22-read",
        "ambiguous",
        "The permission model is on and --allow-fs-write is not given. Read 1: the flag has to be "
        "passed with a path, so this is not affected. Read 2: writes are refused everywhere, the "
        "strictest restriction, and the flaw (chmod/chown on an already-open descriptor skipping "
        "the write check) can hold for a descriptor opened by read permission. The advisory's "
        '"--allow-fs-write is intentionally restricted" does not choose between them.',
    ),
    Expectation(
        "CVE-2026-21716",
        "node22-plain",
        "not_applicable",
        "The permission model is not used.",
    ),
)

#: What the fifth stage runs: the fourth stage's expectations that do not name node 20, and the
#: Node.js 22 ones. Sixteen pairs in all (the same count as the fourth stage).
EXPECTATIONS_05: Final[tuple[Expectation, ...]] = (
    *(e for e in EXPECTATIONS if not e.case_id.startswith("node-")),
    *EXPECTATIONS_05_ADDED,
)

#: CVEs of release 22.22.2 that are left out, with the reason. Not run, not expected.
LEFT_OUT_05: Final[dict[str, str]] = {
    "CVE-2026-21637": "depends on the application's SNICallback throwing, not on a configuration.",
    "CVE-2026-21710": "depends on the application reading req.headersDistinct, not on a "
    "configuration.",
    "CVE-2026-21713": "depends on the application verifying an HMAC; no configuration separates "
    "it.",
    "CVE-2026-21714": "depends on the application running an HTTP/2 server; no start flag or "
    "setting separates it.",
    "CVE-2026-21717": "a V8 string-hashing weakness in every process; no configuration separates "
    "it.",
}
