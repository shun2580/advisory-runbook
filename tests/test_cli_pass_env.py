"""``--pass-env``: the way to hand more environment variable names to the skill call.

Only names are given (never values). The names that may not be passed on stay refused, and no
value is written anywhere.
"""

from __future__ import annotations

import json
import os
import subprocess
from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from advisory_runbook import cli
from advisory_runbook.cli import _with_passed_env, main
from advisory_runbook.events import EXIT_USAGE
from advisory_runbook.models import Product
from advisory_runbook.runbook.claude import (
    FORBIDDEN_ENV_NAMES,
    ClaudeConfig,
    ClaudeError,
    ClaudeResult,
    build_env,
)
from advisory_runbook.runbook.pipeline import Components
from advisory_runbook.scheduled import (
    CLOUD_ROUTES,
    EXIT_FAILED,
    EXIT_OK,
    NO_LOGIN,
    login_problem,
)
from tests.factories import advisory
from tests.fake_claude import install
from tests.runbook_helpers import (
    TEXT_A,
    FakeClaude,
    components,
    fake_record,
    release_event,
    report_of,
)
from tests.scheduled_helpers import LOGIN, World
from tests.test_e2e_fake_claude import (
    NGINX,
    TOOL_COMMAND,
    TREE_ENV,
    make_report,
)

#: Fake values. They must never be seen outside the one place that receives them.
FAKE_VALUE = "fake-" + "value-0123456789"
PROXY = "ADVISORY_TEST_PROXY"
REGION = "ADVISORY_TEST_REGION"


def _report(tmp_path: Path) -> Path:
    event = release_event(advisory("CVE-2026-100001", text=TEXT_A), version="1.2.4")
    path = tmp_path / "report.json"
    path.write_text(report_of(event).model_dump_json(indent=2) + "\n", encoding="utf-8")
    return path


def _runbook(tmp_path: Path, fake: FakeClaude, *more: str) -> int:
    argv = ["runbook", "--report", str(_report(tmp_path)), "--out-dir", str(tmp_path / "out")]
    return main([*argv, *more], components=components(fake))


# ---------------------------------------------------------------------------
# the option is on the three commands that call the skill
# ---------------------------------------------------------------------------


def test_the_names_reach_the_settings_of_the_runbook_command(tmp_path: Path) -> None:
    fake = FakeClaude()
    assert _runbook(tmp_path, fake, "--pass-env", PROXY, "--pass-env", REGION) == 0
    (call,) = fake.calls
    assert call["config"].pass_env_names == (PROXY, REGION)


def test_without_the_option_nothing_is_added(tmp_path: Path) -> None:
    fake = FakeClaude()
    assert _runbook(tmp_path, fake) == 0
    (call,) = fake.calls
    assert call["config"].pass_env_names == ()


def test_a_repeated_name_is_passed_once(tmp_path: Path) -> None:
    fake = FakeClaude()
    assert _runbook(tmp_path, fake, "--pass-env", PROXY, "--pass-env", PROXY) == 0
    (call,) = fake.calls
    assert call["config"].pass_env_names == (PROXY,)


def test_the_names_reach_the_settings_of_the_manual_run(tmp_path: Path) -> None:
    world = World(tmp_path)
    world.serve(nginx_new=True)
    code = main(
        [
            "run-manual",
            "--product",
            "nginx",
            "--version",
            "1.2.5",
            "--out-dir",
            str(tmp_path / "out"),
            "--pass-env",
            PROXY,
        ],
        registry=world.reg,
        components=components(world.claude),
        api=world.gh,
        notifiers=[],
        environ=LOGIN,
    )
    assert code == 0
    (call,) = world.claude.calls
    assert call["config"].pass_env_names == (PROXY,)


def test_the_names_reach_the_settings_of_the_scheduled_run(tmp_path: Path) -> None:
    world = World(tmp_path)
    assert world.scheduled() == 0  # the first run only records what is published
    world.serve(nginx_new=True)
    code = main(
        [
            "run-scheduled",
            "--state-dir",
            str(world.state_dir),
            "--out-dir",
            str(tmp_path / "out-next"),
            "--pass-env",
            PROXY,
            "--pass-env",
            REGION,
        ],
        registry=world.reg,
        components=components(world.claude),
        api=world.gh,
        notifiers=[],
        environ=LOGIN,
    )
    assert code == 0
    (call,) = world.claude.calls
    assert call["config"].pass_env_names == (PROXY, REGION)


