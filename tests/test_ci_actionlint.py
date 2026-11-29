"""The actionlint step of ``ci.yml``: a fixed version, an archive checked against a fixed SHA-256
before anything is unpacked, and nothing piped to a shell.

The install script of the step is run for real, offline: ``curl`` is replaced by a stand-in that
hands over an archive made by the test.
"""

from __future__ import annotations

import hashlib
import io
import re
import stat
import tarfile
from pathlib import Path

import pytest

from tests.test_workflows import bash, code_lines, load, step_by

INSTALL = "Install actionlint (pinned and verified)"
RUN = "actionlint"
FAKE_VERSION_LINE = "fake actionlint 9.9.9"


def _step(name: str) -> dict[str, object]:
    return step_by(load("ci"), name=name)


def _script() -> str:
    script = _step(INSTALL)["run"]
    assert isinstance(script, str)
    return script


def _env() -> dict[str, str]:
    env = _step(INSTALL)["env"]
    assert isinstance(env, dict)
    return {k: str(v) for k, v in env.items()}


def _archive(body: str) -> bytes:
    """A ``.tar.gz`` with one executable file ``actionlint`` (a small shell script)."""
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as tar:
        data = body.encode()
        info = tarfile.TarInfo("actionlint")
        info.size = len(data)
        info.mode = 0o755
        tar.addfile(info, io.BytesIO(data))
        other = tarfile.TarInfo("README.md")
        text = b"not wanted"
        other.size = len(text)
        tar.addfile(other, io.BytesIO(text))
    return buffer.getvalue()


def _shims(tmp_path: Path, archive: bytes) -> Path:
    """A ``curl`` that writes ``archive`` to the ``--output`` path and records its arguments."""
    shims = tmp_path / "shims"
    shims.mkdir()
    (shims / "payload").write_bytes(archive)
    curl = shims / "curl"
    curl.write_text(
        "#!/bin/bash\n"
        'echo "$@" >> "$(dirname "$0")/curl.log"\n'
        "while [ $# -gt 0 ]; do\n"
        '  if [ "$1" = --output ]; then out="$2"; fi\n'
        "  shift\n"
        "done\n"
        'cp "$(dirname "$0")/payload" "$out"\n',
        encoding="utf-8",
    )
    curl.chmod(curl.stat().st_mode | stat.S_IXUSR)
    return shims


def _run(tmp_path: Path, archive: bytes, sha: str) -> tuple[int, str, Path, Path]:
    runner_temp = tmp_path / "runner"
    runner_temp.mkdir()
    shims = _shims(tmp_path, archive)
    env = {**_env(), "ACTIONLINT_SHA256": sha, "RUNNER_TEMP": str(runner_temp)}
    done = bash(_script(), env, tmp_path, shims=shims)
    return done.returncode, done.stdout + done.stderr, runner_temp, shims


# ---------------------------------------------------------------------------
# what the file says
# ---------------------------------------------------------------------------


def test_the_version_and_the_checksum_are_written_in_the_step() -> None:
    env = _env()
    assert re.fullmatch(r"\d+\.\d+\.\d+", env["ACTIONLINT_VERSION"])
    assert re.fullmatch(r"[0-9a-f]{64}", env["ACTIONLINT_SHA256"])


def test_the_archive_comes_from_the_official_release_of_that_version() -> None:
    script = _script()
    assert "https://github.com/rhysd/actionlint/releases/download/v${ACTIONLINT_VERSION}/" in script
    assert "actionlint_${ACTIONLINT_VERSION}_linux_amd64.tar.gz" in script
    assert "--proto '=https'" in script


def test_the_checksum_is_checked_before_the_archive_is_unpacked() -> None:
    lines = code_lines(_script())
    assert lines[0] == "set -euo pipefail"
    check = next(i for i, ln in enumerate(lines) if "sha256sum --check --strict" in ln)
    unpack = next(i for i, ln in enumerate(lines) if ln.startswith("tar "))
    download = next(i for i, ln in enumerate(lines) if ln.startswith("curl "))
    assert download < check < unpack
    # the first run of the program is after the check too
    first_run = next(i for i, ln in enumerate(lines) if 'actionlint" -version' in ln)
    assert unpack < first_run


def test_nothing_is_piped_to_a_shell_and_the_download_script_is_not_used() -> None:
    script = _script()
    assert "download-actionlint" not in script
    for line in code_lines(script):
        assert not re.search(r"\|\s*(sudo\s+)?(ba|z|k|da|a)?sh\b", line), line
        assert not re.search(r"\b(ba|z|k|da|a)?sh\s+<\(", line), line


def test_the_steps_run_for_one_python_version_only_and_ci_keeps_its_one_checkout() -> None:
    assert _step(INSTALL)["if"] == "matrix.python-version == '3.12'"
    assert _step(RUN)["if"] == "matrix.python-version == '3.12'"
    assert "${{" not in str(_step(RUN)["run"])
    steps = load("ci")["jobs"]["check"]["steps"]
    assert sum(str(s.get("uses", "")).startswith("actions/checkout@") for s in steps) == 1


def test_the_install_comes_after_the_python_checks() -> None:
    names = [s.get("name") for s in load("ci")["jobs"]["check"]["steps"]]
    assert names.index("pytest") < names.index(INSTALL) < names.index(RUN)


# ---------------------------------------------------------------------------
# the script, run offline
# ---------------------------------------------------------------------------


def test_an_archive_with_the_pinned_checksum_is_installed_and_run(tmp_path: Path) -> None:
    archive = _archive(f"#!/bin/sh\necho '{FAKE_VERSION_LINE}'\n")
    code, output, runner_temp, shims = _run(tmp_path, archive, hashlib.sha256(archive).hexdigest())
    assert code == 0, output
    assert FAKE_VERSION_LINE in output
    assert (runner_temp / "actionlint-bin" / "actionlint").exists()
    assert not (runner_temp / "actionlint-bin" / "README.md").exists()  # only the program
    logged = (shims / "curl.log").read_text(encoding="utf-8")
    assert "releases/download/v" in logged and "--fail" in logged


def test_an_archive_that_does_not_match_the_checksum_is_not_unpacked_or_run(
    tmp_path: Path,
) -> None:
    marker = tmp_path / "ran"
    archive = _archive(f"#!/bin/sh\ntouch '{marker}'\n")
    wrong = hashlib.sha256(archive + b"changed").hexdigest()
    code, output, runner_temp, _ = _run(tmp_path, archive, wrong)
    assert code != 0
    assert "FAILED" in output or "did NOT match" in output or "WARNING" in output
    assert not (runner_temp / "actionlint-bin").exists()
    assert not marker.exists()


def test_a_failed_download_stops_the_script_before_anything_is_checked(tmp_path: Path) -> None:
    runner_temp = tmp_path / "runner"
    runner_temp.mkdir()
    shims = tmp_path / "shims"
    shims.mkdir()
    curl = shims / "curl"
    curl.write_text("#!/bin/bash\nexit 22\n", encoding="utf-8")
    curl.chmod(curl.stat().st_mode | stat.S_IXUSR)
    env = {**_env(), "RUNNER_TEMP": str(runner_temp)}
    done = bash(_script(), env, tmp_path, shims=shims)
    assert done.returncode == 22
    assert not (runner_temp / "actionlint-bin").exists()


@pytest.mark.parametrize("name", [INSTALL, RUN])
def test_each_step_has_a_name_the_log_can_be_read_by(name: str) -> None:
    assert _step(name)
