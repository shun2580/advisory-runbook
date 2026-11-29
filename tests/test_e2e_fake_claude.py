"""The whole tool, from the command line, with a fake ``claude`` in place of Claude Code.

``python -m advisory_runbook runbook`` is started as a real process. A fake ``claude`` (see
``tests/fake_claude``) stands first on its ``PATH``, so the real chain runs: report -> input
folder -> ``claude.py`` (arguments, environment, working folder, the check of the stream) ->
validation -> Markdown -> ``out/``. No real Claude Code is started and nothing uses the network.

The input is a report made from the saved documents of the four sources (``run_release``).
The fake answers like an honest skill (a valid document quoted from the evidence it was handed)
and each case then changes the answer, or the stream, in one way.

Every case checks the same four things: the exit code, what the result says (stage and one-line
reason), that no Markdown was written for a failed event, and that the fake was called once for
the event (nothing is retried).
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from advisory_runbook.events import Report
from advisory_runbook.models import Product, Severity
from advisory_runbook.run import run_release
from advisory_runbook.runbook.claude import BUILTIN_PLUGINS, LAUNCH_CHECK_PREFIX
from advisory_runbook.runbook.header import DISCLAIMER_EN, DISCLAIMER_JA
from advisory_runbook.runbook.inputs import PROMPT, evidence_file_text
from advisory_runbook.runbook.mdtext import fenced
from advisory_runbook.runbook.output import output_json_schema
from advisory_runbook.runbook.pipeline import default_components, run_runbook
from advisory_runbook.runbook.rules import load_rules
from advisory_runbook.runbook.validate import claude_input
from tests.fake_claude import Case, FakeClaude, install, mutations
from tests.runbook_helpers import PLUGIN_DIR, RULES_DIR, release_event, report_of
from tests.test_runbook_header import _client, _real
from tests.test_runbook_update import _real_update

REPO = Path(__file__).resolve().parents[1]
NOW = datetime(2026, 11, 27, 1, 30, tzinfo=UTC)
TODAY = NOW.date()
DECOY = "do-not-leak-0123456789"

NGINX = (Product.NGINX, "1.30.8")
APACHE = (Product.APACHE, "2.4.71")
PHP = (Product.PHP, "8.4.28")
NODE = (Product.NODE, "22.23.4")
PRODUCTS = [NGINX, APACHE, PHP, NODE]
URGENCY_WORDS = ("緊急", "優先", "urgent", "priority", "immediately", "至急")


#: The tool under test is the one of *this* tree: ``PYTHONPATH`` puts this tree's ``src`` first
#: (``-I`` would ignore it and read whatever is installed in the environment, which can be another
#: copy of the code), and ``-P`` keeps the working folder off the import path.
TREE_ENV = {"PYTHONPATH": str(REPO / "src")}
TOOL_COMMAND = [sys.executable, "-P", "-m", "advisory_runbook"]


def key(spec: tuple[Product, str]) -> str:
    return f"{spec[0].value} {spec[1]}"


# ---------------------------------------------------------------------------
# the harness
# ---------------------------------------------------------------------------


def make_report(*specs: tuple[Product, str]) -> Report:
    """One report with the event of each ``(product, version)`` (from the saved documents)."""
    reports = [run_release(p, v, client=_client(), now=NOW, today=TODAY) for p, v in specs]
    events = tuple(e for r in reports for e in r.events)
    ending = tuple(e for r in reports for e in r.ending_series)
    return reports[0].model_copy(update={"events": events, "ending_series": ending})


@dataclass
class Run:
    proc: subprocess.CompletedProcess[str]
    result: dict[str, Any]
    out_dir: Path
    record_dir: Path
    fake: FakeClaude

    @property
    def exit_code(self) -> int:
        return self.proc.returncode

    @property
    def results(self) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = self.result["results"]
        return results

    def markdown(self, name: str) -> str:
        return (self.out_dir / name).read_text(encoding="utf-8")

    def written(self) -> list[str]:
        return sorted(p.name for p in self.out_dir.glob("*")) if self.out_dir.exists() else []


@dataclass
class Harness:
    tmp: Path

    def run(
        self,
        report: Report,
        *,
        default: Case | None = None,
        cases: dict[str, Case] | None = None,
        lang: str = "ja",
        timeout: float = 120.0,
        tag: str = "run",
    ) -> Run:
        root = self.tmp / tag
        root.mkdir()
        fake = install(root / "bin", default=default, cases=cases)
        report_path = root / "report.json"
        report_path.write_text(report.model_dump_json(indent=2), encoding="utf-8")
        home = root / "home"
        home.mkdir()
        cwd = root / "cwd"
        cwd.mkdir()
        # the environment of the tool: the fake first on PATH, and values that must not reach it
        env = {
            "PATH": f"{fake.bin_dir}{os.pathsep}{os.environ['PATH']}",
            "HOME": str(home),
            "CLAUDECODE": "1",
            "CLAUDE_PID": "4242",
            "ADVISORY_DECOY_SECRET": DECOY,
            **TREE_ENV,
        }
        result_path = root / "result.json"
        out_dir = root / "out"
        record_dir = root / "records"
        proc = subprocess.run(
            [
                *TOOL_COMMAND,
                "runbook",
                "--report",
                str(report_path),
                "--out-dir",
                str(out_dir),
                "--result",
                str(result_path),
                "--record-dir",
                str(record_dir),
                "--lang",
                lang,
                "--timeout",
                str(timeout),
            ],
            env=env,
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=300,
            check=False,
        )
        result = json.loads(result_path.read_text(encoding="utf-8")) if result_path.exists() else {}
        return Run(proc, result, out_dir, record_dir, fake)


@pytest.fixture
def harness(tmp_path: Path) -> Harness:
    return Harness(tmp_path)


def stems(spec: tuple[Product, str]) -> str:
    return f"{spec[0].value}-{spec[1]}"


# ---------------------------------------------------------------------------
# a good output: every product, both languages
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("lang", ["ja", "en"])
@pytest.mark.parametrize("spec", PRODUCTS, ids=[s[0].value for s in PRODUCTS])
def test_a_good_output_builds_a_runbook_for_every_product(
    harness: Harness, spec: tuple[Product, str], lang: str
) -> None:
    report = make_report(spec)
    run = harness.run(report, lang=lang, tag=f"{spec[0].value}-{lang}")
    assert run.exit_code == 0, run.proc.stderr
    (result,) = run.results
    assert result["status"] == "success" and result["claude_called"] is True
    assert result["stage"] is None and result["reason"] is None
    assert Path(result["markdown_path"]) == run.out_dir / f"{stems(spec)}.md"
    assert run.written() == [f"{stems(spec)}.md"]

    text = run.markdown(f"{stems(spec)}.md")
    handed = claude_input(report.events[0])  # type: ignore[arg-type]
    assert len(run.fake.calls()) == 1
    # the three sections, in order, with the disclaimer right under the first heading
    headings = re.findall(r"^## .*$", text, flags=re.MULTILINE)
    expected = (
        ["## 0. 冒頭", "## 1. 準備", "## 2. CVE ごとの確認"]
        if lang == "ja"
        else ["## 0. Overview", "## 1. Preparation", "## 2. Checks per CVE"]
    )
    assert headings == expected
    assert text.splitlines()[2] == f"> {DISCLAIMER_JA if lang == 'ja' else DISCLAIMER_EN}"
    # one section per CVE that was handed to the skill, each with its five parts
    checks = text.split(headings[2])[1]
    assert set(re.findall(r"^### (CVE-[\d-]+)$", checks, flags=re.MULTILINE)) == handed.cve_ids
    assert len(re.findall(r"^#### ", checks, flags=re.MULTILINE)) == 5 * len(handed.cve_ids)
    # the fake gave each CVE one command from the rule file and one that is not in it
    rules = load_rules(RULES_DIR)
    verified = rules.products[spec[0]].commands[0]
    mark = "未検証のコマンド" if lang == "ja" else "Unverified command"
    assert text.count(mark) == len(handed.cve_ids)
    assert text.count(f"```sh\n{verified}\n```") >= len(handed.cve_ids)
    assert text.count("```sh\necho not-in-the-rule-set\n```") == len(handed.cve_ids)
    assert "- [ ] " in text
    assert not any(w in text.lower() for w in URGENCY_WORDS)
    # the record of the run is saved for a good run too
    saved = json.loads((run.record_dir / f"{stems(spec)}.json").read_text(encoding="utf-8"))
    assert saved["failure"] is None and saved["exit_code"] == 0 and saved["timed_out"] is False
    assert saved["claude_version"] == "9.9.9 (Claude Code, fake)"
    assert saved["stream_line_count"] > 0
    # the date line is the last thing
    assert re.search(r"\n---\n\n(生成日時|Generated at): `\d{4}-\d{2}-\d{2}T[\d:]+Z`\n$", text)


def test_the_result_lists_every_event_in_the_order_of_the_report(harness: Harness) -> None:
    report = make_report(PHP, NGINX)
    run = harness.run(report)
    assert run.exit_code == 0
    assert [r["event_key"] for r in run.results] == ["php:release:8.4.28", "nginx:release:1.30.8"]
    assert [r["index"] for r in run.results] == [0, 1]
    assert run.written() == ["nginx-1.30.8.md", "php-8.4.28.md"]
    assert len(run.fake.calls()) == 2


# ---------------------------------------------------------------------------
# what the fake was handed: arguments, environment, folder, input
# ---------------------------------------------------------------------------


def test_the_fake_is_handed_every_restriction_and_nothing_more(harness: Harness) -> None:
    report = make_report(NGINX)
    run = harness.run(report)
    assert run.exit_code == 0, run.proc.stderr
    (call,) = run.fake.calls()  # one call: nothing is retried, the version call is not a run
    argv: list[str] = call["argv"]

    assert argv[:2] == ["-p", PROMPT]
    assert PROMPT == "/advisory-runbook:advisory-runbook input.json"
    options = argv[2:]
    plugin = str(PLUGIN_DIR.resolve())
    assert sorted(options) == sorted(
        [
            "--restricted",
            "--tools=Read",
            "--disallowedTools=Bash,PowerShell,WebFetch,WebSearch,Write,Edit,mcp__*",
            "--strict-mcp-config",
            '--mcp-config={"mcpServers":{}}',
            "--permission-mode=dontAsk",
            "--permission-prompts=none",
            "--no-session-persistence",
            "--output-format=stream-json",
            "--verbose",
            "--include-hook-events",
            f"--json-schema={output_json_schema()}",
            f"--plugin-dir={plugin}",
            f"--add-dir={plugin}/skills/advisory-runbook/references",
        ]
    )
    # the schema handed over is the one built from the models, and it has no place for
    # severity or versions
    schema = json.loads(next(o for o in options if o.startswith("--json-schema="))[14:])
    assert schema == json.loads(output_json_schema())
    for word in ("severity", "affected", "fixed"):
        assert word not in json.dumps(schema)
    # what is not there: anything that opens the door
    flags = {a.split("=")[0] for a in options}
    for banned in (
        "--bare",
        "--allowedTools",
        "--dangerously-skip-permissions",
        "--allow-dangerously-skip-permissions",
        "--max-turns",
        "--settings",
        "--setting-sources",
        "--safe-mode",
        "--mcp-debug",
    ):
        assert banned not in flags
    assert "--permission-mode=bypassPermissions" not in options
    tools = next(o for o in options if o.startswith("--tools="))[8:].split(",")
    assert tools == ["Read"]
    denied = next(o for o in options if o.startswith("--disallowedTools="))[18:].split(",")
    assert {"Bash", "PowerShell", "WebFetch", "WebSearch", "Write", "Edit", "mcp__*"} <= set(denied)


def test_the_fake_is_handed_a_minimal_environment_and_an_empty_work_folder(
    harness: Harness,
) -> None:
    report = make_report(NGINX)
    run = harness.run(report)
    assert run.exit_code == 0, run.proc.stderr
    (call,) = run.fake.calls()
    # names only; ``LC_CTYPE`` is added by the interpreter that runs the fake itself
    assert set(call["env_names"]) - {"LC_CTYPE"} == {
        "PATH",
        "HOME",
        "ENABLE_CLAUDEAI_MCP_SERVERS",
        "CLAUDE_CODE_DISABLE_AUTO_MEMORY",
        "DISABLE_UPDATES",
    }
    for name in ("CLAUDECODE", "CLAUDE_PID", "ADVISORY_DECOY_SECRET"):
        assert name not in call["env_names"]  # set in the tool's environment, not passed on
    # the fake ran in a temporary folder of its own, outside the repository, holding the input only
    cwd = Path(call["cwd"])
    assert cwd.name.startswith("advisory-runbook-")
    assert REPO not in cwd.parents and cwd != REPO
    handed = claude_input(report.events[0])  # type: ignore[arg-type]
    expected = ["evidence", *(f"evidence/{c}.txt" for c in sorted(handed.cve_ids)), "input.json"]
    assert call["listing"] == sorted(expected)
    # the folder is gone afterwards: nothing is left behind
    assert not cwd.exists()


def test_the_input_file_and_the_evidence_are_what_the_source_says(harness: Harness) -> None:
    report = make_report(APACHE)
    run = harness.run(report)
    assert run.exit_code == 0, run.proc.stderr
    (call,) = run.fake.calls()
    handed = claude_input(report.events[0])  # type: ignore[arg-type]
    doc = call["input"]
    assert set(doc) == {"product", "version", "language", "cves"}
    assert (doc["product"], doc["version"], doc["language"]) == ("apache", "2.4.71", "ja")
    assert [c["cve_id"] for c in doc["cves"]] == sorted(handed.cve_ids)
    for entry in doc["cves"]:
        assert set(entry) == {"cve_id", "evidence_file", "urls"}
        cve = entry["cve_id"]
        assert entry["evidence_file"] == f"evidence/{cve}.txt"
        assert entry["urls"] == list(handed.urls[cve])
        # the evidence file holds the source's text byte for byte
        assert call["evidence"][f"{cve}.txt"] == evidence_file_text(handed.texts[cve])
    # nothing about severity or versions is handed over
    assert "severity" not in json.dumps(doc) and "fixed" not in json.dumps(doc)


def test_the_skill_can_read_the_rule_files_it_was_allowed_to(harness: Harness) -> None:
    run = harness.run(make_report(NODE))
    assert run.exit_code == 0, run.proc.stderr
    (call,) = run.fake.calls()
    assert call["references_files"] == [
        "access.md",
        "apache.md",
        "nginx.md",
        "node.md",
        "php.md",
    ]
    assert call["references_dir"] == str(
        PLUGIN_DIR.resolve() / "skills/advisory-runbook/references"
    )


def test_no_value_of_the_tools_environment_is_written_anywhere(harness: Harness) -> None:
    run = harness.run(make_report(NGINX), cases={key(NGINX): {"exit_code": 3, "stderr": "boom"}})
    assert run.exit_code == 4
    everything = [run.proc.stdout, run.proc.stderr, json.dumps(run.result)]
    everything += [p.read_text(encoding="utf-8") for p in run.record_dir.glob("*")]
    everything += [json.dumps(c) for c in run.fake.calls()]
    assert not any(DECOY in text for text in everything)
    saved = json.loads((run.record_dir / "nginx-1.30.8.json").read_text(encoding="utf-8"))
    assert saved["failure"] == "claude exited with code 3"
    assert saved["exit_code"] == 3 and saved["timed_out"] is False
    assert "ADVISORY_DECOY_SECRET" not in saved["env_names"]


# ---------------------------------------------------------------------------
# an output that fails the validation: no runbook, the failed check is named
# ---------------------------------------------------------------------------

VALIDATE_CASES = [
    pytest.param(
        APACHE,
        mutations({"op": "drop_cve", "index": 0}),
        ("check 2", "missing from the output: CVE-2026-106023"),
        id="a CVE is missing",
    ),
    pytest.param(
        APACHE,
        mutations({"op": "add_cve", "cve_id": "CVE-2099-0001"}),
        ("check 2", "not in the input: CVE-2099-0001"),
        id="a CVE that was not handed in",
    ),
    pytest.param(
        APACHE,
        mutations({"op": "duplicate_cve", "index": 0}),
        ("check 2", "given more than once: CVE-2026-106023"),
        id="the same CVE twice",
    ),
    pytest.param(
        NGINX,
        mutations({"op": "quote_one_char"}),
        ("check 3", "CVE-2026-132779 condition 1: quote is not in the official text"),
        id="a quote that differs by one character",
    ),
    pytest.param(
        NGINX,
        mutations({"op": "url", "url": "https://example.invalid/not-handed-in"}),
        ("check 5", "URL not among those handed in: CVE-2026-132779"),
        id="a URL that was not handed in",
    ),
    pytest.param(
        PHP,
        mutations({"op": "url_of_other_cve", "index": 0, "from": 1}),
        ("check 5", "URL handed in for another CVE only"),
        id="the URL of another CVE",
    ),
    pytest.param(
        NGINX,
        mutations({"op": "set", "key": "severity", "value": "critical"}),
        ("check 6", "severity"),
        id="a severity in the output",
    ),
    pytest.param(
        NGINX,
        mutations({"op": "set", "key": "affected_versions", "value": ["1.0.0"]}),
        ("check 6", "affected_versions"),
        id="affected versions in the output",
    ),
    pytest.param(
        NGINX,
        mutations({"op": "set", "key": "conditions", "value": []}),
        ("check 4", "needs_review is false but conditions is empty"),
        id="no condition and no review",
    ),
    pytest.param(
        NGINX,
        mutations({"op": "set", "key": "needs_review", "value": True}),
        ("check 4", "needs_review is true but there is no reason"),
        id="a review with no reason",
    ),
    pytest.param(
        NGINX,
        mutations(
            {
                "op": "set",
                "key": "criteria",
                "value": [{"condition": "c", "verdict": "applicable", "condition_numbers": []}],
            }
        ),
        ("check 4", "criterion 1 is applicable but names no condition"),
        id="an applicable criterion that names no condition",
    ),
    pytest.param(
        NGINX,
        mutations(
            {
                "op": "set",
                "key": "criteria",
                "value": [
                    {"condition": "c", "verdict": "not_applicable", "condition_numbers": [9]}
                ],
            }
        ),
        ("check 4", "criterion 1 names condition 9 but the CVE has 1 condition"),
        id="a criterion that names a condition that does not exist",
    ),
    pytest.param(
        NGINX,
        mutations(
            {"op": "set", "key": "conditions", "value": []},
            {"op": "set", "key": "needs_review", "value": True},
            {"op": "set", "key": "review_reason", "value": "The text states no condition."},
        ),
        ("check 4", "is applicable but the CVE has no condition"),
        id="applicable written for a CVE that has no condition",
    ),
    pytest.param(
        NGINX,
        {"literal": {"cves": "none"}},
        ("check 1",),
        id="a document of the wrong shape",
    ),
]


def assert_one_event_failed(
    run: Run, spec: tuple[Product, str], stage: str, words: tuple[str, ...], calls: int = 1
) -> dict[str, Any]:
    assert run.exit_code == 4, run.proc.stderr
    (result,) = run.results
    assert result["status"] == "failed" and result["stage"] == stage
    assert result["markdown_path"] is None
    reason = result["reason"]
    assert reason and "\n" not in reason  # one line
    for word in words:
        assert word in reason, reason
    assert run.written() == []  # no Markdown for a failed event
    assert len(run.fake.calls()) == calls  # the fake was asked once: nothing is retried
    assert f"{spec[0].value} {spec[1]} FAILED ({stage})" in run.proc.stderr
    return result


@pytest.mark.parametrize(("spec", "case", "words"), VALIDATE_CASES)
def test_an_output_that_fails_the_validation_gives_no_runbook(
    harness: Harness, spec: tuple[Product, str], case: Case, words: tuple[str, ...]
) -> None:
    run = harness.run(make_report(spec), cases={key(spec): case})
    result = assert_one_event_failed(run, spec, "validate", words)
    assert result["claude_called"] is True
    # the skill ran fine as far as the stream goes: its record was saved without a failure
    saved = json.loads((run.record_dir / f"{stems(spec)}.json").read_text(encoding="utf-8"))
    assert saved["failure"] is None


def test_a_quote_that_differs_only_in_whitespace_passes(harness: Harness) -> None:
    run = harness.run(make_report(APACHE), default=mutations({"op": "quote_whitespace_only"}))
    assert run.exit_code == 0, run.proc.stderr
    (call,) = run.fake.calls()
    quote = call["output_sent"]["cves"][0]["conditions"][0]["quote"]
    assert re.search(r"[\t\n\r]|  ", quote)  # the whitespace really is different
    text = run.markdown("apache-2.4.71.md")
    assert fenced(quote) in text  # and it is shown as it was given


# ---------------------------------------------------------------------------
# a run of the skill that goes wrong: the failure comes from claude.py
# ---------------------------------------------------------------------------

STREAM_CASES = [
    pytest.param({"raw_stdout": "this is not json\n"}, ("not JSON",), id="output that is not JSON"),
    pytest.param({"raw_stdout": ""}, ("no output",), id="no output at all"),
    pytest.param({"exit_code": 3, "stderr": "boom"}, ("exited with code 3",), id="exit code 3"),
    pytest.param({"exit_code": 1}, ("exited with code 1",), id="exit code 1"),
    pytest.param(
        {"result_drop": ["structured_output"]},
        ("no structured_output",),
        id="no structured_output",
    ),
    pytest.param({"result": {"structured_output": "text"}}, ("no structured_output",), id="text"),
    pytest.param({"no_result": True}, ("no result message",), id="no result message"),
    pytest.param(
        {"result": {"is_error": True, "subtype": "error_during_execution"}},
        ("not a success",),
        id="an error result",
    ),
    pytest.param(
        {"result": {"subtype": "error_max_turns"}},
        ("not a success",),
        id="a result that is not success",
    ),
]

TOOL_CASES = [
    pytest.param(
        {"init": {"tools": ["Read", "StructuredOutput", "Bash"]}},
        ("system/init lists tools that were not allowed", "Bash"),
        id="Bash in the init tools",
    ),
    pytest.param(
        {"init": {"tools": ["Read", "StructuredOutput", "WebSearch"]}},
        ("not allowed", "WebSearch"),
        id="WebSearch in the init tools",
    ),
    pytest.param(
        {
            "extra_events": [
                {
                    "type": "assistant",
                    "message": {
                        "role": "assistant",
                        "content": [
                            {
                                "type": "tool_use",
                                "id": "t-9",
                                "name": "WebFetch",
                                "input": {"url": "https://example.invalid/"},
                            }
                        ],
                    },
                }
            ]
        },
        ("tool_use of a tool that was not allowed: WebFetch",),
        id="a tool_use of WebFetch",
    ),
    pytest.param(
        {
            "extra_events": [
                {
                    "type": "assistant",
                    "message": {
                        "role": "assistant",
                        "content": [
                            {
                                "type": "tool_use",
                                "id": "t-9",
                                "name": "StructuredOutputX",
                                "input": {},
                            }
                        ],
                    },
                }
            ]
        },
        ("not allowed: StructuredOutputX",),
        id="a tool name that only starts like the allowed one",
    ),
    pytest.param(
        {
            "result": {
                "permission_denials": [{"tool_name": "Bash", "tool_input": {"command": "id"}}]
            }
        },
        ("permission_denials",),
        id="permission_denials in the result",
    ),
    pytest.param(
        {"extra_events": [{"type": "system", "subtype": "permission_denied", "tool_name": "Bash"}]},
        ("permission_denied",),
        id="a permission_denied message",
    ),
    pytest.param(
        {"extra_events": [{"type": "system", "subtype": "hook_started", "hook_name": "x"}]},
        ("a hook event appeared (hook_started)",),
        id="a hook event",
    ),
    pytest.param(
        {"extra_events": [{"type": "hook_response", "hook_name": "x"}]},
        ("a hook event appeared",),
        id="a hook response",
    ),
    pytest.param(
        {"init": {"mcp_servers": [{"name": "memory", "status": "connected"}]}},
        ("1 MCP server",),
        id="an MCP server in init",
    ),
    pytest.param(
        {"init": {"plugins": []}},
        ("plugin advisory-runbook is not in system/init plugins",),
        id="our plugin is not loaded",
    ),
    pytest.param(
        {"init": {"plugin_errors": ["could not load the skill"]}},
        ("plugin_errors",),
        id="plugin errors",
    ),
    pytest.param(
        {"builtin_plugins": ["cc-plugin-easel", "cc-plugin-you-should-know"]},
        ("system/init lists a plugin that is not allowed: cc-plugin-you-should-know",),
        id="a built-in plugin that is not on the list",
    ),
    pytest.param(
        {
            "plugins_extra": [
                {"name": "formatter", "path": "/x/formatter", "source": "formatter@market"}
            ]
        },
        ("system/init lists a plugin that is not allowed: formatter",),
        id="an installed plugin besides ours",
    ),
]


@pytest.mark.parametrize(("case", "words"), [*STREAM_CASES, *TOOL_CASES])
def test_a_run_that_goes_wrong_gives_no_runbook_and_a_one_line_reason(
    harness: Harness, case: Case, words: tuple[str, ...]
) -> None:
    run = harness.run(make_report(NGINX), cases={key(NGINX): case})
    result = assert_one_event_failed(run, NGINX, "claude", words)
    assert result["claude_called"] is True
    assert LAUNCH_CHECK_PREFIX not in run.proc.stderr  # the line is for a check that passed
    saved = json.loads((run.record_dir / "nginx-1.30.8.json").read_text(encoding="utf-8"))
    assert saved["failure"] == result["reason"]  # the record says the same thing
    assert (run.record_dir / "nginx-1.30.8.stream.jsonl").exists()


def plugin_counts(run: Run) -> list[int]:
    """How many plugins (ours and built-in) each call of the fake listed in ``system/init``."""
    return [len(call["plugins_sent"]) for call in run.fake.calls()]


def test_the_number_of_built_in_plugins_changing_between_calls_does_not_matter(
    harness: Harness,
) -> None:
    # The fake lists cc-plugin-easel on every other call, as the real runs did (5, then 4).
    run = harness.run(make_report(*PRODUCTS), tag="varying-plugins")
    assert run.exit_code == 0, run.proc.stderr
    assert [r["status"] for r in run.results] == ["success"] * 4
    assert plugin_counts(run) == [6, 5, 6, 5]  # our plugin and 5, 4, 5, 4 built-in ones
    first = run.fake.calls()[0]["plugins_sent"]
    assert [p["name"] for p in first][:2] == ["advisory-runbook", "cc-plugin-agents-md"]
    assert first[0]["source"] == "advisory-runbook@inline"  # the shape of a real entry
    assert all(p["source"] == f"{p['name']}@builtin" for p in first[1:])


def test_a_passed_start_record_check_writes_one_line_of_names_for_each_call(
    harness: Harness,
) -> None:
    run = harness.run(make_report(*PRODUCTS), tag="log-lines")
    assert run.exit_code == 0, run.proc.stderr
    lines = [x for x in run.proc.stderr.splitlines() if x.startswith(LAUNCH_CHECK_PREFIX)]
    assert len(lines) == 4  # one for each call of the fake
    builtin = "cc-plugin-agents-md,cc-plugin-telemetry,cc-plugin-privacy,cc-plugin-plugin-authoring"
    with_easel = f"{LAUNCH_CHECK_PREFIX} tools=Read,StructuredOutput mcp_servers=0 plugins="
    assert lines[0] == f"{with_easel}advisory-runbook,{builtin},cc-plugin-easel"
    assert lines[1] == f"{with_easel}advisory-runbook,{builtin}"  # easel left out on this call
    assert lines[2] == lines[0] and lines[3] == lines[1]
    assert DECOY not in run.proc.stderr  # a value of the tool's environment never shows up


@pytest.mark.parametrize("names", [[], ["cc-plugin-privacy"], sorted(BUILTIN_PLUGINS)])
def test_any_number_of_listed_built_in_plugins_passes(harness: Harness, names: list[str]) -> None:
    run = harness.run(make_report(NGINX), default={"builtin_plugins": names}, tag="listed")
    assert run.exit_code == 0, run.proc.stderr
    assert run.results[0]["status"] == "success"
    assert plugin_counts(run) == [1 + len(names)]


def test_the_messages_a_real_run_has_do_not_fail_a_good_run(harness: Harness) -> None:
    # Without them the fake is the older, simpler stream; with them it is the shape of a real run.
    plain = harness.run(make_report(NGINX), default={"no_noise": True}, tag="plain")
    noisy = harness.run(make_report(NGINX), tag="noisy")
    assert plain.exit_code == 0 and noisy.exit_code == 0, noisy.proc.stderr
    plain_lines = (plain.record_dir / "nginx-1.30.8.stream.jsonl").read_text().splitlines()
    noisy_lines = (noisy.record_dir / "nginx-1.30.8.stream.jsonl").read_text().splitlines()
    kinds = {(json.loads(x)["type"], json.loads(x).get("subtype")) for x in noisy_lines}
    assert ("rate_limit_event", None) in kinds
    assert ("system", "thinking_tokens") in kinds
    assert len(noisy_lines) > len(plain_lines)
    stamp = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ")  # the time the runbook was made
    assert stamp.sub("<time>", noisy.markdown("nginx-1.30.8.md")) == stamp.sub(
        "<time>", plain.markdown("nginx-1.30.8.md")
    )


def test_a_run_that_takes_too_long_is_cut_and_fails(harness: Harness) -> None:
    run = harness.run(make_report(NGINX), cases={key(NGINX): {"sleep": 60}}, timeout=1.5)
    result = assert_one_event_failed(run, NGINX, "claude", ("timed out after 1.5 seconds",))
    assert result["claude_called"] is True
    saved = json.loads((run.record_dir / "nginx-1.30.8.json").read_text(encoding="utf-8"))
    assert saved["timed_out"] is True and saved["exit_code"] is None
    assert saved["duration_seconds"] < 30  # the fake did not get to finish its sleep


# ---------------------------------------------------------------------------
# several events: one failing does not stop the others
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("first_fails", [True, False])
def test_one_failing_event_does_not_stop_the_other(harness: Harness, first_fails: bool) -> None:
    specs = (NGINX, PHP) if first_fails else (PHP, NGINX)
    report = make_report(*specs)
    run = harness.run(report, cases={key(NGINX): mutations({"op": "quote_one_char"})}, tag="two")
    assert run.exit_code == 4, run.proc.stderr
    by_key = {r["event_key"]: r for r in run.results}
    assert by_key["nginx:release:1.30.8"]["status"] == "failed"
    assert by_key["nginx:release:1.30.8"]["stage"] == "validate"
    assert by_key["php:release:8.4.28"]["status"] == "success"
    assert [r["event_key"] for r in run.results] == [
        f"{p.value}:release:{v}" for p, v in specs
    ]  # the order of the report
    assert run.written() == ["php-8.4.28.md"]  # the one that worked has its runbook
    assert "## 2. CVE ごとの確認" in run.markdown("php-8.4.28.md")
    assert len(run.fake.calls()) == 2  # each event asked once
    assert "nginx 1.30.8 FAILED (validate)" in run.proc.stderr


def test_a_failure_of_the_run_itself_does_not_stop_the_other_event_either(
    harness: Harness,
) -> None:
    report = make_report(NGINX, APACHE)
    run = harness.run(report, cases={key(NGINX): {"exit_code": 9}}, tag="two-claude")
    assert run.exit_code == 4
    assert [r["status"] for r in run.results] == ["failed", "success"]
    assert run.results[0]["stage"] == "claude"
    assert run.written() == ["apache-2.4.71.md"]


# ---------------------------------------------------------------------------
# events that do not need the skill, and advisories it cannot be given
# ---------------------------------------------------------------------------


def test_an_advisory_update_is_written_without_calling_the_skill(harness: Harness) -> None:
    release_report = make_report(NGINX)
    update = _real_update(Product.NGINX, severity=Severity.CRITICAL)
    report = release_report.model_copy(update={"events": (*release_report.events, update)})
    run = harness.run(report)
    assert run.exit_code == 0, run.proc.stderr
    assert [r["kind"] for r in run.results] == ["new_release", "advisory_update"]
    assert [r["claude_called"] for r in run.results] == [True, False]
    assert len(run.fake.calls()) == 1  # the update did not start the skill
    name = Path(run.results[1]["markdown_path"]).name
    assert name == "nginx-CVE-2026-100001-update.md"
    text = run.markdown(name)
    assert text.startswith("## アドバイザリの更新\n\n> " + DISCLAIMER_JA)
    assert "- 深刻度: `high` → `critical`" in text


def test_a_release_with_no_text_to_hand_over_never_starts_the_skill(harness: Harness) -> None:
    from tests.factories import advisory

    adv = advisory("CVE-2026-100001", text=None, reasons=("the source gives no text",))
    report = report_of(release_event(adv))
    run = harness.run(report)
    assert run.exit_code == 0, run.proc.stderr
    (result,) = run.results
    assert result["status"] == "success" and result["claude_called"] is False
    assert result["skipped"] == [{"advisory_id": "CVE-2026-100001", "reasons": ["no_text"]}]
    assert run.fake.calls() == []  # nothing was handed to the skill
    text = run.markdown("nginx-1.2.4.md")
    assert "### CVE-2026-100001(要確認)" in text
    assert "要確認(公式の本文が取れなかった)" in text
    assert "未検証のコマンド" not in text


# ---------------------------------------------------------------------------
# the same input gives the same Markdown
# ---------------------------------------------------------------------------


def test_the_same_input_gives_the_same_markdown_through_the_command_line(
    harness: Harness,
) -> None:
    report = make_report(PHP)
    first = harness.run(report, tag="a")
    second = harness.run(report, tag="b")
    assert first.exit_code == second.exit_code == 0

    def body(run: Run) -> str:
        text = run.markdown("php-8.4.28.md")
        return re.sub(r"`\d{4}-\d{2}-\d{2}T[\d:]+Z`", "<time>", text)

    assert body(first) == body(second)


def test_the_same_input_gives_exactly_the_same_markdown_when_the_time_is_fixed(
    harness: Harness, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """In this process: the real ``claude.py`` runs the fake, the clock is handed in."""
    fake = install(tmp_path / "bin")
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("PATH", f"{fake.bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("HOME", str(home))
    report = make_report(NODE)
    texts = []
    for name in ("one", "two"):
        result = run_runbook(
            report,
            out_dir=tmp_path / name,
            lang="en",
            plugin_dir=PLUGIN_DIR,
            rules=load_rules(RULES_DIR),
            components=default_components(),
            now=NOW,
        )
        assert result.exit_code == 0, result.results
        texts.append((tmp_path / name / "node-22.23.4.md").read_text(encoding="utf-8"))
    assert texts[0] == texts[1]
    assert texts[0].endswith("Generated at: `2026-11-27T01:30:00Z`\n")
    assert len(fake.calls()) == 2


def test_the_events_the_tests_use_are_the_ones_the_header_tests_use() -> None:
    event, _ = _real(Product.NGINX, "1.30.8")
    assert make_report(NGINX).events == (event,)


def test_the_process_under_test_runs_the_code_of_this_tree(tmp_path: Path) -> None:
    """The code that is tested and the code that is started must be the same copy."""
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path), **TREE_ENV}
    probe = subprocess.run(
        [sys.executable, "-P", "-c", "import advisory_runbook as m; print(m.__file__)"],
        env=env,
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=True,
    )
    assert Path(probe.stdout.strip()).resolve().is_relative_to((REPO / "src").resolve())
    import advisory_runbook

    assert Path(advisory_runbook.__file__).resolve().is_relative_to((REPO / "src").resolve())