def test_the_option_is_in_the_help_of_the_three_commands(
    capsys: pytest.CaptureFixture[str],
) -> None:
    for command in ("runbook", "run-scheduled", "run-manual"):
        with pytest.raises(SystemExit) as stopped:
            main([command, "--help"])
        assert stopped.value.code == 0
        assert "--pass-env NAME" in capsys.readouterr().out


# ---------------------------------------------------------------------------
# the names that may not be passed on stay refused
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("name", sorted(FORBIDDEN_ENV_NAMES))
def test_a_name_that_may_not_be_passed_on_is_refused_before_anything_runs(
    tmp_path: Path, name: str, capsys: pytest.CaptureFixture[str]
) -> None:
    fake = FakeClaude()
    with pytest.raises(SystemExit) as stopped:
        _runbook(tmp_path, fake, "--pass-env", name)
    assert stopped.value.code == EXIT_USAGE
    assert f"environment variable may not be passed on: {name}" in capsys.readouterr().err
    assert fake.calls == []
    assert not (tmp_path / "out").exists()


def test_the_wrapper_does_not_lift_the_refusal_of_the_environment_builder() -> None:
    """Whatever reaches the settings, ``build_env`` still refuses a forbidden name."""
    seen: list[ClaudeError] = []

    def inner(
        workdir: Path,
        prompt: str,
        plugin_dir: Path,
        *,
        config: ClaudeConfig,
        json_schema: Mapping[str, Any],
        record_dir: Path | None,
        record_name: str,
    ) -> ClaudeResult:
        try:
            build_env({"PATH": "/bin", "HOME": "/home/x"}, config)
        except ClaudeError as exc:
            seen.append(exc)
            raise
        return ClaudeResult(structured_output={}, record=fake_record())

    base = components(FakeClaude())
    wrapped = _with_passed_env(replace(base, run_claude=inner), ["DISABLE_UPDATES"])
    with pytest.raises(ClaudeError, match="may not be passed on: DISABLE_UPDATES"):
        wrapped.run_claude(
            Path("."),
            "p",
            Path("."),
            config=ClaudeConfig(),
            json_schema={},
            record_dir=None,
            record_name="x",
        )
    assert len(seen) == 1


@pytest.mark.parametrize(
    "given",
    [
        f"{PROXY}={FAKE_VALUE}",
        FAKE_VALUE,
        "NAME WITH SPACE",
        "1STARTS_WITH_A_DIGIT",
        "",
    ],
)
def test_something_that_is_not_a_name_is_refused_and_never_repeated(
    tmp_path: Path, given: str, capsys: pytest.CaptureFixture[str]
) -> None:
    fake = FakeClaude()
    with pytest.raises(SystemExit) as stopped:
        _runbook(tmp_path, fake, "--pass-env", given)
    assert stopped.value.code == EXIT_USAGE
    err = capsys.readouterr().err
    assert "not an environment variable name" in err
    if given:
        assert given not in err
    assert FAKE_VALUE not in err
    assert fake.calls == []


def test_the_option_needs_a_name() -> None:
    with pytest.raises(SystemExit) as stopped:
        main(["runbook", "--report", "r.json", "--out-dir", "o", "--pass-env"])
    assert stopped.value.code == EXIT_USAGE


def test_the_default_of_the_option_is_not_shared_between_parsers() -> None:
    first = cli.build_parser().parse_args(
        ["runbook", "--report", "r", "--out-dir", "o", "--pass-env", PROXY]
    )
    second = cli.build_parser().parse_args(["runbook", "--report", "r", "--out-dir", "o"])
    assert first.pass_env == [PROXY]
    assert second.pass_env == []


# ---------------------------------------------------------------------------
# as a real process, with the real environment builder and a fake claude
# ---------------------------------------------------------------------------


