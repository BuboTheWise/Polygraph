"""Custom pytest configuration for Polygraph tests."""

import sys
from pathlib import Path

# Make the suite invocation-independent: scripts/spec_report.py does a plain
# `import run_polygraph` (deferred), which only resolves when scripts/ is on
# sys.path. Prepend scripts/ (repo-root-relative) so `python -m pytest` works
# from any cwd — no PYTHONPATH required. Test-only change; no pipeline edits.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import pytest


def pytest_configure(config):
    # Register custom markers
    config.addinivalue_line(
        "markers", "integration: marks integration tests that require special setup"
    )
