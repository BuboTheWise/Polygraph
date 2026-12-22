#!/usr/bin/env python3
"""Scorecard contribution toggle — config-key resolver (spec v0.4 §10.4, GitHub #26).

Pure resolver for the ``scorecards.contribute`` key of the *resolved* battery
config. It maps that one key to a boolean decision and does nothing else: no
file writes, no network, and no reading of repository state, branch name, or
environment variables. Its only input is the in-memory config mapping the
caller has already loaded.

Control hierarchy (highest wins), composed by the caller:

  1. CLI flag              ``--contribute-scorecard`` / ``--no-contribute-scorecard``
  2. ``POLYGRAPH_CONTRIBUTE_SCORECARD``
  3. ``scorecards.contribute``   <-- this resolver owns tier 3 only
  4. Overall default: on

Tier-local semantics for this resolver (spec §10.4 rule 3):

  * key absent (no ``scorecards`` section, or no ``contribute`` key) -> ``False``
    (its "not set" default)
  * ``contribute: true``  -> ``True``
  * ``contribute: false`` -> ``False``
  * present value that is not a boolean -> usage error: raise
    :class:`ContributeConfigError`, which the caller maps to "emit on stderr,
    exit 2, do not start the battery"

The resolver deliberately does not implement tiers 1, 2, or 4 — it returns a
tier-local decision so the caller can distinguish "explicitly false" from
"not set" and compose the full precedence without inferring enablement from
anything but the config key itself.
"""
from __future__ import annotations

from typing import Any

_CONFIG_SECTION = "scorecards"
_CONFIG_KEY = "contribute"

# Sentinel distinguishing "key not set" from an explicit value (including an
# explicit ``None``, which is a present non-boolean -> usage error).
_UNSET = object()


class ContributeConfigError(ValueError):
    """``scorecards.contribute`` is present but not a boolean (usage error)."""

    def __init__(self, value: Any) -> None:
        super().__init__(
            "scorecards.contribute must be a boolean (true/false), got %r" % (value,)
        )
        self.value = value


def _contribute_value(config: Any) -> Any:
    """Return the raw ``scorecards.contribute`` value, or ``_UNSET`` if not set.

    A missing ``scorecards`` section, a section that is not a mapping, or a
    missing ``contribute`` key all mean "not set" (spec §10.4 rule 3) and yield
    ``_UNSET``. A present key yields its raw value so the caller can validate
    it (a present non-boolean is a usage error).
    """
    if not isinstance(config, dict):
        return _UNSET
    section = config.get(_CONFIG_SECTION)
    if not isinstance(section, dict):
        return _UNSET
    if _CONFIG_KEY not in section:
        return _UNSET
    return section[_CONFIG_KEY]


def resolve_contribute(config: Any) -> bool:
    """Resolve the contribution toggle from the resolved battery config.

    Returns:
        ``True``  -- only when ``scorecards.contribute`` is explicitly ``true``.
        ``False`` -- when the key is not set (default) or explicitly ``false``.

    Raises:
        ContributeConfigError: when ``scorecards.contribute`` is present but
            not a boolean (spec §10.4 usage error).

    The resolver reads only the ``config`` mapping passed in. It never reads
    repository state, branch name, or environment variables, and it never
    writes files or contacts a remote.
    """
    value = _contribute_value(config)
    if value is _UNSET:
        return False
    if isinstance(value, bool):
        return value
    raise ContributeConfigError(value)


__all__ = ["ContributeConfigError", "resolve_contribute"]