def _process(tmp_path: Path, *extra: str) -> tuple[subprocess.CompletedProcess[str], Path, Any]:
    root = tmp_path / "proc"
    root.mkdir()
    fake = install(root / "bin")
    report = root / "report.json"
    report.write_text(make_report(NGINX).model_dump_json(indent=2), encoding="utf-8")
    home = root / "home"
    home.mkdir()
    result = root / "result.json"
    records = root / "records"
    env = {
        "PATH": f"{fake.bin_dir}{os.pathsep}{os.environ['PATH']}",
        "HOME": str(home),
        PROXY: FAKE_VALUE,
        REGION: FAKE_VALUE,
        **TREE_ENV,
    }
    proc = subprocess.run(
        [
            *TOOL_COMMAND,
            "runbook",
            "--report",
            str(report),
            "--out-dir",
            str(root / "out"),
            "--result",
            str(result),
            "--record-dir",
            str(records),
            *extra,
        ],
        env=env,
        cwd=root,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    texts = [proc.stdout, proc.stderr]
    for path in (result, *records.glob("*")):
        if path.exists():
            texts.append(path.read_text(encoding="utf-8"))
    texts += [json.dumps(c) for c in fake.calls()]
    return proc, result, (fake, texts)


def test_a_named_variable_reaches_the_skill_call_and_its_value_is_written_nowhere(
    tmp_path: Path,
) -> None:
    proc, _, (fake, texts) = _process(tmp_path, "--pass-env", PROXY)
    assert proc.returncode == 0, proc.stderr
    (call,) = fake.calls()
    assert PROXY in call["env_names"]
    assert REGION not in call["env_names"]  # set in the environment, but not named
    assert not any(FAKE_VALUE in text for text in texts)
    # the name is in the record of the call (names only)
    saved = json.loads(next((tmp_path / "proc" / "records").glob("*.json")).read_text("utf-8"))
    assert PROXY in saved["env_names"]


def test_without_the_option_the_variable_does_not_reach_the_skill_call(tmp_path: Path) -> None:
    proc, _, (fake, texts) = _process(tmp_path)
    assert proc.returncode == 0, proc.stderr
    (call,) = fake.calls()
    assert PROXY not in call["env_names"] and REGION not in call["env_names"]
    assert not any(FAKE_VALUE in text for text in texts)


def test_a_forbidden_name_stops_the_process_before_the_skill_is_called(tmp_path: Path) -> None:
    proc, _, (fake, texts) = _process(tmp_path, "--pass-env", "DISABLE_UPDATES")
    assert proc.returncode == EXIT_USAGE
    assert "environment variable may not be passed on: DISABLE_UPDATES" in proc.stderr
    assert fake.calls() == []
    assert not any(FAKE_VALUE in text for text in texts)


def test_the_components_type_is_unchanged_by_the_wrapper() -> None:
    base = components(FakeClaude())
    assert _with_passed_env(base, []) is base
    wrapped = _with_passed_env(base, [PROXY])
    assert isinstance(wrapped, Components)
    assert wrapped.render is base.render and wrapped.render_update is base.render_update


# ---------------------------------------------------------------------------
# a cloud provider variable handed over with the option is a way to log in
#
# The three variables rank first in Claude Code's order of credentials, so they are counted as one
# way to log in, together, and only when the option hands them to the child. A name that is not
# handed over never reaches the child, so it is not counted.
# ---------------------------------------------------------------------------

BEDROCK = "CLAUDE_CODE_USE_BEDROCK"
VERTEX = "CLAUDE_CODE_USE_VERTEX"
FOUNDRY = "CLAUDE_CODE_USE_FOUNDRY"
OAUTH = "CLAUDE_CODE_OAUTH_TOKEN"
API_KEY = "ANTHROPIC_API_KEY"
#: Fake values of the secrets of a login; none of them may be seen in any file or message.
OAUTH_VALUE = "oauth-" + "do-not-leak-1"
KEY_VALUE = "key-" + "do-not-leak-2"
CLOUD_VALUE = "cloud-" + "do-not-leak-3"


def _everything(world: World, extra: str = "") -> list[str]:
    texts = [p.read_text(encoding="utf-8") for p in world.tmp.rglob("*") if p.is_file()]
    texts += [i.body for i in world.gh.issues.values()]
    return [*texts, extra]


def _scheduled_with(
    world: World, environ: Mapping[str, str], *passed: str, run_out: str = "out-login"
) -> int:
    argv = [
        "run-scheduled",
        "--state-dir",
        str(world.state_dir),
        "--out-dir",
        str(world.tmp / run_out),
    ]
    for name in passed:
        argv += ["--pass-env", name]
    return main(
        argv,
        registry=world.reg,
        components=components(world.claude),
        api=world.gh,
        notifiers=[],
        environ=environ,
    )


def _manual_with(world: World, environ: Mapping[str, str], *passed: str) -> int:
    argv = [
        "run-manual",
        "--product",
        "nginx",
        "--version",
        "1.2.5",
        "--out-dir",
        str(world.tmp / "out-login-manual"),
    ]
    for name in passed:
        argv += ["--pass-env", name]
    return main(
        argv,
        registry=world.reg,
        components=components(world.claude),
        api=world.gh,
        notifiers=[],
        environ=environ,
    )


def _world_with_an_event(tmp_path: Path) -> World:
    world = World(tmp_path)
    assert world.scheduled() == EXIT_OK  # the first run only records what is published
    world.serve(nginx_new=True)
    return world


def test_the_cloud_variables_are_the_three_that_rank_first() -> None:
    assert set(CLOUD_ROUTES) == {BEDROCK, VERTEX, FOUNDRY}


def test_login_problem_counts_a_handed_over_cloud_variable_as_one_way() -> None:
    assert login_problem({BEDROCK: "1"}, [BEDROCK]) is None
    assert login_problem({BEDROCK: "1"}) == NO_LOGIN  # not handed over: not counted
    assert login_problem({BEDROCK: "1", OAUTH: "t"}, [BEDROCK]) is not None
    assert login_problem({BEDROCK: "1", OAUTH: "t"}) is None  # not handed over: OAuth alone
    assert login_problem({OAUTH: "t"}, [BEDROCK]) is None  # handed over, but not set
    # all three cloud variables together are still one way
    both = {BEDROCK: "1", VERTEX: "1", FOUNDRY: "1"}
    assert login_problem(both, [BEDROCK, VERTEX, FOUNDRY]) is None
    # the other names that are handed over (a region, a proxy) are not ways to log in
    assert login_problem({"AWS_REGION": "x"}, ["AWS_REGION"]) == NO_LOGIN


def test_login_problem_ignores_a_cloud_variable_with_an_empty_value() -> None:
    """The env-vars page: an empty value is treated as unset for provider selection."""
    assert login_problem({BEDROCK: "", OAUTH: "t"}, [BEDROCK]) is None
    assert login_problem({BEDROCK: ""}, [BEDROCK]) == NO_LOGIN


def test_login_problem_counts_any_other_value_as_set() -> None:
    """The pages do not say that ``0`` or ``false`` switch the variable off; counting it fails on
    the side of telling someone."""
    assert login_problem({BEDROCK: "0", OAUTH: "t"}, [BEDROCK]) is not None


def test_login_problem_names_the_cloud_variable_and_never_a_value() -> None:
    environ = {OAUTH: OAUTH_VALUE, FOUNDRY: CLOUD_VALUE, "AWS_REGION": "x"}
    text = login_problem(environ, [FOUNDRY, "AWS_REGION"])
    assert text is not None
    assert OAUTH in text and FOUNDRY in text
    assert "AWS_REGION" not in text and BEDROCK not in text
    assert OAUTH_VALUE not in text and CLOUD_VALUE not in text


def test_oauth_and_a_handed_over_bedrock_stop_the_scheduled_run_before_the_skill(
    tmp_path: Path,
) -> None:
    """The way the subscription token would be left for a billing route of the cloud, unnoticed."""
    world = _world_with_an_event(tmp_path)
    environ = {OAUTH: OAUTH_VALUE, BEDROCK: CLOUD_VALUE}
    assert _scheduled_with(world, environ, BEDROCK) == EXIT_FAILED
    assert world.claude.calls == []
    assert world.recorded_releases(Product.NGINX) == {"1.2.4"}  # the event comes again
    auth = next(i for i in world.failures().items if i.kind == "auth")
    assert OAUTH in auth.reason and BEDROCK in auth.reason
    assert not any(v in text for text in _everything(world) for v in environ.values())

    # with the cloud variable left out of the option, the child never gets it: OAuth alone is one
    # way, and the call goes through
    assert _scheduled_with(world, environ, run_out="out-login-2") == EXIT_OK
    assert len(world.claude.calls) == 1
    assert world.failures().items == ()


def test_bedrock_alone_handed_over_is_a_login_and_the_skill_is_called(tmp_path: Path) -> None:
    """Without the cloud variables counted, a run for Bedrock could not start at all."""
    world = _world_with_an_event(tmp_path)
    assert _scheduled_with(world, {BEDROCK: "1"}, BEDROCK) == EXIT_OK
    (call,) = world.claude.calls
    assert call["config"].pass_env_names == (BEDROCK,)
    assert world.failures().items == ()
    assert world.recorded_releases(Product.NGINX) == {"1.2.4", "1.2.5"}


def test_bedrock_that_is_not_handed_over_is_not_a_login(tmp_path: Path) -> None:
    world = _world_with_an_event(tmp_path)
    assert _scheduled_with(world, {BEDROCK: "1"}) == EXIT_FAILED  # nothing the child could use
    assert world.claude.calls == []
    auth = next(i for i in world.failures().items if i.kind == "auth")
    assert "no login secret" in auth.reason


def test_a_cloud_variable_with_an_empty_value_is_not_a_login(tmp_path: Path) -> None:
    world = _world_with_an_event(tmp_path)
    assert _scheduled_with(world, {BEDROCK: ""}, BEDROCK) == EXIT_FAILED
    assert world.claude.calls == []
    assert _scheduled_with(world, {OAUTH: "t", BEDROCK: ""}, BEDROCK, run_out="out-login-2") == (
        EXIT_OK
    )
    assert len(world.claude.calls) == 1


def test_bedrock_with_its_region_runs_the_skill_with_both_names_handed_over(
    tmp_path: Path,
) -> None:
    """The use the option is for: the variable that selects the provider and the one it needs."""
    world = _world_with_an_event(tmp_path)
    environ = {BEDROCK: "1", "AWS_REGION": "x-region-1"}
    assert _scheduled_with(world, environ, BEDROCK, "AWS_REGION") == EXIT_OK
    (call,) = world.claude.calls
    assert call["config"].pass_env_names == (BEDROCK, "AWS_REGION")


def test_two_cloud_variables_together_are_one_way_but_with_an_api_key_they_are_two(
    tmp_path: Path,
) -> None:
    world = _world_with_an_event(tmp_path)
    cloud = {BEDROCK: "1", VERTEX: "1"}
    assert _scheduled_with(world, cloud, BEDROCK, VERTEX) == EXIT_OK
    assert len(world.claude.calls) == 1

    world = _world_with_an_event(tmp_path / "second")
    mixed = {FOUNDRY: "1", API_KEY: KEY_VALUE}
    assert _scheduled_with(world, mixed, FOUNDRY) == EXIT_FAILED
    assert world.claude.calls == []
    auth = next(i for i in world.failures().items if i.kind == "auth")
    assert FOUNDRY in auth.reason and API_KEY in auth.reason
    assert not any(KEY_VALUE in text for text in _everything(world))


def test_oauth_and_a_handed_over_bedrock_stop_the_manual_run_before_the_skill(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    world = World(tmp_path)
    world.serve(nginx_new=True)
    environ = {OAUTH: OAUTH_VALUE, BEDROCK: CLOUD_VALUE}
    assert _manual_with(world, environ, BEDROCK) == EXIT_FAILED
    assert world.claude.calls == []
    err = capsys.readouterr().err
    assert OAUTH in err and BEDROCK in err and "Claude was not called" in err
    assert OAUTH_VALUE not in err and CLOUD_VALUE not in err
    assert not any(v in text for text in _everything(world) for v in environ.values())


def test_bedrock_alone_handed_over_lets_the_manual_run_call_the_skill(tmp_path: Path) -> None:
    world = World(tmp_path)
    world.serve(nginx_new=True)
    assert _manual_with(world, {BEDROCK: "1"}, BEDROCK) == EXIT_OK
    (call,) = world.claude.calls
    assert call["config"].pass_env_names == (BEDROCK,)


def test_the_manual_run_does_not_count_a_cloud_variable_that_is_not_handed_over(
    tmp_path: Path,
) -> None:
    world = World(tmp_path)
    world.serve(nginx_new=True)
    assert _manual_with(world, {OAUTH: "t", BEDROCK: "1"}) == EXIT_OK
    assert len(world.claude.calls) == 1
