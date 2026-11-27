"""Tests of the GitHub Actions workflows.

The workflow files are read as YAML (and as text where comments matter), so the checks do not
rely on what a file says about itself. The shell steps that decide something (the check of the
manual inputs, the install of Claude Code, the record branch) are also run for real, offline:
``curl`` and ``gpg`` are replaced by small stand-ins, and the "GitHub" is a bare repository on
disk. Nothing here touches the network, GitHub, Slack or a real ``claude``.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import subprocess
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
WORKFLOWS = ROOT / ".github" / "workflows"
NAMES = ("ci", "scheduled", "manual")

PINNED_CLAUDE = "2.1.332"
KEY_FINGERPRINT = "31DDDE24DDFAB679F42D7BD2BAA929FF1A7ECACE"
RECORD_BRANCH = "advisory-runbook-state"
#: A secret value used only in these tests.
FAKE_TOKEN = "test-token-0123456789"

RUN_SECRETS = {
    "GITHUB_TOKEN": "secrets.GITHUB_TOKEN",
    "CLAUDE_CODE_OAUTH_TOKEN": "secrets.CLAUDE_CODE_OAUTH_TOKEN",
    "ANTHROPIC_API_KEY": "secrets.ANTHROPIC_API_KEY",
    "SLACK_WEBHOOK_URL": "secrets.SLACK_WEBHOOK_URL",
    "GENERIC_WEBHOOK_URL": "secrets.GENERIC_WEBHOOK_URL",
    "GENERIC_WEBHOOK_SECRET": "secrets.GENERIC_WEBHOOK_SECRET",
}

Doc = dict[str, Any]
Step = dict[str, Any]


# ---------------------------------------------------------------------------------------------
# helpers


def text_of(name: str) -> str:
    return (WORKFLOWS / f"{name}.yml").read_text(encoding="utf-8")


def load(name: str) -> Doc:
    doc = yaml.safe_load(text_of(name))
    assert isinstance(doc, dict)
    return doc


def triggers(doc: Doc) -> dict[str, Any]:
    """The ``on`` block (YAML 1.1 reads the bare key ``on`` as ``True``)."""
    raw: dict[Any, Any] = doc
    block = raw["on"] if "on" in raw else raw[True]
    assert isinstance(block, dict)
    return block


def jobs_of(doc: Doc) -> dict[str, Doc]:
    jobs = doc["jobs"]
    assert isinstance(jobs, dict)
    return jobs


def steps_of(doc: Doc) -> list[Step]:
    steps: list[Step] = []
    for job in jobs_of(doc).values():
        steps.extend(job["steps"])
    return steps


def step_by(doc: Doc, *, step_id: str | None = None, name: str | None = None) -> Step:
    found = [
        s
        for s in steps_of(doc)
        if (step_id is not None and s.get("id") == step_id)
        or (name is not None and s.get("name") == name)
    ]
    assert len(found) == 1, (step_id, name, len(found))
    return found[0]


def run_scripts(doc: Doc) -> list[str]:
    return [s["run"] for s in steps_of(doc) if "run" in s]


def code_lines(script: str) -> list[str]:
    """The lines of a script that are not comments, with ``\\`` continuations joined."""
    joined = script.replace("\\\n", " ")
    return [
        ln.strip() for ln in joined.splitlines() if ln.strip() and not ln.strip().startswith("#")
    ]


def bash(
    script: str, env: Mapping[str, str], cwd: Path, *, shims: Path | None = None
) -> subprocess.CompletedProcess[str]:
    """Run a workflow ``run:`` script the way Actions does (``bash -eo pipefail``)."""
    path = os.environ["PATH"] if shims is None else f"{shims}{os.pathsep}{os.environ['PATH']}"
    full = {
        "PATH": path,
        "HOME": str(cwd),
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_TERMINAL_PROMPT": "0",
        **env,
    }
    return subprocess.run(
        ["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", script],
        env=full,
        cwd=cwd,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


# ---------------------------------------------------------------------------------------------
# the files and the common rules


def test_the_three_workflow_files_exist_and_parse() -> None:
    for name in NAMES:
        doc = load(name)
        assert doc["name"] == name
        assert jobs_of(doc)


def test_no_run_script_has_an_expression_in_it() -> None:
    """Values reach a script only through ``env:`` (so an input cannot become shell code)."""
    for name in NAMES:
        for script in run_scripts(load(name)):
            assert "${{" not in script, (name, script[:80])


def test_inputs_are_used_only_inside_env_blocks() -> None:
    for step in steps_of(load("manual")):
        for key, value in step.items():
            if key != "env":
                assert "inputs." not in json.dumps(value), (step.get("name"), key)


def test_every_external_action_is_pinned_to_a_commit_hash_with_its_tag_noted() -> None:
    seen = 0
    for name in NAMES:
        for line in text_of(name).splitlines():
            match = re.search(r"\buses:\s*(\S+)", line)
            if not match:
                continue
            seen += 1
            ref = match.group(1)
            assert re.fullmatch(r"[\w.-]+/[\w./-]+@[0-9a-f]{40}", ref), (name, line)
            assert re.search(r"#\s*v\d+(\.\d+)*\s*$", line), (name, line)
    assert seen >= 5  # ci: 2, scheduled: 2, manual: 2


def test_workflows_read_with_bash_and_do_not_trace_or_dump_the_environment() -> None:
    for name in ("scheduled", "manual"):
        doc = load(name)
        assert doc["defaults"]["run"]["shell"] == "bash"
        for script in run_scripts(doc):
            for line in code_lines(script):
                assert not re.search(r"\bset\s+-[a-zA-Z]*x", line), (name, line)
                assert "xtrace" not in line
                assert not re.fullmatch(r"(env|printenv)(\s.*)?", line), (name, line)
                for secret in RUN_SECRETS:
                    if re.match(r"(echo|printf)\b", line):
                        assert f"${secret}" not in line and f"${{{secret}}}" not in line


def test_every_job_has_a_time_limit() -> None:
    for name in NAMES:
        for job in jobs_of(load(name)).values():
            limit = job["timeout-minutes"]
            assert isinstance(limit, int)
            assert 1 <= limit <= 120


def test_there_is_no_pipe_to_shell_in_any_workflow() -> None:
    patterns = [
        re.compile(r"\b(curl|wget)\b[^\n]*\|\s*(sudo\s+)?(ba|z|k|da|a)?sh\b"),
        re.compile(r"\b(ba|z|k|da|a)?sh\s+<\(\s*(curl|wget)\b"),
        re.compile(r"\bbash\s+-s\b"),
        re.compile(r"\b(curl|wget)\b[^\n]*\|\s*(python3?|perl|ruby|node)\b"),
    ]
    for name in NAMES:
        for script in run_scripts(load(name)):
            for line in code_lines(script):
                for pattern in patterns:
                    assert not pattern.search(line), (name, line)


# ---------------------------------------------------------------------------------------------
# ci.yml


def test_ci_is_read_only_and_tests_python_312() -> None:
    doc = load("ci")
    assert doc["permissions"] == {"contents": "read"}
    matrix = jobs_of(doc)["check"]["strategy"]["matrix"]["python-version"]
    assert "3.12" in matrix
    checkout = [s for s in steps_of(doc) if str(s.get("uses", "")).startswith("actions/checkout@")]
    assert len(checkout) == 1
    assert checkout[0]["with"]["persist-credentials"] is False
    installs = " ".join(run_scripts(doc))
    assert "requirements-dev.txt" in installs


def test_pyyaml_is_a_dev_dependency_with_hashes() -> None:
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    dev = pyproject.split("[project.optional-dependencies]")[1].split("[tool.")[0]
    assert '"pyyaml' in dev
    assert '"types-pyyaml' in dev
    requirements = (ROOT / "requirements-dev.txt").read_text(encoding="utf-8")
    for package in ("pyyaml", "types-pyyaml"):
        block = re.search(
            rf"^{package}==\S+ \\\n((?:\s+--hash=sha256:[0-9a-f]{{64}}.*\n)+)", requirements, re.M
        )
        assert block, package


# ---------------------------------------------------------------------------------------------
# scheduled.yml and manual.yml: the same frame


def test_both_runs_share_one_concurrency_group_and_never_cancel_a_run_in_progress() -> None:
    scheduled = load("scheduled")["concurrency"]
    manual = load("manual")["concurrency"]
    assert scheduled == manual
    assert scheduled["cancel-in-progress"] is False
    assert isinstance(scheduled["group"], str) and scheduled["group"]
    assert "${{" not in scheduled["group"]


def test_permissions_are_written_down_and_are_only_what_is_needed() -> None:
    scheduled = load("scheduled")
    manual = load("manual")
    assert scheduled["permissions"] == {"contents": "write", "issues": "write"}
    assert manual["permissions"] == {"contents": "read", "issues": "write"}
    for doc in (scheduled, manual):
        for job in jobs_of(doc).values():
            assert "permissions" not in job  # the one explicit block above is the whole truth


def test_the_install_steps_of_the_two_runs_are_the_same_text() -> None:
    names = [
        "Check out the code",
        "Set up Python",
        "Install the tool",
        "Install Claude Code (pinned and verified)",
        "Make an empty settings folder for Claude Code",
    ]
    for name in names:
        assert step_by(load("scheduled"), name=name) == step_by(load("manual"), name=name), name


def test_claude_code_is_pinned_to_the_checked_version_and_the_key_to_its_fingerprint() -> None:
    for name in ("scheduled", "manual"):
        env = jobs_of(load(name))["run"]["env"]
        assert env["CLAUDE_CODE_VERSION"] == PINNED_CLAUDE
        assert env["CLAUDE_CODE_KEY_FINGERPRINT"] == KEY_FINGERPRINT
        script = step_by(load(name), step_id="install")["run"]
        for needle in ("gpg", "--verify", "sha256sum", "manifest.json.sig", "--version"):
            assert needle in script, (name, needle)


def test_secrets_reach_only_the_steps_that_need_them_and_never_the_job_env() -> None:
    allowed = {
        "scheduled": {
            "Check out the record branch": {"GITHUB_TOKEN"},
            "Push the record": {"GITHUB_TOKEN"},
            "Run": set(RUN_SECRETS),
        },
        "manual": {"Run": set(RUN_SECRETS)},
    }
    for name in ("scheduled", "manual"):
        doc = load(name)
        assert "env" not in doc
        assert not any("secrets." in str(v) for v in jobs_of(doc)["run"]["env"].values())
        for step in steps_of(doc):
            used = {k for k, v in (step.get("env") or {}).items() if "secrets." in str(v)}
            assert used == allowed[name].get(step.get("name", ""), set()), (name, step.get("name"))
            for key in used:
                assert step["env"][key] == f"${{{{ {RUN_SECRETS[key]} }}}}"
            assert "secrets." not in json.dumps({k: v for k, v in step.items() if k != "env"})


def test_the_run_step_gets_the_settings_the_tool_reads() -> None:
    for name in ("scheduled", "manual"):
        env = step_by(load(name), step_id="run")["env"]
        assert env["GITHUB_REPOSITORY"] == "${{ github.repository }}"
        assert env["ADVISORY_RUNBOOK_LANG"] == "${{ vars.ADVISORY_RUNBOOK_LANG }}"
        script = step_by(load(name), step_id="run")["run"]
        assert '--lang "${ADVISORY_RUNBOOK_LANG:-ja}"' in script
        assert "--plugin-dir" in script and "plugin" in script


def test_the_settings_folder_of_claude_code_is_made_new_for_the_job() -> None:
    step = step_by(load("scheduled"), name="Make an empty settings folder for Claude Code")
    assert "mktemp -d" in step["run"] and "$RUNNER_TEMP" in step["run"]
    assert "CLAUDE_CONFIG_DIR" in step["run"] and "$GITHUB_ENV" in step["run"]


# ---------------------------------------------------------------------------------------------
# scheduled.yml


def test_scheduled_runs_every_six_hours_by_default_and_can_be_started_by_hand() -> None:
    doc = load("scheduled")
    on = triggers(doc)
    assert "workflow_dispatch" in on
    crons = [item["cron"] for item in on["schedule"]]
    assert len(crons) == 1
    minute, hour, day, month, weekday = crons[0].split()
    assert hour == "*/6" and day == month == weekday == "*"
    assert minute.isdigit() and 0 <= int(minute) < 60
    lines = text_of("scheduled").splitlines()
    index = next(i for i, ln in enumerate(lines) if "- cron:" in ln)
    assert "ここを変えると頻度が変わる" in lines[index - 1]


def test_scheduled_pushes_only_the_record_branch_and_commits_only_the_record_files() -> None:
    doc = load("scheduled")
    assert jobs_of(doc)["run"]["env"]["RECORD_BRANCH"] == RECORD_BRANCH
    checkout = step_by(doc, name="Check out the code")
    assert checkout["with"]["persist-credentials"] is False
    pushes: list[str] = []
    commits: list[str] = []
    for script in run_scripts(doc):
        for line in code_lines(script):
            if re.search(r"\bgit\b.*\bpush\b", line):
                pushes.append(line)
            if re.search(r"\bgit\b.*\bcommit\b", line):
                commits.append(line)
            assert not re.search(r"git\s+add\s+(-A|--all|\.|-u)(\s|$)", line), line
            assert not re.search(r"commit\b.*\s-[a-z]*a[a-z]*(\s|$)", line), line
            assert not re.search(r"\b(main|master)\b", line), line
    assert len(pushes) == 1
    assert pushes[0].endswith('origin "HEAD:refs/heads/${RECORD_BRANCH}"')
    assert len(commits) == 1
    assert commits[0].endswith('-- "${files[@]}"')
    assert "state.json failures.json" in step_by(doc, name="Push the record")["run"]


def test_the_record_is_pushed_after_a_run_that_ended_with_0_or_8_and_the_run_still_ends_red() -> (
    None
):
    doc = load("scheduled")
    push = step_by(doc, name="Push the record")
    assert (
        push["if"]
        == "${{ steps.run.outputs.exit_code == '0' || steps.run.outputs.exit_code == '8' }}"
    )
    finish = step_by(doc, name="Finish")
    assert "always()" in finish["if"]
    assert finish["env"]["EXIT_CODE"] == "${{ steps.run.outputs.exit_code }}"
    run = step_by(doc, step_id="run")["run"]
    assert "|| code=$?" in run and "exit_code=$code" in run  # the run step itself never ends red
    names = [s.get("name") for s in steps_of(doc)]
    assert names.index("Run") < names.index("Push the record") < names.index("Finish")


def test_the_run_step_keeps_its_working_files_out_of_the_record_branch() -> None:
    run = step_by(load("scheduled"), step_id="run")["run"]
    assert '--state-dir "$RUNNER_TEMP/record"' in run
    assert 'out="$RUNNER_TEMP/out"' in run and '--out-dir "$out"' in run


# ---------------------------------------------------------------------------------------------
# manual.yml


def test_manual_takes_a_product_from_a_choice_of_four_and_a_version() -> None:
    inputs = triggers(load("manual"))["workflow_dispatch"]["inputs"]
    assert set(inputs) == {"product", "version"}
    assert inputs["product"]["type"] == "choice"
    assert inputs["product"]["options"] == ["nginx", "apache", "php", "node"]
    assert inputs["product"]["required"] is True
    assert inputs["version"]["type"] == "string"
    assert inputs["version"]["required"] is True
    assert set(triggers(load("manual"))) == {"workflow_dispatch"}


def test_manual_checks_the_inputs_before_anything_else_and_passes_them_through_env() -> None:
    doc = load("manual")
    first = steps_of(doc)[0]
    assert first["id"] == "inputs"
    assert first["env"] == {
        "INPUT_PRODUCT": "${{ inputs.product }}",
        "INPUT_VERSION": "${{ inputs.version }}",
    }
    assert "=~ ^[0-9]+\\.[0-9]+\\.[0-9]+$" in first["run"]
    run = step_by(doc, step_id="run")
    assert run["env"]["RUN_PRODUCT"] == "${{ steps.inputs.outputs.product }}"
    assert run["env"]["RUN_VERSION"] == "${{ steps.inputs.outputs.version }}"
    assert '--product "$RUN_PRODUCT"' in run["run"]
    assert '--version "$RUN_VERSION"' in run["run"]


@pytest.mark.parametrize(
    ("product", "version"),
    [("nginx", "1.30.3"), ("apache", "2.4.66"), ("php", "8.4.28"), ("node", "22.12.0")],
)
def test_the_input_check_lets_a_good_product_and_version_through(
    tmp_path: Path, product: str, version: str
) -> None:
    out = tmp_path / "output"
    script = step_by(load("manual"), step_id="inputs")["run"]
    result = bash(
        script,
        {"INPUT_PRODUCT": product, "INPUT_VERSION": version, "GITHUB_OUTPUT": str(out)},
        tmp_path,
    )
    assert result.returncode == 0, result.stderr
    assert out.read_text() == f"product={product}\nversion={version}\n"


@pytest.mark.parametrize(
    ("product", "version"),
    [
        ("nginx", "1.30"),
        ("nginx", "1.30.3.4"),
        ("nginx", "v1.30.3"),
        ("nginx", "1.30.3\n9.9.9"),
        ("nginx", "1.30.3; echo pwned"),
        ("nginx", "$(id).1.1"),
        ("nginx", "`id`.1.1"),
        ("nginx", "1.30.3 "),
        ("nginx", " 1.30.3"),
        ("nginx", ""),
        ("nginx", "1.30.x"),
        ("nginx", "\uff11.30.3"),
        ("nginx\nphp", "1.30.3"),
        ("NGINX", "1.30.3"),
        ("nginx2", "1.30.3"),
        ("../etc", "1.30.3"),
        ("", "1.30.3"),
        ("ngin", "1.30.3"),
    ],
)
def test_the_input_check_stops_anything_else(tmp_path: Path, product: str, version: str) -> None:
    out = tmp_path / "output"
    script = step_by(load("manual"), step_id="inputs")["run"]
    result = bash(
        script,
        {"INPUT_PRODUCT": product, "INPUT_VERSION": version, "GITHUB_OUTPUT": str(out)},
        tmp_path,
    )
    assert result.returncode == 64, (result.stdout, result.stderr)
    assert not out.exists() or out.read_text() == ""
    assert "pwned" not in result.stdout.replace("echo pwned", "")


def test_manual_never_touches_the_record_branch_or_writes_to_the_repository() -> None:
    text = text_of("manual")
    doc = load("manual")
    assert RECORD_BRANCH not in text
    assert "RECORD_BRANCH" not in text
    assert "--state-dir" not in text
    assert "contents: write" not in text
    for script in run_scripts(doc):
        for line in code_lines(script):
            assert not re.search(r"\bgit\b", line), line
    checkout = [s for s in steps_of(doc) if str(s.get("uses", "")).startswith("actions/checkout@")]
    assert len(checkout) == 1
    assert checkout[0]["with"]["persist-credentials"] is False
    assert checkout[0]["with"].get("ref") is None


# ---------------------------------------------------------------------------------------------
# running the shell steps for real, offline


FAKE_CURL = """#!/bin/bash
# Stand-in for curl: copies a local file for each known URL and logs the URL.
out=""
url=""
while [ "$#" -gt 0 ]; do
  case "$1" in
    --output) out="$2"; shift 2 ;;
    --retry|--proto) shift 2 ;;
    -*) shift ;;
    *) url="$1"; shift ;;
  esac
