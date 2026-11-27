"""The pytest fixture of the fake GitHub API.

Import it in a test module (pytest finds a fixture by the name it has in the module)::

    from tests.fake_github.fixtures import fake_github  # noqa: F401

    def test_something(fake_github: FakeGitHub) -> None:   # noqa: F811
        ...

or, in a conftest, ``pytest_plugins = ["tests.fake_github.fixtures"]``.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from tests.fake_github.server import FakeGitHub

__all__ = ["fake_github"]


@pytest.fixture
def fake_github() -> Iterator[FakeGitHub]:
    """A running fake for ``example/repo`` that accepts the token ``"test-token"``."""
    with FakeGitHub() as server:
        yield server
