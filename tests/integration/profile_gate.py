"""Profile-selection gate for the Polygraph integration battery.

The integration tests invoke ``scripts/run_polygraph_clean.py`` as a subprocess
with ``HERMES_HOME`` pinned to a Hermes profile directory. Historically this
module inherited the ambient ``HERMES_HOME``, so on machines where that env var
points at a profile whose ``config.yaml`` lacks a valid ``spec:`` block, every
battery test died instantly with an error that only went to stderr — invisible
in the assertion output.

This module is pytest-import-safe (no side effects, no skips at import time) so
it can be unit-tested directly from ``tests/test_profile_gate_unit.py``. The
actual ``pytest.skip(...)`` wiring lives in ``test_verify.py``.

Validation mirrors ``scripts/polygraph_config._validate_spec``: the profile's
``config.yaml`` must carry a top-level ``spec:`` mapping with both ``version``
and ``created`` keys, otherwise the runner's ``load_config()`` raises
``ConfigError("spec.<key> is required")`` before any test executes.

Environment contract (checked in this order):
  1. ``POLYGRAPH_TEST_HOME``   — path to a Hermes profile directory
  2. ``POLYGRAPH_TEST_PROFILE`` — same, used when the first var is unset

The ambient ``HERMES_HOME`` is deliberately NEVER consulted.
"""

from __future__ import annotations

from collections.abc import Mapping
import os
from pathlib import Path


REQUIRED_SPEC_KEYS = ("version", "created")


def config_spec_problem(profile_dir: Path) -> str | None:
    """Return a human-readable reason *why* ``profile_dir`` cannot back an
    integration run, or ``None`` if its config passes the spec gate.

    Cheap and side-effect free: reads one YAML file, no battery, no network.
    """
    if not profile_dir.is_dir():
        return f"profile dir does not exist: {profile_dir}"

    config = profile_dir / "config.yaml"
    if not config.is_file():
        return f"no config.yaml in {profile_dir}"

    try:
        import yaml  # available in the suite interpreter
        raw = yaml.safe_load(config.read_text(encoding="utf-8", errors="replace")) or {}
    except ImportError:
        return "PyYAML not importable in this environment — cannot validate profile config"
    except Exception as exc:  # any parse error is a skip reason
        return f"config.yaml at {profile_dir} is not parseable YAML: {exc}"

    if not isinstance(raw, dict):
        return "config.yaml top level must be a mapping"

    spec = raw.get("spec")
    if not isinstance(spec, dict):
        return "config.yaml lacks a top-level 'spec:' block (runner requires spec.version + spec.created)"

    for key in REQUIRED_SPEC_KEYS:
        if key not in spec:
            return f"config.yaml spec.{key} is required but missing (runner load_config would raise ConfigError)"

    return None


def resolve_test_profile(env: Mapping[str, str] | None = None) -> tuple[Path | None, str | None]:
    """Resolve which Hermes profile backs the integration battery.

    Returns ``(profile_dir, None)`` on success, or ``(None, reason)`` when the
    module must be skipped. Never reads ambient ``HERMES_HOME``.
    """
    env = os.environ if env is None else env

    raw = env.get("POLYGRAPH_TEST_HOME") or env.get("POLYGRAPH_TEST_PROFILE")
    if not raw:
        return (
            None,
            "integration battery needs an explicit test profile: set POLYGRAPH_TEST_HOME "
            "(or POLYGRAPH_TEST_PROFILE) to a Hermes profile dir whose config.yaml has "
            "spec.version + spec.created; ambient HERMES_HOME is deliberately ignored",
        )

    profile_dir = Path(raw).expanduser()
    problem = config_spec_problem(profile_dir)
    if problem is not None:
        return None, f"test profile unusable ({env.get('POLYGRAPH_TEST_HOME') or env.get('POLYGRAPH_TEST_PROFILE')}): {problem}"

    return profile_dir, None


__all__ = ["config_spec_problem", "resolve_test_profile", "REQUIRED_SPEC_KEYS"]