done
echo "$url" >> "$FAKE_DIR/urls.log"
case "$url" in
  */keys/claude-code.asc) printf 'key' > "$out" ;;
  */manifest.json) cp "$FAKE_DIR/manifest.json" "$out" ;;
  */manifest.json.sig) printf 'sig' > "$out" ;;
  */linux-x64/claude) cp "$FAKE_DIR/claude" "$out" ;;
  *) echo "unexpected url: $url" >&2; exit 22 ;;
esac
"""

FAKE_GPG = """#!/bin/bash
# Stand-in for gpg: --import does nothing; --verify prints the canned status lines.
for arg in "$@"; do
  case "$arg" in
    --import) exit 0 ;;
    --verify) cat "$FAKE_DIR/gpg_status"; exit "$(cat "$FAKE_DIR/gpg_rc")" ;;
  esac
done
exit 2
"""

FAKE_UNAME = """#!/bin/bash
if [ "${1:-}" = "-m" ]; then echo "${FAKE_MACHINE:-x86_64}"; else exec /usr/bin/uname "$@"; fi
"""


def _status(
    primary: str,
    signing: str = "1111111111111111111111111111111111111111",
    *,
    good: bool = True,
    valid: bool = True,
) -> str:
    lines = ["[GNUPG:] NEWSIG"]
    if good:
        lines.append("[GNUPG:] GOODSIG BAA929FF1A7ECACE Anthropic Claude Code Release Signing")
    if valid:
        lines.append(f"[GNUPG:] VALIDSIG {signing} 2026-11-25 1795566300 0 4 0 22 10 00 {primary}")
    lines.append("[GNUPG:] TRUST_UNDEFINED 0 pgp")
    return "\n".join(lines) + "\n"


class Install:
    """The install step with its tools replaced; ``prepare`` sets what the stand-ins serve."""

    def __init__(self, root: Path) -> None:
        self.dir = root / "fake"
        self.shims = root / "shims"
        self.temp = root / "runner_temp"
        self.github_path = root / "github_path"
        for folder in (self.dir, self.shims, self.temp):
            folder.mkdir()
        self.github_path.write_text("")
        for name, body in (("curl", FAKE_CURL), ("gpg", FAKE_GPG), ("uname", FAKE_UNAME)):
            shim = self.shims / name
            shim.write_text(body)
            shim.chmod(shim.stat().st_mode | stat.S_IXUSR)
        self.prepare()

    def prepare(
        self,
        *,
        shown: str = f"{PINNED_CLAUDE} (Claude Code)",
        listed_checksum: str | None = None,
        manifest_version: str = PINNED_CLAUDE,
        status: str | None = None,
        gpg_rc: int = 0,
    ) -> None:
        binary = f"#!/bin/sh\necho '{shown}'\n"
        (self.dir / "claude").write_text(binary)
        checksum = listed_checksum or hashlib.sha256(binary.encode()).hexdigest()
        manifest = {
            "version": manifest_version,
            "platforms": {"linux-x64": {"checksum": checksum, "size": len(binary)}},
        }
        (self.dir / "manifest.json").write_text(json.dumps(manifest))
        (self.dir / "gpg_status").write_text(
            status if status is not None else _status(KEY_FINGERPRINT)
        )
        (self.dir / "gpg_rc").write_text(str(gpg_rc))

    def run(
        self, *, machine: str = "x86_64", fingerprint: str = KEY_FINGERPRINT
    ) -> subprocess.CompletedProcess[str]:
        script = step_by(load("scheduled"), step_id="install")["run"]
        return bash(
            script,
            {
                "CLAUDE_CODE_VERSION": PINNED_CLAUDE,
                "CLAUDE_CODE_KEY_FINGERPRINT": fingerprint,
                "RUNNER_TEMP": str(self.temp),
                "GITHUB_PATH": str(self.github_path),
                "FAKE_DIR": str(self.dir),
                "FAKE_MACHINE": machine,
            },
            self.temp,
            shims=self.shims,
        )

    def installed(self) -> bool:
        return (self.temp / "claude-bin" / "claude").exists()


def test_install_puts_the_checked_binary_on_the_path(tmp_path: Path) -> None:
    install = Install(tmp_path)
    result = install.run()
    assert result.returncode == 0, result.stderr
    assert install.installed()
    assert install.github_path.read_text() == f"{install.temp / 'claude-bin'}\n"
    assert f"claude --version: {PINNED_CLAUDE} (Claude Code)" in result.stdout
    urls = (install.dir / "urls.log").read_text().split()
    assert urls and all(u.startswith("https://downloads.claude.ai/") for u in urls)
    assert (
        f"https://downloads.claude.ai/claude-code-releases/{PINNED_CLAUDE}/linux-x64/claude" in urls
    )
    assert not any("install.sh" in u for u in urls)


def test_install_accepts_the_pinned_key_as_the_signing_key_or_its_primary_key(
    tmp_path: Path,
) -> None:
    install = Install(tmp_path)
    install.prepare(status=_status("2222222222222222222222222222222222222222", KEY_FINGERPRINT))
    assert install.run().returncode == 0


@pytest.mark.parametrize(
    "case",
    [
        "other key",
        "no good signature line",
        "no valid signature line",
        "gpg says no",
        "checksum differs",
        "manifest is for another version",
        "binary reports another version",
    ],
)
def test_install_stops_and_names_no_secret_when_a_check_fails(tmp_path: Path, case: str) -> None:
    install = Install(tmp_path)
    if case == "other key":
        install.prepare(status=_status("3333333333333333333333333333333333333333"))
    elif case == "no good signature line":
        install.prepare(status=_status(KEY_FINGERPRINT, good=False))
    elif case == "no valid signature line":
        install.prepare(status=_status(KEY_FINGERPRINT, valid=False))
    elif case == "gpg says no":
        install.prepare(gpg_rc=1)
    elif case == "checksum differs":
        install.prepare(listed_checksum="0" * 64)
    elif case == "manifest is for another version":
        install.prepare(manifest_version="2.1.331")
    else:
        install.prepare(shown="2.1.400 (Claude Code)")
    result = install.run()
    assert result.returncode != 0, case
    assert "::error::" in result.stdout
    if case != "binary reports another version":
        assert not install.installed(), case
    assert install.github_path.read_text() in ("", f"{install.temp / 'claude-bin'}\n")


def test_install_refuses_a_machine_it_has_no_pinned_binary_for(tmp_path: Path) -> None:
    install = Install(tmp_path)
    result = install.run(machine="aarch64")
    assert result.returncode != 0
    assert not (install.dir / "urls.log").exists()
    assert not install.installed()


def test_install_stops_when_the_key_fingerprint_is_not_the_pinned_one(tmp_path: Path) -> None:
    install = Install(tmp_path)
    result = install.run(fingerprint="4" * 40)
    assert result.returncode != 0
    assert not install.installed()


def test_the_settings_folder_step_makes_a_private_empty_folder(tmp_path: Path) -> None:
    github_env = tmp_path / "github_env"
    temp = tmp_path / "temp"
    temp.mkdir()
    script = step_by(load("scheduled"), name="Make an empty settings folder for Claude Code")["run"]
    result = bash(script, {"RUNNER_TEMP": str(temp), "GITHUB_ENV": str(github_env)}, tmp_path)
    assert result.returncode == 0, result.stderr
    line = github_env.read_text().strip()
    assert line.startswith("CLAUDE_CONFIG_DIR=")
    folder = Path(line.split("=", 1)[1])
    assert folder.parent == temp
    assert folder.is_dir() and list(folder.iterdir()) == []
    assert stat.S_IMODE(folder.stat().st_mode) == 0o700


def test_finish_ends_with_the_exit_code_of_the_run(tmp_path: Path) -> None:
    script = step_by(load("scheduled"), name="Finish")["run"]
    for code in (8, 9, 10):
        result = bash(script, {"EXIT_CODE": str(code)}, tmp_path)
        assert result.returncode == code
        assert "::error::" in result.stdout


# ---- the record branch, against a bare repository on disk ------------------------------------


def _git(cwd: Path, *args: str) -> str:
    env = {
        **os.environ,
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_AUTHOR_NAME": "seed",
        "GIT_AUTHOR_EMAIL": "seed@example.invalid",
        "GIT_COMMITTER_NAME": "seed",
        "GIT_COMMITTER_EMAIL": "seed@example.invalid",
    }
    done = subprocess.run(
        ["git", *args], cwd=cwd, env=env, capture_output=True, text=True, check=True, timeout=60
    )
    return done.stdout.strip()


class RecordRemote:
    """A bare repository standing for the repository on GitHub; ``main`` has one commit."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.server = root / "server"
        self.bare = self.server / "owner" / "repo.git"
        self.bare.parent.mkdir(parents=True)
        _git(root, "init", "--quiet", "--bare", "--initial-branch=main", str(self.bare))
        seed = root / "seed"
        _git(root, "init", "--quiet", "--initial-branch=main", str(seed))
        (seed / "README.md").write_text("code\n")
        _git(seed, "add", "--", "README.md")
        _git(seed, "commit", "--quiet", "-m", "seed")
        _git(seed, "push", "--quiet", str(self.bare), "main")
        self.main_before = self.ref("main")
        self.number = 0

    def ref(self, branch: str) -> str:
        done = subprocess.run(
            [
                "git",
                "-C",
                str(self.bare),
                "rev-parse",
                "--verify",
                "--quiet",
                f"refs/heads/{branch}",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        return done.stdout.strip()

    def env(self, temp: Path) -> dict[str, str]:
        return {
            "GITHUB_TOKEN": FAKE_TOKEN,
            "GITHUB_SERVER_URL": f"file://{self.server}",
            "GITHUB_REPOSITORY": "owner/repo",
            "RECORD_BRANCH": RECORD_BRANCH,
            "RUNNER_TEMP": str(temp),
        }

    def run_step(self, name: str, temp: Path) -> subprocess.CompletedProcess[str]:
        script = step_by(load("scheduled"), name=name)["run"]
        result = bash(script, self.env(temp), temp)
        assert FAKE_TOKEN not in result.stdout + result.stderr
        visible = "\n".join(
            ln
            for ln in (result.stdout + result.stderr).splitlines()
            if not ln.startswith("::add-mask::")
        )
        assert FAKE_TOKEN not in visible
        return result

    def new_job(self) -> Path:
        self.number += 1
        temp = self.root / f"job{self.number}"
        temp.mkdir()
        return temp

    def show(self, branch: str, path: str) -> str:
        return _git(self.bare, "show", f"{branch}:{path}")

    def files(self, rev: str) -> list[str]:
        return _git(self.bare, "ls-tree", "-r", "--name-only", rev).splitlines()


def test_the_first_run_starts_the_record_branch_from_an_empty_history(tmp_path: Path) -> None:
    remote = RecordRemote(tmp_path)
    temp = remote.new_job()
    assert remote.run_step("Check out the record branch", temp).returncode == 0
    record = temp / "record"
    (record / "state.json").write_text('{"v": 1}\n')
    (record / "failures.json").write_text('{"f": 1}\n')
    (record / "scratch.txt").write_text("not part of the record\n")
    pushed = remote.run_step("Push the record", temp)
    assert pushed.returncode == 0, pushed.stderr
    head = remote.ref(RECORD_BRANCH)
    assert head
    assert _git(remote.bare, "rev-list", "--count", head) == "1"
    assert (
        _git(remote.bare, "rev-list", "--max-parents=0", head) == head
    )  # a root: no shared history
    assert sorted(remote.files(head)) == ["failures.json", "state.json"]
    assert _git(remote.bare, "log", "-1", "--format=%an|%ae|%cn|%s", head) == (
        "github-actions[bot]|41898282+github-actions[bot]@users.noreply.github.com"
        "|github-actions[bot]|chore: update the processed record"
    )
    assert remote.ref("main") == remote.main_before


def test_a_later_run_adds_a_commit_only_when_the_record_changed(tmp_path: Path) -> None:
    remote = RecordRemote(tmp_path)
    first = remote.new_job()
    remote.run_step("Check out the record branch", first)
    (first / "record" / "state.json").write_text('{"v": 1}\n')
    remote.run_step("Push the record", first)
    head1 = remote.ref(RECORD_BRANCH)

    unchanged = remote.new_job()
    assert remote.run_step("Check out the record branch", unchanged).returncode == 0
    assert (unchanged / "record" / "state.json").read_text() == '{"v": 1}\n'
    result = remote.run_step("Push the record", unchanged)
    assert result.returncode == 0
    assert "did not change" in result.stdout
    assert remote.ref(RECORD_BRANCH) == head1

    changed = remote.new_job()
    remote.run_step("Check out the record branch", changed)
    (changed / "record" / "state.json").write_text('{"v": 2}\n')
    (changed / "record" / "failures.json").write_text('{"f": 1}\n')
    assert remote.run_step("Push the record", changed).returncode == 0
    head2 = remote.ref(RECORD_BRANCH)
    assert head2 != head1
    assert _git(remote.bare, "rev-parse", f"{head2}^") == head1
    assert remote.show(RECORD_BRANCH, "state.json") == '{"v": 2}'
    assert sorted(remote.files(head2)) == ["failures.json", "state.json"]
    assert remote.ref("main") == remote.main_before


def test_only_the_record_files_are_committed_when_one_of_them_is_missing(tmp_path: Path) -> None:
    remote = RecordRemote(tmp_path)
    temp = remote.new_job()
    remote.run_step("Check out the record branch", temp)
    (temp / "record" / "failures.json").write_text('{"f": 1}\n')
    (temp / "record" / "other.json").write_text("{}\n")
    assert remote.run_step("Push the record", temp).returncode == 0
    assert remote.files(remote.ref(RECORD_BRANCH)) == ["failures.json"]


def test_nothing_is_pushed_when_there_is_no_record_file(tmp_path: Path) -> None:
    remote = RecordRemote(tmp_path)
    temp = remote.new_job()
    remote.run_step("Check out the record branch", temp)
    result = remote.run_step("Push the record", temp)
    assert result.returncode == 0
    assert remote.ref(RECORD_BRANCH) == ""
    assert remote.ref("main") == remote.main_before


def test_a_lookup_that_fails_is_not_taken_for_a_missing_branch(tmp_path: Path) -> None:
    remote = RecordRemote(tmp_path)
    temp = remote.new_job()
    env = remote.env(temp)
    env["GITHUB_REPOSITORY"] = "owner/does-not-exist"
    script = step_by(load("scheduled"), name="Check out the record branch")["run"]
    result = bash(script, env, temp)
    assert result.returncode != 0
    assert not (temp / "record").exists()
    assert "::error::" in result.stdout
