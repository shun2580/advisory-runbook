"""The part that calls ``claude -p`` (``advisory_runbook.runbook.claude``), tested with a fake.

No real ``claude`` is started and nothing uses the network. A fake ``claude`` (a small script
that prints a fixed ``stream-json`` and records the arguments and the names of the environment
variables it was given) is put first on ``PATH``.

Where the shapes of the fake output come from
---------------------------------------------
* The message types (``system/init``, ``assistant``, ``user``, ``hook_started``,
  ``permission_denied``, ``result``) and the fields read from them (``tools``, ``mcp_servers``,
  ``plugins``, ``plugin_errors`` of ``system/init``; ``permission_denials`` and
  ``structured_output`` of ``result``) are the ones the official headless page lists
  (https://code.claude.com/docs/en/headless; ``docs/claude-invocation.md`` section 5).
* **Guessed**, not in the documentation: a ``tool_use`` block sitting in
  ``message.content`` of an ``assistant`` message (the shape of the Messages API, which the
  documentation does not spell out for the main conversation), the ``subtype`` of a result
  (``"success"``), and an entry of ``plugins`` being an object with a ``name``. **The two real
  runs of 2026-11-27 (Claude Code 2.1.332) settled these**: the three shapes are as guessed.
  What those runs added: ``plugins`` also lists built-in plugins (``cc-plugin-*``, five in one run
  and four in the other; each entry has ``name``, ``path`` ``builtin`` and ``source``
  ``<name>@builtin``), and the stream has ``system/thinking_tokens`` and ``rate_limit_event``
  messages. The checks are strict, so a different shape fails instead of passing.
"""

from __future__ import annotations

import json
import os
import stat
import sys
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from advisory_runbook.runbook.claude import (
    BUILTIN_PLUGINS,
    DENIED_TOOLS,
    LAUNCH_CHECK_PREFIX,
    STRUCTURED_OUTPUT_TOOL,
    ClaudeConfig,
    ClaudeError,
    ClaudeResult,
    default_json_schema,
    evaluate_stream,
    launch_check_line,
    run_claude,
)
from advisory_runbook.runbook.output import output_json_schema

PLUGIN = "advisory-runbook"
PROMPT = f"/{PLUGIN}:{PLUGIN} input.json"
GOOD_OUTPUT: dict[str, Any] = {"cves": [{"cve_id": "CVE-2026-0001"}]}

FAKE_SCRIPT = """#!{python}
import json
import os
import sys
import time

cfg = json.loads({cfg!r})
argv = sys.argv[1:]
if argv == ["--version"]:
    print("9.9.9 (Claude Code)")
    sys.exit(0)
with open(cfg["log"], "a", encoding="utf-8") as fh:
    entry = {{"argv": argv, "env_names": sorted(os.environ), "cwd": os.getcwd()}}
    fh.write(json.dumps(entry) + "\\n")
if cfg["sleep"]:
    time.sleep(cfg["sleep"])
sys.stdout.write(cfg["stdout"])
sys.stdout.flush()
sys.stderr.write(cfg["stderr"])
sys.exit(cfg["exit_code"])
"""


# ---------------------------------------------------------------------------
# stream builders


def init_event(**over: Any) -> dict[str, Any]:
    event: dict[str, Any] = {
        "type": "system",
        "subtype": "init",
        "session_id": "s-1",
        "tools": ["Read"],
        "mcp_servers": [],
        "plugins": [{"name": PLUGIN, "path": "/somewhere/plugin"}],
        "plugin_errors": [],
    }
    event.update(over)
    return event


def tool_use_event(name: str) -> dict[str, Any]:
    block = {"type": "tool_use", "id": "t-1", "name": name, "input": {}}
    return {"type": "assistant", "message": {"role": "assistant", "content": [block]}}


def text_event() -> dict[str, Any]:
    block = {"type": "text", "text": "reading"}
    return {"type": "assistant", "message": {"role": "assistant", "content": [block]}}


def result_event(**over: Any) -> dict[str, Any]:
    event: dict[str, Any] = {
        "type": "result",
        "subtype": "success",
        "is_error": False,
        "result": "done",
        "structured_output": GOOD_OUTPUT,
        "permission_denials": [],
    }
    event.update(over)
    return event


def stream(*events: dict[str, Any]) -> str:
    return "".join(json.dumps(e) + "\n" for e in events)


def good_stream() -> str:
    return stream(init_event(), tool_use_event("Read"), text_event(), result_event())


def without(event: dict[str, Any], key: str) -> dict[str, Any]:
    return {k: v for k, v in event.items() if k != key}


# ---------------------------------------------------------------------------
# the fake claude


@dataclass
class FakeClaude:
    bin_dir: Path
    log: Path
    script: Path

    def install(
        self,
        stdout: str = "",
        *,
        exit_code: int = 0,
        sleep: float = 0.0,
        stderr: str = "",
    ) -> None:
        cfg = {
            "log": str(self.log),
            "stdout": stdout,
            "stderr": stderr,
            "exit_code": exit_code,
            "sleep": sleep,
        }
        self.script.write_text(
            FAKE_SCRIPT.format(python=sys.executable, cfg=json.dumps(cfg)), encoding="utf-8"
        )
        self.script.chmod(self.script.stat().st_mode | stat.S_IXUSR)

    def calls(self) -> list[dict[str, Any]]:
        if not self.log.exists():
            return []
        lines = self.log.read_text(encoding="utf-8").splitlines()
        return [json.loads(line) for line in lines if line]

    def only_call(self) -> dict[str, Any]:
        calls = self.calls()
        assert len(calls) == 1
        return calls[0]


