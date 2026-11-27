"""Smoke tests for the project skeleton."""

import pydantic

import advisory_runbook


def test_package_is_importable() -> None:
    assert advisory_runbook.__name__ == "advisory_runbook"


def test_pydantic_is_v2() -> None:
    assert pydantic.VERSION.startswith("2.")
