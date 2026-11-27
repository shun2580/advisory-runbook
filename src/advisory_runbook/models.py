"""Common data model shared by every source module and by the state layer.

Design rules (they are the contract for the per-product parsers):

* Every model is frozen, rejects unknown fields (``extra="forbid"``) and is
  validated in strict mode. A parser never gets a value coerced behind its back.
* A required field that the source does not give is **not** guessed. The parser
  raises ``ParseError``; the product then becomes a ``ProductFailure``.
* "The source gives no text / no CVE number / no linked advisory" is a legitimate
  fact, not a missing field. It is carried as ``None`` / empty **together with** a
  reason in ``review_reasons`` (see ``needs_review``), never dropped.
* ``content_hash()`` covers exactly the fields written in ``_hash_payload``. It
  contains nothing volatile (no fetch time), so the same advisory fetched twice
  hashes the same, and any change a human would call an "update" changes it.

Severity (decision recorded here, checked against ``docs/sources.md``):
the sources use different words -- PHP GHSA ``critical/high/medium/low``, Node.js
``critical/high/medium/low/unknown``, Apache ``low/moderate/important/critical``,
nginx publishes none. ``Severity`` keeps **the source's own word** (no mapping
between vocabularies, which would be an invention); ``None`` means "this source
publishes no severity" (nginx always; others only if the field is absent, which
the parser must then decide is a failure or a review reason).
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import date
from enum import StrEnum
from typing import Annotated, Any, Literal, Self

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator, model_validator

# ---------------------------------------------------------------------------
# primitives
# ---------------------------------------------------------------------------


class Product(StrEnum):
    NGINX = "nginx"
    APACHE = "apache"
    PHP = "php"
    NODE = "node"


class Severity(StrEnum):
    """The source's own severity word. ``UNKNOWN`` is Node.js's literal ``unknown``."""

    CRITICAL = "critical"
    HIGH = "high"
    IMPORTANT = "important"
    MEDIUM = "medium"
    MODERATE = "moderate"
    LOW = "low"
    UNKNOWN = "unknown"


#: A release version: exactly three numeric parts (1.30.8 / 2.4.69 / 8.4.28 / 22.23.4).
#: Release candidates, ``2.4.x`` and ranges are not releases: the parser raises ``ParseError``.
RELEASE_VERSION_RE = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")
CVE_ID_RE = re.compile(r"^CVE-\d{4}-\d{4,}$")


def series_of(product: Product, version: str) -> str:
    """Return the series of a release.

    ``major.minor`` for nginx, Apache httpd and PHP; ``major`` for Node.js.

    Raises ``ValueError`` if ``version`` is not ``N.N.N``.
    """
    m = RELEASE_VERSION_RE.match(version)
    if m is None:
        raise ValueError(f"not a release version (expected N.N.N): {version!r}")
    major, minor, _patch = m.groups()
    return major if product is Product.NODE else f"{major}.{minor}"


def _canonical_json(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _sha256(payload: Any) -> str:
    return hashlib.sha256(_canonical_json(payload).encode("utf-8")).hexdigest()


def _check_urls(urls: tuple[str, ...]) -> tuple[str, ...]:
    for u in urls:
        if not (u.startswith("https://") or u.startswith("http://")) or " " in u:
            raise ValueError(f"not an http(s) URL: {u!r}")
    return urls


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)


NonEmptyStr = Annotated[str, Field(min_length=1)]


# ---------------------------------------------------------------------------
# advisory (the per-vulnerability record a source publishes; carries the CVE facts)
# ---------------------------------------------------------------------------


class Advisory(_Model):
    """One advisory as an official source states it. The unit of "update" detection.

    One advisory is one record of the source: an nginx ``<item>``, an Apache
    ``CVE-*.json``, a php-src GHSA, a Node.js ``vuln/core`` entry. The CVE-level
    facts (severity, affected / fixed versions, evidence) live here; ``cve_ids`` is
    the CVE numbers the record carries.

    * ``advisory_id``: the stable key within a product. nginx -> ``CVE-2026-132779``
      (or the ``core`` id for the one item without a CVE), Apache -> the CVE id,
      PHP -> the GHSA id, Node.js -> ``CVE-...`` (single CVE) or ``node-vuln-<n>``
      when the entry has none / several. The parser picks it; it must not change
      when the record is updated.
    * ``cve_ids``: may be empty (a GHSA or Node.js entry whose CVE is assigned
      later). Empty requires a reason in ``review_reasons``. A CVE appearing later
      changes ``content_hash`` = an update of the existing advisory.
    * ``affected_versions``: the source's own expressions, kept as published
      (``1.21.4-1.31.9``, ``>= 8.3.0, < 8.3.37``, ``22.x || 24.x``); at least one.
      They are text for the human runbook; the tool does not interpret them.
    * ``fixed_versions``: release versions (``N.N.N``) the source says fix this.
      The parser must normalise stray spaces / commas / trailing dots so each entry is
      a clean ``N.N.N``; an entry it cannot clean is a ``ParseError``.
      Empty has **two different meanings**, told apart by ``no_fix_stated``:

      - ``no_fix_stated=True``: the source says outright that no fixed version exists
        (nginx ``good="none"``, php-src's word ``None``). There is no release to act
        on, so the tool records the advisory and does not report it.
      - ``no_fix_stated=False`` (default): no fixed version could be read (an Apache
        timeline text, a null or odd ``patched_versions``). That is *unknown*, not
        "none": ``review_reasons`` must say what was unreadable, and the tool reports
        the advisory so that a maintainer looks at it.
    * ``evidence_text``: the source's own words on the vulnerability / the conditions.
      ``None`` is allowed only with a review reason (nginx: CVE not in changes.xml).
    * ``title``: the source's own title / one-line summary of the advisory. A parser
      must carry it whenever the source has one; ``None`` only for a source that
      publishes none (say so in that parser's docstring). Never made up by the tool.
    * ``workaround``: the source's own words on a mitigation, when it gives one (a
      GHSA / Node.js entry's workaround text); ``None`` = the source gives none.
    """

    product: Product
    advisory_id: NonEmptyStr
    cve_ids: tuple[str, ...]
    severity: Severity | None
    affected_versions: Annotated[tuple[NonEmptyStr, ...], Field(min_length=1)]
    fixed_versions: tuple[str, ...]
    no_fix_stated: bool = False
    title: NonEmptyStr | None = None
    workaround: NonEmptyStr | None = None
    evidence_text: str | None
    evidence_urls: Annotated[tuple[str, ...], Field(min_length=1)]
    needs_review: bool
    review_reasons: tuple[NonEmptyStr, ...]

    @field_validator("cve_ids")
    @classmethod
    def _cve_format(cls, v: tuple[str, ...]) -> tuple[str, ...]:
        for c in v:
            if not CVE_ID_RE.match(c):
                raise ValueError(f"bad CVE id: {c!r}")
        if len(set(v)) != len(v):
            raise ValueError("duplicate CVE id")
        return v

    @field_validator("title", "workaround")
    @classmethod
    def _not_blank(cls, v: str | None) -> str | None:
        if v is not None and not v.strip():
            raise ValueError("blank: use None when the source gives none")
        return v

    @field_validator("fixed_versions")
    @classmethod
    def _fixed_format(cls, v: tuple[str, ...]) -> tuple[str, ...]:
        for x in v:
            if not RELEASE_VERSION_RE.match(x):
                raise ValueError(f"fixed version is not N.N.N: {x!r}")
        if len(set(v)) != len(v):
            raise ValueError("duplicate fixed version")
        return v

    @field_validator("evidence_urls")
    @classmethod
    def _urls(cls, v: tuple[str, ...]) -> tuple[str, ...]:
        return _check_urls(v)

    @model_validator(mode="after")
    def _review_consistent(self) -> Self:
        if self.needs_review != bool(self.review_reasons):
            raise ValueError("needs_review must be true exactly when review_reasons is non-empty")
        if self.evidence_text is None and not self.needs_review:
            raise ValueError("evidence_text is None: review_reasons must say why")
        if self.evidence_text is not None and not self.evidence_text.strip():
            raise ValueError("evidence_text is blank: use None with a review reason")
        if not self.cve_ids and not self.needs_review:
            raise ValueError("no CVE id: review_reasons must say why")
        if self.no_fix_stated and self.fixed_versions:
            raise ValueError("no_fix_stated is true but fixed_versions is not empty")
        if not self.fixed_versions and not self.no_fix_stated and not self.needs_review:
            raise ValueError(
                "no fixed version and no_fix_stated is false: review_reasons must say"
                " what could not be read"
            )
        return self

    def _hash_payload(self) -> dict[str, Any]:
        return {
            "v": 3,
            "product": self.product.value,
            "advisory_id": self.advisory_id,
            "cve_ids": sorted(self.cve_ids),
            "severity": self.severity.value if self.severity else None,
            "affected_versions": list(self.affected_versions),
            "fixed_versions": sorted(self.fixed_versions),
            "no_fix_stated": self.no_fix_stated,
            "title": self.title,
            "workaround": self.workaround,
            "evidence_text": self.evidence_text,
            "evidence_urls": sorted(self.evidence_urls),
            "review_reasons": sorted(self.review_reasons),
        }

    def content_hash(self) -> str:
        """sha256 hex of the advisory's content (no fetch time). Changes on any real update."""
        return _sha256(self._hash_payload())


# ---------------------------------------------------------------------------
# release
# ---------------------------------------------------------------------------


class Release(_Model):
    """A release of a product and what we know of its security content.

    * ``version`` is ``N.N.N``; ``series`` must equal ``series_of(product, version)``.
    * ``released_on``: ``None`` only when the source publishes no date (Node.js
      ``vuln/core`` has none). Every other source's parser must fill it or fail.
    * ``has_security_fix``: the release fixes at least one advisory / is tagged as a
      security release by the source. Releases with ``False`` are never reported.
    * ``advisory_ids`` / ``cve_ids``: the advisories (keys of ``ProductSuccess.advisories``)
      fixed by this release and their CVE numbers, each in a stable (sorted) order.
      A security release the parser cannot link to any advisory (PHP ``tags: security``
      with no GHSA) keeps ``has_security_fix=True``, empty links, and a review reason.
    * ``evidence_urls``: where the release itself is stated (changes / release page).
    """

    product: Product
    version: str
    series: NonEmptyStr
    released_on: date | None
    has_security_fix: bool
    advisory_ids: tuple[NonEmptyStr, ...]
    cve_ids: tuple[str, ...]
    evidence_urls: Annotated[tuple[str, ...], Field(min_length=1)]
    retrieved_at: AwareDatetime
    needs_review: bool
    review_reasons: tuple[NonEmptyStr, ...]

    @field_validator("cve_ids")
    @classmethod
    def _cve_format(cls, v: tuple[str, ...]) -> tuple[str, ...]:
        for c in v:
            if not CVE_ID_RE.match(c):
                raise ValueError(f"bad CVE id: {c!r}")
        return v

    @field_validator("evidence_urls")
    @classmethod
    def _urls(cls, v: tuple[str, ...]) -> tuple[str, ...]:
        return _check_urls(v)

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.series != series_of(self.product, self.version):
            raise ValueError(f"series {self.series!r} does not match version {self.version!r}")
        if self.needs_review != bool(self.review_reasons):
            raise ValueError("needs_review must be true exactly when review_reasons is non-empty")
        if self.has_security_fix and not self.advisory_ids and not self.needs_review:
            raise ValueError("security release with no linked advisory: say why in review_reasons")
        if not self.has_security_fix and (self.advisory_ids or self.cve_ids):
            raise ValueError("a release without a security fix cannot carry advisories")
        return self

    @property
    def key(self) -> str:
        return f"{self.product.value}:{self.version}"


# ---------------------------------------------------------------------------
# support period
# ---------------------------------------------------------------------------


class SeriesSupport(_Model):
    """A series and the period in which it receives security fixes.

    * ``starts_on``: ``None`` = already released / not published. Node.js ``v27`` has a
      future ``start``; a series is not supported before it.
    * ``ends_on``: last day of security fixes; ``None`` = the source publishes no end
      date (nginx, Apache httpd): the series counts as supported and never warns.
      PHP: ``security_support_end`` of ``branches.php``; Node.js: ``end`` of ``schedule.json``.
    * A parser may list series that are already over (PHP ``eol``, Node.js ``v20``);
      ``is_supported(today)`` and the state layer drop them.
    """

    product: Product
    series: NonEmptyStr
    starts_on: date | None
    ends_on: date | None
    source_url: str

    @field_validator("source_url")
    @classmethod
    def _url(cls, v: str) -> str:
        _check_urls((v,))
        return v

    def is_supported(self, today: date) -> bool:
        if self.starts_on is not None and today < self.starts_on:
            return False
        return not (self.ends_on is not None and today > self.ends_on)

    def days_until_end(self, today: date) -> int | None:
        return None if self.ends_on is None else (self.ends_on - today).days


# ---------------------------------------------------------------------------
# per-product result
# ---------------------------------------------------------------------------


class ProductSuccess(_Model):
    """What ``parse`` returns for one product when it worked.

    * ``releases`` may include releases without a security fix (the state layer drops them).
    * ``advisories`` are every advisory the source currently publishes for the product
      (not only the recent ones): update detection needs the old ones too.
    * ``series`` the series list with support periods (see ``SeriesSupport``).
    * Links must be closed: each ``Release.advisory_ids`` entry exists in ``advisories``;
      keys are unique; every item's ``product`` is this product.
    """

    status: Literal["ok"] = "ok"
    product: Product
    fetched_at: AwareDatetime
    releases: tuple[Release, ...]
    advisories: tuple[Advisory, ...]
    series: tuple[SeriesSupport, ...]
    source_urls: Annotated[tuple[str, ...], Field(min_length=1)]

    @field_validator("source_urls")
    @classmethod
    def _urls(cls, v: tuple[str, ...]) -> tuple[str, ...]:
        return _check_urls(v)

    @model_validator(mode="after")
    def _closed(self) -> Self:
        items: tuple[Release | Advisory | SeriesSupport, ...] = (
            *self.releases,
            *self.advisories,
            *self.series,
        )
        for item in items:
            if item.product is not self.product:
                raise ValueError(f"{item!r} belongs to another product than {self.product}")
        adv_ids = [a.advisory_id for a in self.advisories]
        if len(set(adv_ids)) != len(adv_ids):
            raise ValueError("duplicate advisory_id")
        rel_keys = [r.version for r in self.releases]
        if len(set(rel_keys)) != len(rel_keys):
            raise ValueError("duplicate release version")
        ser = [s.series for s in self.series]
        if len(set(ser)) != len(ser):
            raise ValueError("duplicate series")
        known = set(adv_ids)
        for r in self.releases:
            missing = [i for i in r.advisory_ids if i not in known]
            if missing:
                raise ValueError(f"release {r.version} links unknown advisories: {missing}")
        return self


class ProductFailure(_Model):
    """A product that could not be collected. It is never marked processed.

    ``stage``: ``"fetch"`` (network / HTTP) or ``"parse"`` (a required field missing,
    broken shape). ``reason`` is a human-readable one-liner that names the field or URL.
    """

    status: Literal["failed"] = "failed"
    product: Product
    fetched_at: AwareDatetime
    stage: Literal["fetch", "parse", "internal"]
    reason: NonEmptyStr


ProductResult = Annotated[ProductSuccess | ProductFailure, Field(discriminator="status")]
