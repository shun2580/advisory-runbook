"""Call ``claude -p`` once, with the tool restrictions on, and check how it ran.

This module is the only place that starts Claude Code. What it guarantees, and why each
argument is there, is written in ``docs/claude-invocation.md`` (sections 2, 4, 8 and 10).
Short version:

* ``claude`` runs **in the directory it is given** (an empty temporary directory that holds the
  input files and nothing else), never in the repository, with a **minimal environment**
  (not the caller's): ``PATH``, ``HOME``, the login variables that are set, and a few fixed
  switches. Only the *names* of the variables are ever logged, never a value.
* ``--restricted`` confines the file tools to the working directory, so the one folder outside
  it that the skill must read (``<plugin>/skills/<skill>/references``) is added with
  ``--add-dir`` -- that folder only, not the whole plugin. It must exist, or the call fails.
* The restriction arguments are always built; if one cannot be built, ``claude`` is **not**
  started and the call fails.
* The result is taken from **one place only**: ``structured_output`` of the last ``result``
  message of the ``stream-json`` output. The skill is not allowed to write files (no Write, no
  Edit). No ``structured_output`` means failure: there is no fallback to another field.
* After the run, the record of the run is checked (``evaluate_stream``). If any of the checks
  fails, the result is **not** taken and the call fails:

  - ``system/init``: ``tools`` is a subset of the tools that were allowed (plus
    ``STRUCTURED_OUTPUT_TOOL`` when a JSON Schema is handed over, see below), ``mcp_servers`` is
    empty, our plugin is in ``plugins`` and **every** entry of ``plugins`` is either our plugin
    or one of the built-in plugins in ``BUILTIN_PLUGINS`` (see below) in the shape a real
    record has (an object with ``path`` ``builtin`` and ``source`` ``<name>@builtin``), there is no
    ``plugin_errors``;
  - no ``tool_use`` of a tool that was not allowed, anywhere in the conversation;
  - no ``permission_denials`` and no ``permission_denied`` message (a trace of an attempt to
    use something that was not allowed);
  - no hook event (hooks run commands outside the tool restrictions);
  - the last ``result`` is a success and has a ``structured_output`` object.

* When every check passes, **one line** is written to the standard error output, names and a
  count only (``launch_check_line``): ``advisory_runbook: claude start record check passed:
  tools=<names> mcp_servers=<count> plugins=<names>``. No value, no text of the conversation.
  Nothing is written when a check fails (the failure reason is the line then).

* Failures are: timeout (cut by this module), exit code other than 0, output that is not JSON,
  no result, no ``structured_output``, a failed check. Each has a one-line reason
  (``ClaudeError.reason``). **There is no retry**: the same input is not run twice to hide
  variation.
* Everything about the run (time, ``claude --version``, arguments, names of the environment
  variables, exit code, duration, every line of the stream) can be saved in a directory
  (``RunRecord.save``), also when the run failed.

The tool that carries the answer
--------------------------------
With a JSON Schema, Claude Code adds one tool of its own to the session, ``StructuredOutput``,
and the agent calls it to return its answer. Official text (Agent SDK, "Structured outputs",
section "Recognize the StructuredOutput tool call",
https://code.claude.com/docs/en/agent-sdk/structured-outputs, read 2026-11-27):

    "your message stream carries a tool call named ``StructuredOutput`` that you never defined.
    Claude Code adds this tool to the session, and the agent calls it to return its answer. The
    system init message lists it in the ``tools`` array, and each call arrives as two blocks:
    A ``tool_use`` block named ``StructuredOutput``, whose input is the object the agent
    produced for your schema; A ``tool_result`` block reading ``Structured output provided
    successfully``"

So that one name is accepted in ``system/init`` ``tools`` and in ``tool_use``, **only when a
JSON Schema was handed over** (``json_schema_given`` of ``evaluate_run`` / ``evaluate_stream``;
``run_claude`` always hands one over). The name is matched exactly: ``StructuredOutputX`` or
any other name is refused. It is **not** put in ``--tools`` and not in ``READ_ONLY_TOOLS``.
That page describes the Agent SDK options ``outputFormat`` / ``output_format``; it does not say
that the command line's ``--json-schema`` works the same way. A real run has to show it
(``docs/claude-invocation.md`` section 8, row m).

The built-in plugins
--------------------
Claude Code lists plugins of its own (``cc-plugin-*``) in ``system/init`` ``plugins``, and how many
varies from run to run. There is **no official way to remove them** in a non-interactive run
(``docs/claude-invocation.md`` section 11), so the check goes the other way: a plugin that is
neither ours nor in ``BUILTIN_PLUGINS`` fails the call and the result is not taken. The names are
matched exactly. The list is tied to **Claude Code 2.1.332**: when the version is raised, look at
the real ``system/init`` again and review the list. How many of them show up is not checked.

The shapes read here are the ones the official headless documentation describes (see
``docs/claude-invocation.md`` section 5). Where the documentation does not say, the check is
strict: an unexpected shape fails.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final

from advisory_runbook.runbook.output import output_json_schema

#: Default wall-clock limit for one call, in seconds. ``claude`` has no such argument, so this
#: module cuts the process. Change it with ``ClaudeConfig.timeout_seconds``.
DEFAULT_TIMEOUT_SECONDS: Final[float] = 900.0
#: The name of the plugin that carries the skill (``plugin/.claude-plugin/plugin.json``).
DEFAULT_PLUGIN_NAME: Final[str] = "advisory-runbook"

#: Read-only built-in tools. ``ClaudeConfig.tools`` must be a subset of this set.
READ_ONLY_TOOLS: Final[frozenset[str]] = frozenset({"Read", "Glob", "Grep"})
#: The tool Claude Code adds to return the answer when a JSON Schema is given. Allowed in
#: ``system/init`` ``tools`` and in ``tool_use`` only then, by this exact name (no prefix match).
#: Source: https://code.claude.com/docs/en/agent-sdk/structured-outputs ("Claude Code adds this
#: tool to the session ... The system init message lists it in the ``tools`` array"; "A
#: ``tool_use`` block named ``StructuredOutput``").
STRUCTURED_OUTPUT_TOOL: Final[str] = "StructuredOutput"
#: The built-in plugins that may appear in ``system/init`` ``plugins`` (exact names). These are
#: the five that the real ``system/init`` records of Claude Code **2.1.332** listed (two runs, 5
#: and 4 of them: ``cc-plugin-easel`` came and went). Tied to that version: review this list
#: whenever the pinned Claude Code version is raised (``docs/claude-invocation.md`` section 11).
#: Not in it on purpose: ``cc-plugin-you-should-know`` (off unless turned on; it starts a side
#: agent), ``cc-plugin-diff`` and ``cc-plugin-sec-default`` (never seen in a record). A name that
#: shows up in a real record is added here only after its contents were looked at.
BUILTIN_PLUGINS: Final[tuple[str, ...]] = (
    "cc-plugin-agents-md",
    "cc-plugin-easel",
    "cc-plugin-plugin-authoring",
    "cc-plugin-privacy",
    "cc-plugin-telemetry",
)
#: Denied by name on top of ``--tools`` (a bare name removes the tool from the context).
DENIED_TOOLS: Final[tuple[str, ...]] = (
    "Bash",
    "PowerShell",
    "WebFetch",
    "WebSearch",
    "Write",
    "Edit",
    "mcp__*",
)

#: Always set in the child's environment. ``DISABLE_UPDATES=1`` blocks every update path
#: ("all updates including manual ``claude update`` and ``claude install``", code.claude.com
#: env-vars page), so the pinned version cannot move while a run is going on.
FIXED_ENV: Final[Mapping[str, str]] = {
    "ENABLE_CLAUDEAI_MCP_SERVERS": "false",
    "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1",
    "DISABLE_UPDATES": "1",
}
#: Copied from the caller's environment when they are set there (names only are logged).
#: ``PATH`` and ``HOME`` are required; the others are the ways to log in
#: (docs/claude-invocation.md section 5) and ``CLAUDE_CONFIG_DIR`` (where the login lives).
REQUIRED_ENV_NAMES: Final[tuple[str, ...]] = ("PATH", "HOME")
LOGIN_ENV_NAMES: Final[tuple[str, ...]] = (
    "CLAUDE_CODE_OAUTH_TOKEN",
    "ANTHROPIC_API_KEY",
    "ANTHROPIC_AUTH_TOKEN",
    "CLAUDE_CONFIG_DIR",
)
#: Names a caller may not pass on (they would undo the isolation or are set by a parent
#: Claude Code session).
FORBIDDEN_ENV_NAMES: Final[frozenset[str]] = frozenset(
    {
        *FIXED_ENV,
        "CLAUDECODE",
        "CLAUDE_CODE_CHILD_SESSION",
        "CLAUDE_PID",
    }
)

#: The suffix of the id of a built-in plugin (``<name>@builtin``), as ``source`` shows it.
BUILTIN_SUFFIX: Final[str] = "@builtin"
#: The ``path`` of a built-in plugin in ``system/init`` (every real record shows ``builtin``).
BUILTIN_PATH: Final[str] = "builtin"

#: A directory that holds project settings for Claude Code. The working directory must not.
PROJECT_CONFIG_NAMES: Final[tuple[str, ...]] = (
    ".claude",
    ".mcp.json",
    "CLAUDE.md",
    "CLAUDE.local.md",
    "AGENTS.md",
)

#: The arguments that must be in the command, whatever else changes. Checked before the start.
_REQUIRED_FLAGS: Final[tuple[str, ...]] = (
    "--restricted",
    "--tools=",
    "--disallowedTools=",
    "--strict-mcp-config",
    "--mcp-config=",
    "--permission-mode=dontAsk",
    "--permission-prompts=none",
    "--no-session-persistence",
    "--output-format=stream-json",
    "--verbose",
    "--include-hook-events",
    "--json-schema=",
    "--plugin-dir=",
    "--add-dir=",
)

#: The start of the one log line that says the check of the start record passed.
LAUNCH_CHECK_PREFIX: Final[str] = "advisory_runbook: claude start record check passed:"

_VERSION_TIMEOUT_SECONDS: Final[float] = 30.0
_TERM_GRACE_SECONDS: Final[float] = 5.0
_MAX_NAME_SHOWN: Final[int] = 80


class ClaudeError(Exception):
    """The call failed. ``reason`` is one line; ``record`` is there when ``claude`` was started."""

    def __init__(self, reason: str, record: RunRecord | None = None) -> None:
        reason = " ".join(reason.split())
        super().__init__(reason)
        self.reason = reason
        self.record = record


@dataclass(frozen=True)
class ClaudeConfig:
    """Settings of one call. The defaults are the safe ones."""

    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS
    plugin_name: str = DEFAULT_PLUGIN_NAME
    #: Built-in tools handed to ``--tools``. Read-only ones only.
    tools: tuple[str, ...] = ("Read",)
    #: Tools allowed to appear in ``system/init`` and in ``tool_use`` besides ``tools`` and
    #: besides ``STRUCTURED_OUTPUT_TOOL`` (only for a name a real run has shown).
    extra_allowed_tools: tuple[str, ...] = ()
    #: More environment variable names to copy from the caller (names only; no values here).
    pass_env_names: tuple[str, ...] = ()
    #: Built-in plugins that may be listed in ``system/init`` besides our own plugin. Exact
    #: names; tied to Claude Code 2.1.332 (see ``BUILTIN_PLUGINS``).
    builtin_plugins: tuple[str, ...] = BUILTIN_PLUGINS
    #: The program to run, looked up on the ``PATH`` that is handed to the child.
    executable: str = "claude"
    #: The skill's folder name inside the plugin (``skills/<name>/``). Its ``references/``
    #: folder is the one place outside the working directory the skill may read.
    skill_name: str = DEFAULT_PLUGIN_NAME

    def references_dir(self, plugin_dir: Path) -> Path:
        return plugin_dir / "skills" / self.skill_name / "references"

    def allowed_tools(self, *, json_schema_given: bool = False) -> frozenset[str]:
        """Names allowed in ``system/init`` and ``tool_use`` (``StructuredOutput``: schema only)."""
        names = frozenset(self.tools) | frozenset(self.extra_allowed_tools)
        if json_schema_given:
            names |= {STRUCTURED_OUTPUT_TOOL}
        return names


@dataclass(frozen=True)
class RunRecord:
    """What happened in one run. Nothing secret: environment variables are names only."""

    started_at: str
    claude_version: str
    cwd: str
    args: tuple[str, ...]
    env_names: tuple[str, ...]
    exit_code: int | None
    timed_out: bool
    duration_seconds: float
    stdout: str
    stderr: str
    #: The one-line reason when the call failed; ``None`` when it was accepted.
    failure: str | None = None

    def stream_lines(self) -> list[str]:
        return [line for line in self.stdout.splitlines() if line.strip()]

    def save(self, directory: Path, name: str = "claude-run") -> tuple[Path, Path, Path]:
        """Write ``<name>.json`` (facts), ``<name>.stream.jsonl`` (every line) and the stderr."""
        directory.mkdir(parents=True, exist_ok=True)
        facts = {k: v for k, v in asdict(self).items() if k not in ("stdout", "stderr")}
        facts["stream_line_count"] = len(self.stream_lines())
        meta = directory / f"{name}.json"
        stream = directory / f"{name}.stream.jsonl"
        err = directory / f"{name}.stderr.txt"
        meta.write_text(json.dumps(facts, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        stream.write_text(self.stdout, encoding="utf-8")
        err.write_text(self.stderr, encoding="utf-8")
        return meta, stream, err


@dataclass(frozen=True)
class ClaudeResult:
    """An accepted run: the object the skill returned, and the record of the run."""

    structured_output: dict[str, Any]
    record: RunRecord

    @property
    def structured_output_json(self) -> str:
        """The same object as one JSON text (what ``validate`` takes)."""
        return json.dumps(self.structured_output, ensure_ascii=False)


# ---------------------------------------------------------------------------
# building the command


def default_json_schema() -> dict[str, Any]:
    """The JSON Schema of the skill's output: the one ``output.output_json_schema()`` builds.

    There is one source of the schema; this module does not build another one.
    """
    schema = json.loads(output_json_schema())
    if not isinstance(schema, dict):  # cannot happen: it is made from a model
        raise ClaudeError("the JSON Schema of the skill output is not an object")
    return schema


def build_args(
    prompt: str,
    plugin_dir: Path,
    config: ClaudeConfig,
    json_schema: Mapping[str, Any] | str,
) -> list[str]:
    """The arguments after the program name. Raises ``ClaudeError`` if a restriction is missing.

    Options that take a list or a path are written as ``--name=value`` with a single
    comma-joined value, so that none of them can take the prompt as one more value.
    """
    if not prompt.strip():
        raise ClaudeError("the prompt is empty")
    if prompt.lstrip().startswith("-"):
        raise ClaudeError("the prompt starts with '-' and could be read as an option")
    if not config.tools:
        raise ClaudeError("no tool is allowed: the skill could not read its input")
    not_read_only = sorted(set(config.tools) - READ_ONLY_TOOLS)
    if not_read_only:
        raise ClaudeError(
            f"tool not allowed (read-only tools only: {', '.join(sorted(READ_ONLY_TOOLS))}): "
            f"{', '.join(_shown(n) for n in not_read_only)}"
        )
    args = [
        "-p",
        prompt,
        "--restricted",
        f"--tools={','.join(config.tools)}",
        f"--disallowedTools={','.join(DENIED_TOOLS)}",
        "--strict-mcp-config",
        f"--mcp-config={json.dumps({'mcpServers': {}}, separators=(',', ':'))}",
        "--permission-mode=dontAsk",
        "--permission-prompts=none",
        "--no-session-persistence",
        "--output-format=stream-json",
        "--verbose",
        "--include-hook-events",
        f"--json-schema={_schema_text(json_schema)}",
        f"--plugin-dir={plugin_dir}",
        f"--add-dir={config.references_dir(plugin_dir)}",
    ]
    missing = [flag for flag in _REQUIRED_FLAGS if not any(a.startswith(flag) for a in args[2:])]
    if missing:  # a guard against a later edit that drops one; claude is not started
        raise ClaudeError(f"restriction argument could not be built: {', '.join(missing)}")
    return args


def _schema_text(json_schema: Mapping[str, Any] | str) -> str:
    """The JSON Schema as one compact text. A text is passed on as it is, once it parses."""
    if isinstance(json_schema, str):
        try:
            parsed = json.loads(json_schema)
        except json.JSONDecodeError as exc:
            raise ClaudeError("the JSON Schema is not JSON") from exc
        if not isinstance(parsed, dict):
            raise ClaudeError("the JSON Schema is not an object")
        return json_schema
    return json.dumps(json_schema, sort_keys=True, separators=(",", ":"))


def build_env(parent: Mapping[str, str], config: ClaudeConfig) -> dict[str, str]:
    """The environment of the child: ``PATH``, ``HOME``, login variables that are set, fixed."""
    extra = tuple(config.pass_env_names)
    forbidden = sorted(set(extra) & FORBIDDEN_ENV_NAMES)
    if forbidden:
        raise ClaudeError(f"environment variable may not be passed on: {', '.join(forbidden)}")
    env: dict[str, str] = {}
    for name in REQUIRED_ENV_NAMES:
        value = parent.get(name)
        if not value:
            raise ClaudeError(f"environment variable {name} is not set")
        env[name] = value
    for name in (*LOGIN_ENV_NAMES, *extra):
        value = parent.get(name)
        if value:
            env[name] = value
    env.update(FIXED_ENV)
    return env


def _check_workdir(workdir: Path) -> None:
    if not workdir.is_dir():
        raise ClaudeError(f"working directory does not exist: {_shown(str(workdir))}")
    found = [n for n in PROJECT_CONFIG_NAMES if (workdir / n).exists()]
    if found:
        raise ClaudeError(
            f"working directory holds project settings of Claude Code: {', '.join(found)}"
        )


def _shown(text: str) -> str:
    one = " ".join(str(text).split())
    return one if len(one) <= _MAX_NAME_SHOWN else one[: _MAX_NAME_SHOWN - 3] + "..."


# ---------------------------------------------------------------------------
# running


def _stop_group(proc: subprocess.Popen[str]) -> None:
    """End the process and the processes it started (this module's own child only)."""
    try:
        os.killpg(proc.pid, signal.SIGTERM)
    except ProcessLookupError:
        return
    try:
        proc.wait(timeout=_TERM_GRACE_SECONDS)
    except subprocess.TimeoutExpired:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(proc.pid, signal.SIGKILL)


def _claude_version(executable: str, env: Mapping[str, str], cwd: Path) -> str:
    try:
        done = subprocess.run(
            [executable, "--version"],
            cwd=cwd,
            env=dict(env),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=_VERSION_TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return f"unknown ({type(exc).__name__})"
    lines = done.stdout.strip().splitlines()
    if done.returncode != 0 or not lines:
        return f"unknown (exit {done.returncode})"
    return _shown(lines[0])


def _execute(
    executable: str,
    args: list[str],
    env: Mapping[str, str],
    cwd: Path,
    timeout_seconds: float,
) -> RunRecord:
    started_at = datetime.now(UTC).astimezone().isoformat(timespec="seconds")
    version = _claude_version(executable, env, cwd)
    begin = time.monotonic()
    timed_out = False
    try:
        proc = subprocess.Popen(
            [executable, *args],
            cwd=cwd,
            env=dict(env),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            start_new_session=True,
        )
    except OSError as exc:
        raise ClaudeError(f"claude could not be started: {type(exc).__name__}") from exc
    try:
        stdout, stderr = proc.communicate(timeout=timeout_seconds)
    except subprocess.TimeoutExpired:
        timed_out = True
        _stop_group(proc)
        try:
            stdout, stderr = proc.communicate(timeout=_TERM_GRACE_SECONDS)
        except subprocess.TimeoutExpired:
            stdout, stderr = "", ""
    duration = time.monotonic() - begin
    return RunRecord(
        started_at=started_at,
        claude_version=version,
        cwd=str(cwd),
        args=tuple(args),
        env_names=tuple(sorted(env)),
        exit_code=None if timed_out else proc.returncode,
        timed_out=timed_out,
        duration_seconds=round(duration, 3),
        stdout=stdout or "",
        stderr=stderr or "",
    )


def run_claude(
    workdir: Path,
    prompt: str,
    plugin_dir: Path,
    *,
    config: ClaudeConfig | None = None,
    json_schema: Mapping[str, Any] | str | None = None,
    record_dir: Path | None = None,
    record_name: str = "claude-run",
    parent_env: Mapping[str, str] | None = None,
) -> ClaudeResult:
    """Run ``claude -p`` in ``workdir`` once; return the skill's object or raise ``ClaudeError``.

    ``workdir`` is an empty temporary directory that already holds the input files (made by the
    caller). ``record_dir``: when given, the record of the run is saved there, also on failure.
    """
    config = config or ClaudeConfig()
    if config.timeout_seconds <= 0:
        raise ClaudeError("the time limit must be positive")
    schema = json_schema if json_schema is not None else default_json_schema()
    workdir = workdir.resolve()
    plugin_dir = plugin_dir.resolve()
    _check_workdir(workdir)
    if not plugin_dir.is_dir():
        raise ClaudeError(f"plugin directory does not exist: {_shown(str(plugin_dir))}")
    references = config.references_dir(plugin_dir)
    if not references.is_dir():
        raise ClaudeError(f"references directory does not exist: {_shown(str(references))}")
    args = build_args(prompt, plugin_dir, config, schema)
    env = build_env(os.environ if parent_env is None else parent_env, config)
    executable = shutil.which(config.executable, path=env["PATH"])
    if executable is None:
        raise ClaudeError(f"{config.executable} was not found on PATH")

    record = _execute(executable, args, env, workdir, config.timeout_seconds)
    try:
        output = evaluate_run(record, config, json_schema_given=True)  # build_args always adds it
    except ClaudeError as exc:
        failed = replace(record, failure=exc.reason)
        if record_dir is not None:
            failed.save(record_dir, record_name)
        raise ClaudeError(exc.reason, failed) from exc
    if record_dir is not None:
        record.save(record_dir, record_name)
    print(launch_check_line(record.stream_lines()), file=sys.stderr, flush=True)
    return ClaudeResult(structured_output=output, record=record)


# ---------------------------------------------------------------------------
# checking the run


def evaluate_run(
    record: RunRecord, config: ClaudeConfig, *, json_schema_given: bool = False
) -> dict[str, Any]:
    """Accept or refuse a finished run. Returns the skill's object or raises ``ClaudeError``.

    ``json_schema_given``: a JSON Schema was handed to ``claude``; only then is the tool
    ``StructuredOutput`` (added by Claude Code itself) accepted.
    """
    if record.timed_out:
        raise ClaudeError(f"timed out after {config.timeout_seconds:g} seconds")
    if record.exit_code != 0:
        raise ClaudeError(f"claude exited with code {record.exit_code}")
    return evaluate_stream(record.stream_lines(), config, json_schema_given=json_schema_given)


def evaluate_stream(
    lines: Iterable[str], config: ClaudeConfig, *, json_schema_given: bool = False
) -> dict[str, Any]:
    """Check the ``stream-json`` lines and return ``structured_output`` of the last result."""
    events: list[dict[str, Any]] = []
    for number, line in enumerate(lines, start=1):
        try:
            event = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ClaudeError(f"output is not JSON (line {number})") from exc
        if not isinstance(event, dict):
            raise ClaudeError(f"output line {number} is not a JSON object")
        events.append(event)
    if not events:
        raise ClaudeError("claude printed no output")

    allowed = config.allowed_tools(json_schema_given=json_schema_given)
    inits = [e for e in events if _is_system(e, "init")]
    if not inits:
        raise ClaudeError("start record (system/init) is missing")
    for init in inits:
        _check_init(init, allowed, config.plugin_name, frozenset(config.builtin_plugins))
    for event in events:
        _check_event(event, allowed)
    return _take_result(events)


def launch_check_line(lines: Iterable[str]) -> str:
    """The one log line for a stream whose start record passed the checks. Names only.

    ``tools=`` and ``plugins=`` are the names listed in ``system/init`` (comma-joined, in the
    order they first appear, once each; a name is cut to safe characters), ``mcp_servers=`` is the
    number of MCP servers (the most any ``system/init`` lists). The stream must be one that
    ``evaluate_stream`` accepted; no value of the environment and no text of the conversation is
    read or written here.
    """
    tools: list[str] = []
    plugins: list[str] = []
    servers = 0
    for line in lines:
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(event, dict) or not _is_system(event, "init"):
            continue
        for name in _names(event.get("tools")):
            _add_once(tools, name)
        for name in _names(event.get("plugins")):
            _add_once(plugins, name)
        found = event.get("mcp_servers")
        servers = max(servers, len(found) if isinstance(found, list) else 0)
    return (
        f"{LAUNCH_CHECK_PREFIX} tools={','.join(tools) or '-'} mcp_servers={servers} "
        f"plugins={','.join(plugins) or '-'}"
    )


def _names(value: object) -> list[str]:
    """The names in a list of names or of entries with a ``name`` (anything else is skipped)."""
    if not isinstance(value, list):
        return []
    found = [_plugin_entry_name(item) for item in value]
    return [_log_name(name) for name in found if name]


def _log_name(name: str) -> str:
    """A name for the log: only letters, digits and ``_ . @ : -``; anything else becomes ``?``."""
    return _shown(re.sub(r"[^\w.@:-]", "?", name.strip()))


def _add_once(names: list[str], name: str) -> None:
    if name not in names:
        names.append(name)


def _is_system(event: Mapping[str, Any], subtype: str) -> bool:
    return event.get("type") == "system" and event.get("subtype") == subtype


def _check_init(
    init: Mapping[str, Any],
    allowed: frozenset[str],
    plugin_name: str,
    builtin_plugins: frozenset[str],
) -> None:
    tools = init.get("tools")
    if not isinstance(tools, list) or not all(isinstance(t, str) for t in tools):
        raise ClaudeError("system/init has no list of tools")
    extra = sorted(set(tools) - allowed)
    if extra:
        raise ClaudeError(
            f"system/init lists tools that were not allowed: {', '.join(_shown(t) for t in extra)}"
        )
    servers = init.get("mcp_servers")
    if not isinstance(servers, list):
        raise ClaudeError("system/init has no list of mcp_servers")
    if servers:
        raise ClaudeError(f"system/init lists {len(servers)} MCP server(s); none are allowed")
    plugins = init.get("plugins")
    if not isinstance(plugins, list) or not any(_plugin_is(p, plugin_name) for p in plugins):
        raise ClaudeError(f"plugin {plugin_name} is not in system/init plugins")
    for entry in plugins:
        _check_plugin_entry(entry, plugin_name, builtin_plugins)
    errors = init.get("plugin_errors")
    if errors:
        raise ClaudeError(f"system/init reports plugin_errors ({_count(errors)})")


def _plugin_is(entry: object, plugin_name: str) -> bool:
    name = entry.get("name") if isinstance(entry, dict) else entry
    return isinstance(name, str) and (name == plugin_name or name.startswith(f"{plugin_name}@"))


def _plugin_entry_name(entry: object) -> str | None:
    name = entry.get("name") if isinstance(entry, dict) else entry
    return name if isinstance(name, str) else None


def _check_plugin_entry(entry: object, plugin_name: str, builtin_plugins: frozenset[str]) -> None:
    """Accept our plugin or a listed built-in one in the shape a real record has; refuse the rest.

    A real record lists a built-in plugin as an object with ``name``, ``path`` ``builtin`` and
    ``source`` ``<name>@builtin``. Anything else for a listed name (a string, a missing or
    another ``source``, another ``path``) is a shape that was not seen, so it fails.
    """
    if _plugin_is(entry, plugin_name):
        return
    name = _plugin_entry_name(entry)
    if name is None:
        raise ClaudeError("system/init lists a plugin without a name")
    if name not in builtin_plugins:
        raise ClaudeError(f"system/init lists a plugin that is not allowed: {_shown(name)}")
    if not isinstance(entry, dict):
        raise ClaudeError(f"system/init lists plugin {_shown(name)} as a string, not as an object")
    source = entry.get("source")
    if source != f"{name}{BUILTIN_SUFFIX}":
        shown = "none" if source is None else _shown(str(source))
        raise ClaudeError(f"system/init lists plugin {_shown(name)} with another source: {shown}")
    path = entry.get("path")
    if path != BUILTIN_PATH:
        shown = "none" if path is None else _shown(str(path))
        raise ClaudeError(f"system/init lists plugin {_shown(name)} with another path: {shown}")


def _count(value: object) -> str:
    return f"{len(value)} entries" if isinstance(value, list) else "present"


def _check_event(event: Mapping[str, Any], allowed: frozenset[str]) -> None:
    kind = event.get("type")
    subtype = event.get("subtype")
    if (isinstance(kind, str) and kind.startswith("hook_")) or (
        kind == "system" and isinstance(subtype, str) and subtype.startswith("hook_")
    ):
        raise ClaudeError(f"a hook event appeared ({_shown(str(subtype or kind))}); none allowed")
    if kind == "permission_denied" or _is_system(event, "permission_denied"):
        raise ClaudeError("a tool call was denied (permission_denied)")
    for name in _tool_use_names(event):
        if name not in allowed:
            raise ClaudeError(f"tool_use of a tool that was not allowed: {_shown(name)}")


def _tool_use_names(event: Mapping[str, Any]) -> list[str]:
    """Names of every ``tool_use`` block in a message (``assistant``/``user``/``stream_event``)."""
    blocks: list[object] = []
    message = event.get("message")
    if isinstance(message, dict):
        content = message.get("content")
        if isinstance(content, list):
            blocks.extend(content)
    inner = event.get("event")
    if isinstance(inner, dict):
        blocks.append(inner.get("content_block"))
    names: list[str] = []
    for block in blocks:
        if isinstance(block, dict) and block.get("type") == "tool_use":
            name = block.get("name")
            names.append(name if isinstance(name, str) else "<unnamed>")
    return names


def _take_result(events: list[dict[str, Any]]) -> dict[str, Any]:
    results = [e for e in events if e.get("type") == "result"]
    if not results:
        raise ClaudeError("no result message in the output")
    result = results[-1]
    denials = result.get("permission_denials")
    if denials:
        raise ClaudeError(f"result has permission_denials ({_count(denials)})")
    if result.get("is_error") is True or result.get("subtype") != "success":
        raise ClaudeError(
            f"result is not a success (subtype: {_shown(str(result.get('subtype')))})"
        )
    output = result.get("structured_output")
    if not isinstance(output, dict):
        raise ClaudeError("result has no structured_output object")
    return output
