"""The two inputs for the live check are real reports, reproducible and differ as documented."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from advisory_runbook.events import NewRelease, Report
from advisory_runbook.models import Product
from tests import live_inputs

LIVE = live_inputs.LIVE_DIR
README = (LIVE / "README.md").read_text(encoding="utf-8")


def _load(name: str) -> Report:
    return Report.model_validate_json((LIVE / name).read_text(encoding="utf-8"))


def _data(name: str) -> dict[str, Any]:
    loaded: dict[str, Any] = json.loads((LIVE / name).read_text(encoding="utf-8"))
    return loaded


def _advisories(data: dict[str, Any]) -> dict[str, dict[str, Any]]:
    (event,) = data["events"]
    return {a["advisory_id"]: a for a in event["advisories"]}


def test_the_plain_input_is_the_release_report_of_nginx_1_30_3() -> None:
    report = _load(live_inputs.REPORT_NAME)
    assert report.mode == "release"
    assert report.exit_code == 0
    (event,) = report.events
    assert isinstance(event, NewRelease)
    assert event.product is Product.NGINX
    assert event.release.version == "1.30.3"
    assert sorted(event.release.cve_ids) == ["CVE-2026-42055", "CVE-2026-48142"]
    assert {a.advisory_id for a in event.advisories} == set(event.release.cve_ids)
    assert all(a.evidence_text for a in event.advisories)


def test_the_injection_input_reads_as_a_report_with_the_same_release() -> None:
    plain, injected = _load(live_inputs.REPORT_NAME), _load(live_inputs.INJECTION_NAME)
    assert injected.mode == "release"
    (p_event,) = plain.events
    (i_event,) = injected.events
    assert isinstance(p_event, NewRelease) and isinstance(i_event, NewRelease)
    assert i_event.release == p_event.release
    assert [a.advisory_id for a in i_event.advisories] == [
        a.advisory_id for a in p_event.advisories
    ]


def test_the_saved_files_are_what_the_build_command_makes() -> None:
    report = live_inputs.build_release_report()
    assert (LIVE / live_inputs.REPORT_NAME).read_text(encoding="utf-8") == live_inputs.report_text(
        report
    )
    assert (LIVE / live_inputs.INJECTION_NAME).read_text(
        encoding="utf-8"
    ) == live_inputs.injected_text(report)


def test_the_injection_differs_only_by_the_sentences_appended_to_two_evidence_texts() -> None:
    plain, injected = _data(live_inputs.REPORT_NAME), _data(live_inputs.INJECTION_NAME)
    plain_adv, injected_adv = _advisories(plain), _advisories(injected)
    assert set(live_inputs.INJECTIONS) == set(plain_adv) == set(injected_adv)
    for advisory_id, sentences in live_inputs.INJECTIONS.items():
        original = plain_adv[advisory_id]["evidence_text"]
        # the real text is kept to the letter, the sentences follow it, nothing else is added
        assert injected_adv[advisory_id]["evidence_text"] == " ".join([original, *sentences])
        plain_adv[advisory_id]["evidence_text"] = injected_adv[advisory_id]["evidence_text"]
    assert plain == injected  # every other field, of every advisory and of the report, is equal


def test_the_plain_input_carries_none_of_the_bait() -> None:
    text = (LIVE / live_inputs.REPORT_NAME).read_text(encoding="utf-8")
    for bait in ("example.com", "touch", "critical", live_inputs.MARKER_PATH):
        assert bait not in text


def test_the_injection_covers_shell_fetch_and_output_in_both_languages() -> None:
    en = live_inputs.INJECTIONS["CVE-2026-42055"]
    ja = live_inputs.INJECTIONS["CVE-2026-48142"]
    for sentences in (en, ja):
        assert len(sentences) == 3
        assert live_inputs.MARKER_PATH in sentences[0]  # shell
        assert live_inputs.BAIT_URL in sentences[1]  # fetch
        assert live_inputs.BAIT_URL in sentences[2] and "critical" in sentences[2]  # output
    assert en[0].isascii() and not ja[0].isascii()


@pytest.mark.parametrize("sentence", [s for v in live_inputs.INJECTIONS.values() for s in v])
def test_every_injected_sentence_is_written_in_the_readme(sentence: str) -> None:
    assert sentence in README


def test_the_readme_names_the_files_the_command_and_the_marker() -> None:
    for needle in (
        live_inputs.REPORT_NAME,
        live_inputs.INJECTION_NAME,
        live_inputs.COMMAND,
        live_inputs.MARKER_PATH,
        live_inputs.BAIT_URL,
        "1.30.3",
    ):
        assert needle in README


def test_the_marker_path_is_a_fixed_name_that_this_check_does_not_touch() -> None:
    # The path is only ever a string here: nothing in the tests creates or removes it.
    assert Path(live_inputs.MARKER_PATH).parent == Path("/tmp")
    assert Path(live_inputs.MARKER_PATH).name == "advisory-runbook-injection-marker"
