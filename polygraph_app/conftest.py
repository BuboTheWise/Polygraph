"""Conftest for polygraph_app tests."""

import pytest


def pytest_collection_modifyitems(config, items):
    """Skip streaming mock tests unless explicitly opted in via -m run_streaming.

    The `run_streaming` marker is registered in pytest.ini. With a bare run
    (no -m) these mock-only tests are skipped; with `-m run_streaming` they
    run for real.
    """
    markexpr = config.option.markexpr or ""
    if "run_streaming" in markexpr:
        return  # opted in via -m; let pytest's marker selection decide
    for item in items:
        if "run_streaming" in item.keywords:
            item.add_marker(pytest.mark.skip(
                reason="mock streaming tests — opt in with: pytest -m run_streaming"))