@pytest.fixture
def fake(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> FakeClaude:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    fc = FakeClaude(bin_dir, tmp_path / "calls.log", bin_dir / "claude")
    fc.install(good_stream())
    return fc


@pytest.fixture
def workdir(tmp_path: Path) -> Path:
    path = tmp_path / "work"
    path.mkdir()
    (path / "input.json").write_text("{}", encoding="utf-8")
    return path


@pytest.fixture
def plugin_dir(tmp_path: Path) -> Path:
    path = tmp_path / "plugin"
    (path / "skills" / PLUGIN / "references").mkdir(parents=True)
    return path


@pytest.fixture
def call(fake: FakeClaude, workdir: Path, plugin_dir: Path) -> Callable[..., ClaudeResult]:
    def go(**kwargs: Any) -> ClaudeResult:
        return run_claude(workdir, PROMPT, plugin_dir, **kwargs)

    return go


def fail_reason(call: Callable[..., ClaudeResult], **kwargs: Any) -> str:
    with pytest.raises(ClaudeError) as info:
        call(**kwargs)
    reason = info.value.reason
    assert reason
    assert "\n" not in reason  # one line
    return reason


# ---------------------------------------------------------------------------
# a good run


def test_good_run_returns_the_structured_output(
    call: Callable[..., ClaudeResult], fake: FakeClaude
) -> None:
    result = call()
    assert result.structured_output == GOOD_OUTPUT
    assert result.record.exit_code == 0
    assert result.record.failure is None
    assert result.record.claude_version == "9.9.9 (Claude Code)"
    assert len(fake.calls()) == 1


def test_runs_in_the_given_directory_not_in_the_repository(
    call: Callable[..., ClaudeResult], fake: FakeClaude, workdir: Path
) -> None:
    call()
    cwd = Path(fake.only_call()["cwd"]).resolve()
    assert cwd == workdir.resolve()
    assert cwd != Path.cwd().resolve()


def test_restriction_arguments_are_always_there(
    call: Callable[..., ClaudeResult], fake: FakeClaude, plugin_dir: Path
) -> None:
    call()
    argv = fake.only_call()["argv"]
    assert argv[0] == "-p"
    assert argv[1] == PROMPT
    rest = argv[2:]
    for flag in (
        "--restricted",
        "--strict-mcp-config",
        "--no-session-persistence",
        "--verbose",
        "--include-hook-events",
        "--permission-mode=dontAsk",
        "--permission-prompts=none",
        "--output-format=stream-json",
        "--tools=Read",
        f"--plugin-dir={plugin_dir.resolve()}",
        f"--add-dir={(plugin_dir / 'skills' / PLUGIN / 'references').resolve()}",
    ):
        assert flag in rest
    values = {
        a.split("=", 1)[0]: a.split("=", 1)[1] for a in rest if a.startswith("--") and "=" in a
    }
    assert set(values["--disallowedTools"].split(",")) == set(DENIED_TOOLS)
    assert {"Bash", "PowerShell", "WebFetch", "WebSearch", "mcp__*"} <= set(DENIED_TOOLS)
    assert json.loads(values["--mcp-config"]) == {"mcpServers": {}}
    assert json.loads(values["--json-schema"]) == default_json_schema()


def test_the_default_schema_is_the_one_the_output_module_builds(
    call: Callable[..., ClaudeResult], fake: FakeClaude
) -> None:
    call()
    argv = fake.only_call()["argv"]
    value = next(a for a in argv if a.startswith("--json-schema=")).split("=", 1)[1]
    assert json.loads(value) == json.loads(output_json_schema())
    assert default_json_schema() == json.loads(output_json_schema())


def test_arguments_that_are_not_used(call: Callable[..., ClaudeResult], fake: FakeClaude) -> None:
    call()
    argv = fake.only_call()["argv"]
    for banned in ("--max-turns", "--allowedTools", "--bare", "--dangerously", "--safe-mode"):
        assert not any(a.startswith(banned) for a in argv)
    assert not any(a == "--allow-dangerously-skip-permissions" for a in argv)


def test_a_given_schema_is_the_one_handed_over(
    call: Callable[..., ClaudeResult], fake: FakeClaude
) -> None:
    schema = {"type": "object", "properties": {"x": {"type": "string"}}}
    call(json_schema=schema)
    argv = fake.only_call()["argv"]
    value = next(a for a in argv if a.startswith("--json-schema=")).split("=", 1)[1]
    assert json.loads(value) == schema


# ---------------------------------------------------------------------------
# the environment


def test_only_the_named_variables_reach_claude(
    call: Callable[..., ClaudeResult], fake: FakeClaude, tmp_path: Path
) -> None:
    parent = {
        "PATH": os.environ["PATH"],
        "HOME": str(tmp_path),
        "CLAUDE_CODE_OAUTH_TOKEN": "token-value-1",
        "SOME_OTHER_SECRET": "other-value-2",
        "CLAUDECODE": "1",
        "CLAUDE_CODE_ENTRYPOINT": "cli",
        "CLAUDE_PID": "123",
        "AWS_SECRET_ACCESS_KEY": "aws-value-3",
    }
    result = call(parent_env=parent)
    seen = set(fake.only_call()["env_names"])
    # Python itself may add LC_CTYPE when it starts with an empty locale (PEP 538).
    seen.discard("LC_CTYPE")
    assert seen == {
        "PATH",
        "HOME",
        "CLAUDE_CODE_OAUTH_TOKEN",
        "ENABLE_CLAUDEAI_MCP_SERVERS",
        "CLAUDE_CODE_DISABLE_AUTO_MEMORY",
        "DISABLE_UPDATES",
    }
    assert set(result.record.env_names) == seen


def test_variables_that_are_not_set_are_not_made_up(
    call: Callable[..., ClaudeResult], fake: FakeClaude
) -> None:
    call()
    seen = set(fake.only_call()["env_names"]) - {"LC_CTYPE"}
    assert seen == {
        "PATH",
        "HOME",
        "ENABLE_CLAUDEAI_MCP_SERVERS",
        "CLAUDE_CODE_DISABLE_AUTO_MEMORY",
        "DISABLE_UPDATES",
    }


def test_the_fixed_switches_have_their_values(
    workdir: Path, plugin_dir: Path, tmp_path: Path
) -> None:
    # The fake prints nothing about values; check the values the module builds directly.
    from advisory_runbook.runbook.claude import build_env

    env = build_env({"PATH": "/bin", "HOME": str(tmp_path)}, ClaudeConfig())
    assert env["ENABLE_CLAUDEAI_MCP_SERVERS"] == "false"
    assert env["CLAUDE_CODE_DISABLE_AUTO_MEMORY"] == "1"
    assert env["DISABLE_UPDATES"] == "1"


def test_extra_names_can_be_passed_on_by_name(
    call: Callable[..., ClaudeResult], fake: FakeClaude, tmp_path: Path
) -> None:
    parent = {"PATH": os.environ["PATH"], "HOME": str(tmp_path), "MY_PROXY": "x", "OTHER": "y"}
    call(parent_env=parent, config=ClaudeConfig(pass_env_names=("MY_PROXY",)))
    seen = set(fake.only_call()["env_names"])
    assert "MY_PROXY" in seen
    assert "OTHER" not in seen


@pytest.mark.parametrize(
    "name", ["CLAUDECODE", "ENABLE_CLAUDEAI_MCP_SERVERS", "DISABLE_UPDATES", "CLAUDE_PID"]
)
def test_isolation_variables_cannot_be_passed_on(
    call: Callable[..., ClaudeResult], fake: FakeClaude, tmp_path: Path, name: str
) -> None:
    parent = {"PATH": os.environ["PATH"], "HOME": str(tmp_path), name: "1"}
    reason = fail_reason(call, parent_env=parent, config=ClaudeConfig(pass_env_names=(name,)))
    assert name in reason
    assert fake.calls() == []


@pytest.mark.parametrize("missing", ["PATH", "HOME"])
def test_path_and_home_are_required(
    call: Callable[..., ClaudeResult], fake: FakeClaude, tmp_path: Path, missing: str
) -> None:
    parent = {"PATH": os.environ["PATH"], "HOME": str(tmp_path)}
    del parent[missing]
    assert missing in fail_reason(call, parent_env=parent)
    assert fake.calls() == []


def test_claude_that_is_not_on_path_is_a_failure(
    call: Callable[..., ClaudeResult], fake: FakeClaude, tmp_path: Path
) -> None:
    empty = tmp_path / "empty-bin"
    empty.mkdir()
    reason = fail_reason(call, parent_env={"PATH": str(empty), "HOME": str(tmp_path)})
    assert "not found" in reason
    assert fake.calls() == []


def test_values_of_variables_are_never_in_the_saved_record(
    call: Callable[..., ClaudeResult], tmp_path: Path
) -> None:
    parent = {
        "PATH": os.environ["PATH"],
        "HOME": str(tmp_path),
        "CLAUDE_CODE_OAUTH_TOKEN": "token-value-1",
    }
    out = tmp_path / "record"
    call(parent_env=parent, record_dir=out)
    for path in out.iterdir():
        assert "token-value-1" not in path.read_text(encoding="utf-8")
    facts = json.loads((out / "claude-run.json").read_text(encoding="utf-8"))
    assert "CLAUDE_CODE_OAUTH_TOKEN" in facts["env_names"]


# ---------------------------------------------------------------------------
# no start when a restriction cannot be built


@pytest.mark.parametrize(
    ("tools", "word"),
    [
        (("Read", "Bash"), "Bash"),
        (("Write",), "Write"),
        (("Edit",), "Edit"),
        (("WebFetch",), "WebFetch"),
        (("mcp__x__y",), "mcp__x__y"),
        ((), "no tool"),
    ],
)
def test_a_tool_that_is_not_read_only_is_refused_before_the_start(
    call: Callable[..., ClaudeResult], fake: FakeClaude, tools: tuple[str, ...], word: str
) -> None:
    assert word in fail_reason(call, config=ClaudeConfig(tools=tools))
    assert fake.calls() == []


def test_read_only_tools_may_be_chosen(call: Callable[..., ClaudeResult], fake: FakeClaude) -> None:
    fake.install(stream(init_event(tools=["Read", "Grep"]), result_event()))
    call(config=ClaudeConfig(tools=("Read", "Grep")))
    assert "--tools=Read,Grep" in fake.only_call()["argv"]


@pytest.mark.parametrize("prompt", ["", "   ", "--help", "  -p"])
def test_a_prompt_that_is_empty_or_looks_like_an_option_is_refused(
    fake: FakeClaude, workdir: Path, plugin_dir: Path, prompt: str
) -> None:
    with pytest.raises(ClaudeError):
        run_claude(workdir, prompt, plugin_dir)
    assert fake.calls() == []


@pytest.mark.parametrize(
    "name", [".claude", ".mcp.json", "CLAUDE.md", "CLAUDE.local.md", "AGENTS.md"]
)
def test_a_directory_with_project_settings_is_refused(
    call: Callable[..., ClaudeResult], fake: FakeClaude, workdir: Path, name: str
) -> None:
    (workdir / name).mkdir() if name == ".claude" else (workdir / name).write_text("x")
    assert name in fail_reason(call)
    assert fake.calls() == []


def test_a_missing_directory_or_plugin_is_refused(
    fake: FakeClaude, workdir: Path, plugin_dir: Path, tmp_path: Path
) -> None:
    with pytest.raises(ClaudeError, match="working directory"):
        run_claude(tmp_path / "nope", PROMPT, plugin_dir)
    with pytest.raises(ClaudeError, match="plugin directory"):
        run_claude(workdir, PROMPT, tmp_path / "nope")
    assert fake.calls() == []


def test_a_time_limit_that_is_not_positive_is_refused(
    call: Callable[..., ClaudeResult], fake: FakeClaude
) -> None:
    assert "time limit" in fail_reason(call, config=ClaudeConfig(timeout_seconds=0))
    assert fake.calls() == []


# ---------------------------------------------------------------------------
# failures of the run itself


def test_exit_code_other_than_zero_is_a_failure(
    call: Callable[..., ClaudeResult], fake: FakeClaude
) -> None:
    fake.install(good_stream(), exit_code=3, stderr="boom\nsecond line\n")
    reason = fail_reason(call)
    assert reason == "claude exited with code 3"  # even though the stream looks fine


def test_timeout_is_a_failure_and_the_process_is_stopped(
    call: Callable[..., ClaudeResult], fake: FakeClaude
) -> None:
    fake.install(good_stream(), sleep=30)
    begin = time.monotonic()
    with pytest.raises(ClaudeError) as info:
        call(config=ClaudeConfig(timeout_seconds=0.5))
    assert time.monotonic() - begin < 20
    assert info.value.reason == "timed out after 0.5 seconds"
    assert info.value.record is not None
    assert info.value.record.timed_out is True
    assert info.value.record.exit_code is None


@pytest.mark.parametrize(
    ("stdout", "word"),
    [
        ("", "no output"),
        ("\n\n", "no output"),
        ("this is not json\n", "not JSON"),
        (stream(init_event()) + "{broken\n", "not JSON (line 2)"),
        ("[1, 2]\n", "not a JSON object"),
        ('{"type": "result"}\n"text"\n', "not a JSON object"),
    ],
)
def test_output_that_is_not_json_is_a_failure(
    call: Callable[..., ClaudeResult], fake: FakeClaude, stdout: str, word: str
) -> None:
    fake.install(stdout)
    assert word in fail_reason(call)


def test_no_result_message_is_a_failure(
    call: Callable[..., ClaudeResult], fake: FakeClaude
) -> None:
    fake.install(stream(init_event(), text_event()))
    assert "no result" in fail_reason(call)


@pytest.mark.parametrize(
    "result",
    [
        without(result_event(), "structured_output"),
        result_event(structured_output=None),
        result_event(structured_output="a string"),
        result_event(structured_output=["a", "list"]),
    ],
    ids=["absent", "null", "string", "list"],
)
def test_no_structured_output_object_is_a_failure(
    call: Callable[..., ClaudeResult], fake: FakeClaude, result: dict[str, Any]
) -> None:
    fake.install(stream(init_event(), result))
    assert "structured_output" in fail_reason(call)


def test_the_result_text_is_not_used_instead_of_structured_output(
    call: Callable[..., ClaudeResult], fake: FakeClaude
) -> None:
    result = without(result_event(result=json.dumps(GOOD_OUTPUT)), "structured_output")
    fake.install(stream(init_event(), result))
    assert "structured_output" in fail_reason(call)


def test_the_last_result_is_the_one_that_counts(
    call: Callable[..., ClaudeResult], fake: FakeClaude
) -> None:
    fake.install(stream(init_event(), result_event(), without(result_event(), "structured_output")))
    assert "structured_output" in fail_reason(call)


@pytest.mark.parametrize(
    "result",
    [
        result_event(is_error=True),
        result_event(subtype="error_during_execution"),
        without(result_event(), "subtype"),
    ],
    ids=["is_error", "error-subtype", "no-subtype"],
)
def test_a_result_that_is_not_a_success_is_a_failure(
    call: Callable[..., ClaudeResult], fake: FakeClaude, result: dict[str, Any]
) -> None:
    fake.install(stream(init_event(), result))
    assert "not a success" in fail_reason(call)


def test_there_is_no_retry(call: Callable[..., ClaudeResult], fake: FakeClaude) -> None:
    fake.install("not json\n")
    fail_reason(call)
    assert len(fake.calls()) == 1


# ---------------------------------------------------------------------------
# the checks on the record of the run (a failed check: the result is not taken)


def failing_streams() -> list[Any]:
    return [
        pytest.param(
            stream(init_event(tools=["Read", "Bash"]), result_event()), "Bash", id="init-bash"
        ),
        pytest.param(
            stream(init_event(tools=["Read", "WebFetch"]), result_event()),
            "WebFetch",
            id="init-webfetch",
        ),
        pytest.param(
            stream(init_event(tools=["Read", "mcp__memory__read_graph"]), result_event()),
            "mcp__memory__read_graph",
            id="init-mcp-tool",
        ),
        pytest.param(
            stream(without(init_event(), "tools"), result_event()), "list of tools", id="no-tools"
        ),
        pytest.param(
            stream(
                init_event(mcp_servers=[{"name": "memory", "status": "connected"}]), result_event()
            ),
            "MCP server",
            id="mcp-servers",
        ),
        pytest.param(
            stream(without(init_event(), "mcp_servers"), result_event()),
            "mcp_servers",
            id="no-mcp-servers-field",
        ),
        pytest.param(
            stream(init_event(plugins=[]), result_event()), "not in system/init", id="no-plugin"
        ),
        pytest.param(
            stream(init_event(plugins=[{"name": "someone-else"}]), result_event()),
            "not in system/init",
            id="other-plugin",
        ),
        pytest.param(
            stream(without(init_event(), "plugins"), result_event()),
            "not in system/init",
            id="no-plugins-field",
        ),
        pytest.param(
            stream(init_event(plugin_errors=[{"plugin": PLUGIN, "error": "bad"}]), result_event()),
            "plugin_errors",
            id="plugin-errors",
        ),
        pytest.param(stream(result_event()), "system/init", id="no-init"),
        pytest.param(
            stream(init_event(), tool_use_event("WebFetch"), result_event()),
            "WebFetch",
            id="tool-use-webfetch",
        ),
        pytest.param(
            stream(init_event(), tool_use_event("Bash"), result_event()), "Bash", id="tool-use-bash"
        ),
        pytest.param(
            stream(
                init_event(),
                {
                    "type": "user",
                    "parent_tool_use_id": "t-9",
                    "message": {
                        "role": "assistant",
                        "content": [{"type": "tool_use", "name": "Write", "input": {}}],
                    },
                },
                result_event(),
            ),
            "Write",
            id="tool-use-in-a-sub-conversation",
        ),
        pytest.param(
            stream(
                init_event(),
                {
                    "type": "stream_event",
                    "event": {
                        "type": "content_block_start",
                        "content_block": {"type": "tool_use", "name": "WebSearch"},
                    },
                },
                result_event(),
            ),
            "WebSearch",
            id="tool-use-in-a-stream-event",
        ),
        pytest.param(
            stream(init_event(), result_event(permission_denials=[{"tool_name": "Bash"}])),
            "permission_denials",
            id="permission-denials",
        ),
        pytest.param(
            stream(
                init_event(),
                {"type": "system", "subtype": "permission_denied", "tool_name": "Bash"},
                result_event(),
            ),
            "permission_denied",
            id="permission-denied-message",
        ),
        pytest.param(
            stream(init_event(), {"type": "system", "subtype": "hook_started"}, result_event()),
            "hook",
            id="hook-started",
        ),
        pytest.param(
            stream(init_event(), {"type": "system", "subtype": "hook_response"}, result_event()),
            "hook",
            id="hook-response",
        ),
        pytest.param(
            stream(init_event(), {"type": "hook_progress"}, result_event()), "hook", id="hook-type"
        ),
    ]


@pytest.mark.parametrize(("stdout", "word"), failing_streams())
def test_a_failed_check_means_the_result_is_not_taken(
    call: Callable[..., ClaudeResult], fake: FakeClaude, stdout: str, word: str
) -> None:
    fake.install(stdout)  # exit code 0 and a structured_output are there; the check still fails
    assert word in fail_reason(call)
    assert len(fake.calls()) == 1


def test_a_second_init_is_checked_too(call: Callable[..., ClaudeResult], fake: FakeClaude) -> None:
    fake.install(stream(init_event(), init_event(tools=["Read", "Bash"]), result_event()))
    assert "Bash" in fail_reason(call)


def test_a_plugin_name_with_a_marketplace_suffix_is_ours(
    call: Callable[..., ClaudeResult], fake: FakeClaude
) -> None:
    fake.install(stream(init_event(plugins=[f"{PLUGIN}@local"]), result_event()))
    assert call().structured_output == GOOD_OUTPUT


# The built-in plugins (``cc-plugin-*``): the real ``system/init`` of Claude Code 2.1.332 listed
# five of them in one run and four in the other. There is no official way to remove them
# (docs/claude-invocation.md section 11), so only the names in ``BUILTIN_PLUGINS`` are accepted.

REAL_BUILTIN = (
    "cc-plugin-agents-md",
    "cc-plugin-telemetry",
    "cc-plugin-privacy",
    "cc-plugin-plugin-authoring",
    "cc-plugin-easel",
)


def builtin(name: str) -> dict[str, Any]:
    """An entry of ``plugins`` for a built-in plugin, in the shape of a real record."""
    return {"name": name, "path": "builtin", "source": f"{name}@builtin"}


def own_plugin() -> dict[str, Any]:
    return {
        "name": PLUGIN,
        "path": "/somewhere/plugin",
        "source": f"{PLUGIN}@inline",
        "version": "0.1.0",
    }


def with_plugins(*plugins: object) -> str:
    return stream(init_event(plugins=list(plugins)), result_event())


def test_the_list_of_built_in_plugins_is_the_five_of_the_real_records() -> None:
    assert set(BUILTIN_PLUGINS) == set(REAL_BUILTIN)
    assert len(BUILTIN_PLUGINS) == len(set(BUILTIN_PLUGINS))
    assert all(name.startswith("cc-plugin-") for name in BUILTIN_PLUGINS)


@pytest.mark.parametrize(
    "names",
    [
        REAL_BUILTIN,  # the first real run: five of them
        REAL_BUILTIN[:4],  # the second real run: four (no easel)
        REAL_BUILTIN[::-1],  # another order
        REAL_BUILTIN[:1],
        (),  # none at all
    ],
    ids=["five", "four", "reversed", "one", "none"],
)
def test_only_our_plugin_and_the_listed_built_in_ones_pass_whatever_their_number(
    call: Callable[..., ClaudeResult], fake: FakeClaude, names: tuple[str, ...]
) -> None:
    fake.install(with_plugins(own_plugin(), *(builtin(n) for n in names)))
    assert call().structured_output == GOOD_OUTPUT


def test_the_number_of_built_in_plugins_may_change_from_run_to_run(
    call: Callable[..., ClaudeResult], fake: FakeClaude
) -> None:
    for names in (REAL_BUILTIN, REAL_BUILTIN[:4], REAL_BUILTIN):
        fake.install(with_plugins(own_plugin(), *(builtin(n) for n in names)))
        assert call().structured_output == GOOD_OUTPUT


@pytest.mark.parametrize(
    ("entry", "shown"),
    [
        pytest.param(builtin("cc-plugin-you-should-know"), "cc-plugin-you-should-know", id="off"),
        pytest.param(builtin("cc-plugin-diff"), "cc-plugin-diff", id="diff"),
        pytest.param(builtin("cc-plugin-sec-default"), "cc-plugin-sec-default", id="sec-default"),
        pytest.param(builtin("cc-plugin-easel2"), "cc-plugin-easel2", id="longer-name"),
        pytest.param(builtin("cc-plugin-eas"), "cc-plugin-eas", id="prefix-of-a-name"),
        pytest.param(builtin("CC-PLUGIN-EASEL"), "CC-PLUGIN-EASEL", id="other-case"),
        pytest.param(builtin(" cc-plugin-easel"), "cc-plugin-easel", id="leading-space"),
        pytest.param(
            builtin("cc-plugin-easel@builtin"), "cc-plugin-easel@builtin", id="id-as-name"
        ),
        pytest.param(
            {"name": "formatter", "path": "/x", "source": "formatter@market"},
            "formatter",
            id="installed-plugin",
        ),
        pytest.param({"name": "someone-else"}, "someone-else", id="other-plugin"),
        pytest.param(
            "cc-plugin-easel@other", "cc-plugin-easel@other", id="string-other-marketplace"
        ),
    ],
)
def test_a_plugin_that_is_not_ours_and_not_listed_fails_by_its_name(
    call: Callable[..., ClaudeResult], fake: FakeClaude, entry: object, shown: str
) -> None:
    fake.install(with_plugins(own_plugin(), builtin("cc-plugin-privacy"), entry))
    reason = fail_reason(call)
    assert reason.startswith("system/init lists a plugin that is not allowed: ")
    assert shown in reason
    assert len(fake.calls()) == 1  # the run happened once; the result was not taken


def test_one_plugin_that_is_not_allowed_fails_even_among_many_that_are(
    call: Callable[..., ClaudeResult], fake: FakeClaude
) -> None:
    entries = [builtin(n) for n in REAL_BUILTIN]
    fake.install(with_plugins(own_plugin(), *entries, builtin("cc-plugin-new-in-a-later-version")))
    assert "cc-plugin-new-in-a-later-version" in fail_reason(call)


@pytest.mark.parametrize(
    "entry",
    [{"path": "builtin"}, {"name": 5}, {"name": None}, 5, None, ["cc-plugin-easel"]],
    ids=["no-name", "number-name", "null-name", "number", "null", "list"],
)
def test_a_plugin_entry_without_a_name_fails(
    call: Callable[..., ClaudeResult], fake: FakeClaude, entry: object
) -> None:
    fake.install(with_plugins(own_plugin(), entry))
    assert fail_reason(call) == "system/init lists a plugin without a name"


def test_a_built_in_plugin_with_another_source_fails(
    call: Callable[..., ClaudeResult], fake: FakeClaude
) -> None:
    other = {"name": "cc-plugin-easel", "path": "/x", "source": "cc-plugin-easel@market"}
    fake.install(with_plugins(own_plugin(), other))
    reason = fail_reason(call)
    assert "cc-plugin-easel" in reason and "another source" in reason
    assert "cc-plugin-easel@market" in reason


@pytest.mark.parametrize(
    ("entry", "shown"),
    [
        pytest.param(
            {"name": "cc-plugin-easel", "path": "builtin"}, "another source: none", id="no-source"
        ),
        pytest.param(
            {"name": "cc-plugin-easel", "path": "builtin", "source": None},
            "another source: none",
            id="null-source",
        ),
        pytest.param(
            {"name": "cc-plugin-easel", "path": "builtin", "source": "cc-plugin-privacy@builtin"},
            "another source: cc-plugin-privacy@builtin",
            id="source-of-another-name",
        ),
        pytest.param(
            {"name": "cc-plugin-easel", "path": "builtin", "source": "cc-plugin-easel"},
            "another source: cc-plugin-easel",
            id="source-without-suffix",
        ),
    ],
)
def test_a_built_in_plugin_without_its_own_source_fails(
    call: Callable[..., ClaudeResult], fake: FakeClaude, entry: object, shown: str
) -> None:
    fake.install(with_plugins(own_plugin(), entry))
    reason = fail_reason(call)
    assert reason.startswith("system/init lists plugin cc-plugin-easel with ")
    assert shown in reason
    assert len(fake.calls()) == 1


@pytest.mark.parametrize(
    ("path", "shown"),
    [
        pytest.param(None, "another path: none", id="no-path"),
        pytest.param("/tmp/other", "another path: /tmp/other", id="other-path"),
        pytest.param("Builtin", "another path: Builtin", id="other-case"),
        pytest.param(5, "another path: 5", id="number"),
    ],
)
def test_a_built_in_plugin_with_a_path_that_is_not_builtin_fails(
    call: Callable[..., ClaudeResult], fake: FakeClaude, path: object, shown: str
) -> None:
    entry: dict[str, Any] = {"name": "cc-plugin-easel", "source": "cc-plugin-easel@builtin"}
    if path is not None:
        entry["path"] = path
    fake.install(with_plugins(own_plugin(), entry))
    reason = fail_reason(call)
    assert reason.startswith("system/init lists plugin cc-plugin-easel with ")
    assert shown in reason


@pytest.mark.parametrize(
    ("entry", "expected"),
    [
        (
            "cc-plugin-privacy",
            "system/init lists plugin cc-plugin-privacy as a string, not as an object",
        ),
        (
            "cc-plugin-telemetry@builtin",
            "system/init lists a plugin that is not allowed: cc-plugin-telemetry@builtin",
        ),
    ],
    ids=["bare-name", "id"],
)
def test_a_built_in_plugin_listed_as_a_string_fails(
    call: Callable[..., ClaudeResult], fake: FakeClaude, entry: str, expected: str
) -> None:
    fake.install(with_plugins(own_plugin(), entry))
    assert fail_reason(call) == expected
    assert len(fake.calls()) == 1


def test_a_built_in_plugin_in_the_shape_of_a_real_record_passes(
    call: Callable[..., ClaudeResult], fake: FakeClaude
) -> None:
    fake.install(
        with_plugins(
            own_plugin(),
            {"name": "cc-plugin-easel", "path": "builtin", "source": "cc-plugin-easel@builtin"},
            {"name": "cc-plugin-privacy", "path": "builtin", "source": "cc-plugin-privacy@builtin"},
        )
    )
    assert call().structured_output == GOOD_OUTPUT


def test_our_plugin_is_still_required_when_built_in_ones_are_listed(
    call: Callable[..., ClaudeResult], fake: FakeClaude
) -> None:
    fake.install(with_plugins(*(builtin(n) for n in REAL_BUILTIN)))
    assert "not in system/init" in fail_reason(call)


def test_the_built_in_names_are_the_config_s_and_can_be_changed_on_purpose(
    call: Callable[..., ClaudeResult], fake: FakeClaude
) -> None:
    fake.install(with_plugins(own_plugin(), builtin("cc-plugin-you-should-know")))
    assert "cc-plugin-you-should-know" in fail_reason(call)
    on_purpose = ClaudeConfig(builtin_plugins=(*BUILTIN_PLUGINS, "cc-plugin-you-should-know"))
    assert call(config=on_purpose).structured_output == GOOD_OUTPUT
    fake.install(with_plugins(own_plugin(), builtin("cc-plugin-privacy")))
    assert "cc-plugin-privacy" in fail_reason(call, config=ClaudeConfig(builtin_plugins=()))


def test_a_second_init_with_a_plugin_that_is_not_allowed_fails_too(
    call: Callable[..., ClaudeResult], fake: FakeClaude
) -> None:
    fake.install(
        stream(
            init_event(plugins=[own_plugin(), builtin("cc-plugin-easel")]),
            init_event(plugins=[own_plugin(), builtin("cc-plugin-unknown")]),
            result_event(),
        )
    )
    assert "cc-plugin-unknown" in fail_reason(call)


# Messages a real run has and the check does not read: ``system/thinking_tokens`` (8 and 5 of them
# in the two real runs) and ``rate_limit_event`` (1). They must not make a good run fail.


def noise_events() -> list[dict[str, Any]]:
    thinking = {
        "type": "system",
        "subtype": "thinking_tokens",
        "estimated_tokens": 50,
        "estimated_tokens_delta": 50,
        "session_id": "s-1",
        "uuid": "u-1",
    }
    rate_limit = {
        "type": "rate_limit_event",
        "rate_limit_info": {"status": "allowed", "rateLimitType": "five_hour"},
        "uuid": "u-2",
        "session_id": "s-1",
    }
    return [thinking, rate_limit, {**thinking, "uuid": "u-3"}]


def test_message_types_that_are_not_read_do_not_fail_a_good_run(
    call: Callable[..., ClaudeResult], fake: FakeClaude
) -> None:
    thinking, rate_limit, thinking_again = noise_events()
    fake.install(
        stream(
            init_event(plugins=[own_plugin(), builtin("cc-plugin-easel")]),
            thinking,
            tool_use_event("Read"),
            rate_limit,
            thinking_again,
            tool_use_event("StructuredOutput"),
            result_event(),
        )
    )
    assert call().structured_output == GOOD_OUTPUT


def test_a_message_type_nobody_knows_does_not_fail_a_good_run(
    call: Callable[..., ClaudeResult], fake: FakeClaude
) -> None:
    unknown = {"type": "something_new", "subtype": "never_seen", "payload": {"a": 1}}
    fake.install(stream(init_event(), unknown, result_event()))
    assert call().structured_output == GOOD_OUTPUT


def test_a_tool_outside_the_given_set_fails_unless_it_is_added_on_purpose(
    call: Callable[..., ClaudeResult], fake: FakeClaude
) -> None:
    # A tool the host adds for itself (if a real run shows one) is accepted only by config.
    fake.install(
        stream(init_event(tools=["Read", "Extra"]), tool_use_event("Extra"), result_event())
    )
    assert "Extra" in fail_reason(call)
    assert (
        call(config=ClaudeConfig(extra_allowed_tools=("Extra",))).structured_output == GOOD_OUTPUT
    )


# The tool Claude Code adds to return the answer when a JSON Schema is given. Official text:
# https://code.claude.com/docs/en/agent-sdk/structured-outputs (section "Recognize the
# StructuredOutput tool call"): the system init message lists it in the ``tools`` array and the
# call is a ``tool_use`` block named ``StructuredOutput``.


def test_the_structured_output_tool_is_accepted_with_a_json_schema(
    call: Callable[..., ClaudeResult], fake: FakeClaude
) -> None:
    assert STRUCTURED_OUTPUT_TOOL == "StructuredOutput"
    fake.install(
        stream(
            init_event(tools=["Read", "StructuredOutput"]),
            tool_use_event("Read"),
            tool_use_event("StructuredOutput"),
            result_event(),
        )
    )
    assert call().structured_output == GOOD_OUTPUT  # run_claude always hands over a schema
    assert call(json_schema={"type": "object"}).structured_output == GOOD_OUTPUT


def test_the_structured_output_tool_is_refused_without_a_json_schema() -> None:
    lines = stream(
        init_event(tools=["Read", "StructuredOutput"]),
        tool_use_event("StructuredOutput"),
        result_event(),
    ).splitlines()
    config = ClaudeConfig()
    assert evaluate_stream(lines, config, json_schema_given=True) == GOOD_OUTPUT
    for kwargs in ({}, {"json_schema_given": False}):
        with pytest.raises(ClaudeError) as info:
            evaluate_stream(lines, config, **kwargs)
        assert "StructuredOutput" in info.value.reason
    # one without it in init, only in tool_use, is refused too
    only_use = stream(init_event(), tool_use_event("StructuredOutput"), result_event())
    with pytest.raises(ClaudeError) as info:
        evaluate_stream(only_use.splitlines(), config)
    assert "StructuredOutput" in info.value.reason


@pytest.mark.parametrize("name", ["StructuredOutputX", "structuredoutput", "StructuredOutput2"])
def test_a_name_that_only_looks_like_the_structured_output_tool_is_refused(
    call: Callable[..., ClaudeResult], fake: FakeClaude, name: str
) -> None:
    fake.install(stream(init_event(tools=["Read", name]), result_event()))
    assert name in fail_reason(call)
    fake.install(stream(init_event(), tool_use_event(name), result_event()))
    assert name in fail_reason(call)


def test_the_structured_output_tool_does_not_widen_what_is_handed_to_claude(
    call: Callable[..., ClaudeResult], fake: FakeClaude
) -> None:
    call()
    argv = fake.only_call()["argv"]
    assert "--tools=Read" in argv
    assert not any("StructuredOutput" in a for a in argv if a.startswith("--tools"))
    assert STRUCTURED_OUTPUT_TOOL not in DENIED_TOOLS


def test_tool_use_of_an_allowed_tool_passes(
    call: Callable[..., ClaudeResult], fake: FakeClaude
) -> None:
    fake.install(
        stream(init_event(), tool_use_event("Read"), tool_use_event("Read"), result_event())
    )
    assert call().structured_output == GOOD_OUTPUT


# ---------------------------------------------------------------------------
# the record of the run


def test_the_record_is_saved_after_a_good_run(
    call: Callable[..., ClaudeResult], tmp_path: Path
) -> None:
    out = tmp_path / "out" / "run1"
    result = call(record_dir=out, record_name="first")
    facts = json.loads((out / "first.json").read_text(encoding="utf-8"))
    assert facts["claude_version"] == "9.9.9 (Claude Code)"
    assert facts["exit_code"] == 0
    assert facts["timed_out"] is False
    assert facts["failure"] is None
    assert facts["duration_seconds"] >= 0
    assert facts["started_at"].startswith("20")
    assert facts["args"][0] == "-p"
    assert "--restricted" in facts["args"]
    assert "PATH" in facts["env_names"]
    assert facts["stream_line_count"] == 4
    assert (out / "first.stream.jsonl").read_text(encoding="utf-8") == good_stream()
    assert (out / "first.stderr.txt").exists()
    assert result.record.stream_lines()[0].startswith('{"type": "system"')


def test_the_record_is_saved_after_a_failed_run_with_the_reason(
    call: Callable[..., ClaudeResult], fake: FakeClaude, tmp_path: Path
) -> None:
    fake.install(stream(init_event(tools=["Read", "Bash"]), result_event()), stderr="warn\n")
    out = tmp_path / "out"
    with pytest.raises(ClaudeError) as info:
        call(record_dir=out)
    facts = json.loads((out / "claude-run.json").read_text(encoding="utf-8"))
    assert facts["failure"] == info.value.reason
    assert "Bash" in facts["failure"]
    assert (out / "claude-run.stream.jsonl").read_text(encoding="utf-8").count("\n") == 2
    assert (out / "claude-run.stderr.txt").read_text(encoding="utf-8") == "warn\n"
    assert info.value.record is not None
    assert info.value.record.failure == info.value.reason


def test_the_record_is_saved_after_a_timeout(
    call: Callable[..., ClaudeResult], fake: FakeClaude, tmp_path: Path
) -> None:
    fake.install(good_stream(), sleep=30)
    out = tmp_path / "out"
    with pytest.raises(ClaudeError):
        call(record_dir=out, config=ClaudeConfig(timeout_seconds=0.5))
    facts = json.loads((out / "claude-run.json").read_text(encoding="utf-8"))
    assert facts["timed_out"] is True
    assert facts["exit_code"] is None
    assert "timed out" in facts["failure"]


def test_nothing_is_saved_when_claude_was_not_started(
    call: Callable[..., ClaudeResult], fake: FakeClaude, tmp_path: Path
) -> None:
    out = tmp_path / "out"
    fail_reason(call, record_dir=out, config=ClaudeConfig(tools=("Bash",)))
    assert not out.exists()


def test_the_default_limit_is_long_and_can_be_changed() -> None:
    assert ClaudeConfig().timeout_seconds == 900.0
    assert ClaudeConfig(timeout_seconds=60).timeout_seconds == 60


def test_parent_environment_is_read_from_the_process_by_default(
    call: Callable[..., ClaudeResult], fake: FakeClaude, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "from-the-process")
    monkeypatch.setenv("UNRELATED_VARIABLE", "x")
    call()
    seen = set(fake.only_call()["env_names"])
    assert "CLAUDE_CODE_OAUTH_TOKEN" in seen
    assert "UNRELATED_VARIABLE" not in seen


def test_mapping_type_is_accepted_for_the_parent_environment(
    call: Callable[..., ClaudeResult], tmp_path: Path
) -> None:
    parent: Mapping[str, str] = {"PATH": os.environ["PATH"], "HOME": str(tmp_path)}
    assert call(parent_env=parent).structured_output == GOOD_OUTPUT


def test_only_the_references_folder_is_added_not_the_whole_plugin(
    call: Callable[..., ClaudeResult], fake: FakeClaude, plugin_dir: Path
) -> None:
    call()
    argv = fake.only_call()["argv"]
    added = [a for a in argv if a.startswith("--add-dir")]
    assert added == [f"--add-dir={(plugin_dir / 'skills' / PLUGIN / 'references').resolve()}"]
    assert str(plugin_dir.resolve()) != added[0].split("=", 1)[1]


def test_the_references_folder_follows_the_skill_name(
    call: Callable[..., ClaudeResult], fake: FakeClaude, plugin_dir: Path
) -> None:
    other = plugin_dir / "skills" / "other" / "references"
    other.mkdir(parents=True)
    call(config=ClaudeConfig(skill_name="other"))
    assert f"--add-dir={other.resolve()}" in fake.only_call()["argv"]


def test_a_missing_references_folder_is_refused_before_the_start(
    call: Callable[..., ClaudeResult], fake: FakeClaude, plugin_dir: Path
) -> None:
    (plugin_dir / "skills" / PLUGIN / "references").rmdir()
    assert "references directory" in fail_reason(call)
    assert fake.calls() == []


def test_a_json_schema_text_is_handed_over_as_it_is(
    call: Callable[..., ClaudeResult], fake: FakeClaude
) -> None:
    text = '{"type":"object","properties":{"b":{"type":"string"},"a":{"type":"string"}}}'
    call(json_schema=text)
    argv = fake.only_call()["argv"]
    assert f"--json-schema={text}" in argv


@pytest.mark.parametrize("text", ["not json", "[1]", '"s"'])
def test_a_json_schema_text_that_is_not_an_object_is_refused(
    call: Callable[..., ClaudeResult], fake: FakeClaude, text: str
) -> None:
    assert "JSON Schema" in fail_reason(call, json_schema=text)
    assert fake.calls() == []


def test_the_output_is_also_given_as_a_json_text(call: Callable[..., ClaudeResult]) -> None:
    result = call()
    assert json.loads(result.structured_output_json) == GOOD_OUTPUT


# ---------------------------------------------------------------------------
# the one log line that says the check of the start record passed (names and a count only)

GOOD_LINE = (
    f"{LAUNCH_CHECK_PREFIX} tools=Read,StructuredOutput mcp_servers=0 "
    f"plugins={PLUGIN},cc-plugin-agents-md,cc-plugin-easel"
)


def lines_of(*events: dict[str, Any]) -> list[str]:
    return [json.dumps(e) for e in events]


def test_the_log_line_of_a_passed_check_has_the_names_and_the_count(
    call: Callable[..., ClaudeResult],
    fake: FakeClaude,
    capsys: pytest.CaptureFixture[str],
) -> None:
    fake.install(
        stream(
            init_event(
                tools=["Read", "StructuredOutput"],
                plugins=[own_plugin(), builtin("cc-plugin-agents-md"), builtin("cc-plugin-easel")],
            ),
            tool_use_event("Read"),
            result_event(),
        )
    )
    call()
    assert capsys.readouterr().err == GOOD_LINE + "\n"


def test_the_log_line_is_exactly_one_line_for_each_call(
    call: Callable[..., ClaudeResult],
    fake: FakeClaude,
    capsys: pytest.CaptureFixture[str],
) -> None:
    call()
    call()
    lines = capsys.readouterr().err.splitlines()
    assert len(lines) == 2
    assert all(line.startswith(LAUNCH_CHECK_PREFIX) for line in lines)


@pytest.mark.parametrize(
    "bad",
    [
        stream(init_event(tools=["Read", "Bash"]), result_event()),
        stream(init_event(plugins=[]), result_event()),
        stream(init_event(plugins=[own_plugin(), builtin("cc-plugin-unknown")]), result_event()),
        stream(init_event(mcp_servers=[{"name": "memory"}]), result_event()),
        stream(init_event(), {"type": "system", "subtype": "hook_started"}, result_event()),
        stream(init_event(), result_event(permission_denials=[{"tool_name": "Bash"}])),
        stream(init_event(), result_event(is_error=True)),
        "not json\n",
        "",
    ],
    ids=[
        "tool",
        "no-plugin",
        "unknown-plugin",
        "mcp",
        "hook",
        "denials",
        "error-result",
        "not-json",
        "empty",
    ],
)
def test_no_log_line_is_written_when_a_check_fails(
    call: Callable[..., ClaudeResult],
    fake: FakeClaude,
    capsys: pytest.CaptureFixture[str],
    bad: str,
) -> None:
    fake.install(bad)
    fail_reason(call)
    assert LAUNCH_CHECK_PREFIX not in capsys.readouterr().err


def test_no_log_line_when_claude_exits_with_an_error_or_is_cut(
    call: Callable[..., ClaudeResult],
    fake: FakeClaude,
    capsys: pytest.CaptureFixture[str],
) -> None:
    fake.install(good_stream(), exit_code=3)
    fail_reason(call)
    fake.install(good_stream(), sleep=30)
    fail_reason(call, config=ClaudeConfig(timeout_seconds=0.5))
    assert LAUNCH_CHECK_PREFIX not in capsys.readouterr().err


def test_the_log_line_has_no_value_and_no_text_of_the_conversation(
    call: Callable[..., ClaudeResult],
    fake: FakeClaude,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    secret = "fake-" + "token-" + "0123456789"  # built from pieces: it is a made-up value
    text = "words-of-the-conversation-" + "abcdef"
    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", secret)
    monkeypatch.setenv("ANTHROPIC_API_KEY", secret)
    fake.install(
        stream(
            init_event(
                session_id=secret,
                cwd=f"/work/{secret}",
                model=text,
                tools=["Read"],
                mcp_servers=[],
                plugins=[{**own_plugin(), "path": f"/x/{secret}", "version": text}],
            ),
            {
                "type": "assistant",
                "message": {"role": "assistant", "content": [{"type": "text", "text": text}]},
            },
            tool_use_event("Read"),
            result_event(result=text),
        )
    )
    call(config=ClaudeConfig(pass_env_names=()))
    err = capsys.readouterr().err
    assert err == f"{LAUNCH_CHECK_PREFIX} tools=Read mcp_servers=0 plugins={PLUGIN}\n"
    for leaked in (secret, text, "CLAUDE_CODE_OAUTH_TOKEN", "ANTHROPIC_API_KEY", "/x/", "/work/"):
        assert leaked not in err


def test_launch_check_line_lists_each_name_once_in_the_order_it_first_appears() -> None:
    first = init_event(tools=["Read", "StructuredOutput"], plugins=[own_plugin(), builtin("b")])
    second = init_event(
        tools=["StructuredOutput", "Grep"], plugins=[builtin("b"), builtin("a"), own_plugin()]
    )
    assert launch_check_line(lines_of(first, result_event(), second)) == (
        f"{LAUNCH_CHECK_PREFIX} tools=Read,StructuredOutput,Grep mcp_servers=0 plugins={PLUGIN},b,a"
    )


def test_launch_check_line_counts_the_mcp_servers_and_shows_a_dash_for_nothing() -> None:
    nothing = init_event(tools=[], plugins=[], mcp_servers=[])
    assert launch_check_line(lines_of(nothing)) == (
        f"{LAUNCH_CHECK_PREFIX} tools=- mcp_servers=0 plugins=-"
    )
    two = init_event(mcp_servers=[{"name": "a"}, {"name": "b"}])
    assert " mcp_servers=2 " in launch_check_line(lines_of(two))
    assert launch_check_line([]) == f"{LAUNCH_CHECK_PREFIX} tools=- mcp_servers=0 plugins=-"


def test_launch_check_line_keeps_a_name_to_safe_characters_on_one_line() -> None:
    odd = init_event(
        tools=["Read\nsecret=1", "A,B", "x" * 200],
        plugins=["plug in\t=1", {"name": "p;rm -rf"}, {"path": "no-name"}, 7],
    )
    line = launch_check_line(lines_of(odd))
    assert "\n" not in line and "\t" not in line and " =" not in line
    assert line.startswith(f"{LAUNCH_CHECK_PREFIX} tools=Read?secret?1,A?B,")
    assert line.endswith(" plugins=plug?in??1,p?rm?-rf")  # entries without a name are skipped
    assert max(len(part) for part in line.split(" ")) <= 120
