"""The tools package is importable from the tests."""

import importlib


def test_tools_package_imports() -> None:
    module = importlib.import_module("tools")
    assert module.__doc__
