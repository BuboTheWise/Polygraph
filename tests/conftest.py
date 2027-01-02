"""Custom pytest configuration for Polygraph tests."""

import sys
from pathlib import Path

# Make the suite invocation-independent: scripts/spec_report.py does a plain
# `import run_polygraph` (deferred), which only resolves when scripts/ is on
# sys.path. Prepend scripts/ (repo-root-relative) so `python -m pytest` works
# from any cwd — no PYTHONPATH required. Test-only change; no pipeline edits.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import os

import pytest


def live_tests_enabled() -> bool:
    """Live model tests run only with an explicit opt-in and no defaults."""
    return (
        os.environ.get("POLYGRAPH_LIVE") == "1"
        and bool(os.environ.get("POLYGRAPH_LIVE_ENDPOINT", "").strip())
        and bool(os.environ.get("POLYGRAPH_LIVE_MODEL", "").strip())
    )


def pytest_configure(config):
    # Register custom markers
    config.addinivalue_line(
        "markers", "integration: marks integration tests that require special setup"
    )
    config.addinivalue_line(
        "markers",
        "live: marks tests that hit a real model endpoint; skipped unless opted in",
    )


def pytest_collection_modifyitems(config, items):
    if live_tests_enabled():
        return
    skip_live = pytest.mark.skip(
        reason=(
            "live model tests are opt-in: set POLYGRAPH_LIVE=1, "
            "POLYGRAPH_LIVE_ENDPOINT, and POLYGRAPH_LIVE_MODEL"
        )
    )
    for item in items:
        if "live" in item.keywords or "integration" in item.keywords:
            item.add_marker(skip_live)
        # Root-level CLI battery tests hit a real endpoint.
        if item.path.name == "test_cli_integration.py" and item.name != "test_parser_rejects_removed_or_unknown_flags":
            item.add_marker(skip_live)
