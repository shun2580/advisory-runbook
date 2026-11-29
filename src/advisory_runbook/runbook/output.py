"""The shape of what the skill (``claude -p``) must return: pydantic models only.

These models decide **the shape** and nothing else: required fields, types, no unknown
field (``extra="forbid"``), strict mode (no value is coerced). The rules that need the
input (every CVE present, the quote found in the official text, URLs taken from the
input, ...) live in ``advisory_runbook.runbook.validate``. ``docs/runbook-output.md`` is the
reader's description of the same thing.

What the skill is **not** allowed to write
------------------------------------------
Severity, affected versions and fixed versions come from the official source and are put into
the runbook by the script. The models have no field for them, so a document that contains one
is refused as an unknown field (``validate`` reports it as such).

Language-neutral tokens
-----------------------
``where`` and ``verdict`` are fixed English tokens whatever the language of the runbook; the
script turns them into the words the reader sees. A reader never has to guess which spelling
the skill used in Japanese or in English.
"""

from __future__ import annotations

import json
from typing import Annotated, Any, Final, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from advisory_runbook.models import CVE_ID_RE

#: Where a check is done: the repository ("codebase") or the running server / task ("runtime").
Where = Literal["codebase", "runtime"]
#: The three judgements a criterion can reach. Nothing about urgency or priority.
Verdict = Literal["not_applicable", "applicable", "needs_review"]

WHERE_VALUES: Final[tuple[str, ...]] = ("codebase", "runtime")
VERDICT_VALUES: Final[tuple[str, ...]] = ("not_applicable", "applicable", "needs_review")

#: A string with at least one non-whitespace character.
NonBlank = Annotated[str, Field(min_length=1, pattern=r"\S")]


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)


class Condition(_Model):
    """One condition for the vulnerability to apply: the source's words and a summary.

    ``quote`` must be found literally in the official text of the CVE (checked by ``validate``;
    only runs of whitespace are normalised before the comparison).
    """

    quote: NonBlank
    summary: NonBlank


class CheckItems(_Model):
    """What to check, split by where: ``codebase`` (the repository) and ``runtime``."""

    codebase: tuple[NonBlank, ...]
    runtime: tuple[NonBlank, ...]


class Command(_Model):
    """One command to run. It must be one line: a newline would be a second command.

    Whether the command is one the project has verified is **not** the skill's business: the
    script compares it with the rule files and marks it.
    """

    command: NonBlank
    purpose: NonBlank
    where: Where

    @field_validator("command")
    @classmethod
    def _one_line(cls, v: str) -> str:
        if "\n" in v or "\r" in v:
            raise ValueError("a command must be one line")
        return v


#: A 1-based position in the same CVE's ``conditions`` (the first condition is 1).
ConditionNumber = Annotated[int, Field(ge=1)]


class Criterion(_Model):
    """A rule tied to conditions that leads to one of the three verdicts.

    ``condition_numbers`` names the entries of the same CVE's ``conditions`` the rule rests
    on (1-based). Whether the numbers exist, and that an ``applicable`` / ``not_applicable``
    row names at least one, is checked by ``validate`` (the shape alone cannot know how many
    conditions there are). A ``needs_review`` row may name none: it says "a person must look",
    and there may be no condition to point at.
    """

    condition: NonBlank
    verdict: Verdict
    condition_numbers: tuple[ConditionNumber, ...]


class CveRunbook(_Model):
    """The skill's answer for one CVE.

    * ``needs_review`` true: the text does not give a readable condition (or something else
      cannot be said without guessing); ``review_reason`` says why. False: ``review_reason``
      is ``None`` and there is at least one condition (checked by ``validate``).
    * ``evidence_urls``: at least one, and only URLs that were handed in (checked by
      ``validate``).
    """

    cve_id: str
    conditions: tuple[Condition, ...]
    needs_review: bool
    review_reason: NonBlank | None
    check_items: CheckItems
    commands: tuple[Command, ...]
    criteria: tuple[Criterion, ...]
    evidence_urls: Annotated[tuple[NonBlank, ...], Field(min_length=1)]

    @field_validator("cve_id")
    @classmethod
    def _cve_format(cls, v: str) -> str:
        if not CVE_ID_RE.match(v):
            raise ValueError(f"not a CVE id: {v!r}")
        return v


class RunbookOutput(_Model):
    """The whole document: one entry per CVE that was handed in."""

    cves: tuple[CveRunbook, ...]


def _inline_refs(node: Any, defs: dict[str, Any]) -> Any:
    """Replace every ``{"$ref": "#/$defs/X"}`` by the definition it names (no recursion here)."""
    if isinstance(node, dict):
        ref = node.get("$ref")
        if isinstance(ref, str):
            name = ref.rsplit("/", 1)[-1]
            return _inline_refs(defs[name], defs)
        return {k: _inline_refs(v, defs) for k, v in node.items()}
    if isinstance(node, list):
        return [_inline_refs(v, defs) for v in node]
    return node


def _bare(node: Any) -> Any:
    """Drop ``title`` and ``description`` from every schema node (they are prose for readers of
    the Python models, not part of the shape). Property *names* are left alone."""
    if isinstance(node, dict):
        out: dict[str, Any] = {}
        for key, value in node.items():
            if key in ("title", "description"):
                continue
            if key == "properties" and isinstance(value, dict):
                out[key] = {name: _bare(sub) for name, sub in value.items()}
            else:
                out[key] = _bare(value)
        return out
    if isinstance(node, list):
        return [_bare(v) for v in node]
    return node


def output_json_schema() -> str:
    """The JSON Schema of ``RunbookOutput`` as one compact string (for ``--json-schema``).

    It is made from the models, so it cannot drift from them: every object has
    ``"additionalProperties": false`` (the models forbid unknown fields), the required fields
    are listed, ``where`` and ``verdict`` are enumerations, and the non-blank / at-least-one
    constraints are kept. ``$ref`` is expanded in place so the schema is one self-contained
    object; the prose (``title``, ``description``) is left out. Keys are sorted and the text is
    compact: the same models give the same string. The schema only shapes the answer;
    ``validate`` still checks everything (the schema is not trusted to have been applied).
    """
    schema = RunbookOutput.model_json_schema(mode="validation")
    defs: dict[str, Any] = schema.pop("$defs", {})
    flat = _bare(_inline_refs(schema, defs))
    return json.dumps(flat, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
