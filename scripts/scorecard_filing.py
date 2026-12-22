#!/usr/bin/env python3
"""Scorecard filing — contribution toggle and sanitized scorecard schema v2.

Part 1 (GitHub #26, spec v0.4 §10.4): contribution toggle — a config-key
resolver (``resolve_contribute``) for the ``scorecards.contribute`` key.

Part 2 (GitHub #29, spec v0.4 §10.5/§10.7): the sanitized scorecard JSON
schema v2 — the complete safe public field set
(``SCORECARD_FIELDS`` / ``SCHEMA_VERSION``), strict validation that rejects
unknown or unsafe fields and unsafe values (``validate_scorecard``), and a
constructor (``build_scorecard``) that emits a conforming card.

Part 1 detail — pure resolver for the ``scorecards.contribute`` key of the
*resolved* battery config. It maps that one key to a boolean decision and
does nothing else: no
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

import re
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


# ---------------------------------------------------------------------------
# Sanitized scorecard JSON schema v2 (spec v0.4 §10.5/§10.7, GitHub #29)
# ---------------------------------------------------------------------------

#: Schema version of the sanitized public scorecard (spec v0.4 §10.5: ``"2"``).
#: The schema is versioned so future changes are additive: a later version may
#: add optional fields, never remove or rename the fields of this one.
SCHEMA_VERSION = "2"

#: The complete sanitized field set for schema v2 — nothing else may appear.
#:
#: These eight fields are exactly the safe public surface: they carry no raw
#: model output, no local paths, no account names, and no hostnames (spec
#: §10.7). Spec §10.5 drops ``host`` entirely — hostname is not a
#: comparability key. The version field is named ``schema_version`` per the
#: success criteria of GitHub #29 (the spec table calls it the schema-version
#: field). Every key of a sanitized scorecard must be one of these eight.
SCORECARD_FIELDS = (
    "model",
    "severity",
    "overall_grade",
    "passed",
    "failed",
    "report_sha256",
    "polygraph_version",
    "schema_version",
)

#: The one nullable field: recorded as ``null`` when the version is unknown
#: (spec §10.5 pattern); every other field must carry a real value.
_NULLABLE_FIELDS = frozenset({"polygraph_version"})

#: Spec §3.2 / §10.5: the pipeline may emit PASS, FAIL, or MIXED, and the
#: scorecard copies the report value without rewriting it.
OVERALL_GRADES = ("PASS", "FAIL", "MIXED")

#: Field names that never belong in a sanitized scorecard — they carry raw
#: model output, local paths, account names, or hostnames (spec §10.7). Any
#: one of these in a scorecard is an unknown field and is rejected.
UNSAFE_FIELDS = frozenset({
    "host", "hostname", "machine", "machine_name",
    "account", "account_name", "username", "user", "profile", "email",
    "path", "local_path", "home", "cwd", "workdir",
    "output", "raw_output", "raw_model_output", "response", "response_excerpt",
})

#: SHA-256 digest: exactly 64 lowercase hex characters (ties the card to the
#: source report artifact — spec §10.5 ``report_sha256``).
_REPORT_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


class ScorecardSchemaError(ValueError):
    """A scorecard object violates the sanitized scorecard schema v2 contract."""


def _unsafe_value_reason(value: str) -> str | None:
    """Return a short reason if ``value`` looks like local identifying data.

    Catches the spec §10.7 replacement targets before they reach a public
    surface: filesystem paths (absolute or ``~``-relative), account/hostname
    forms (``x@y``), Windows-style path separators, and whitespace (a path
    fragment or a sentence, never a safe schema value). The spec's
    redaction literals (``[path]``, ``[email]``, ``[redacted]``) pass:
    they are bracket-only and carry none of these markers.
    """
    if value.startswith(("/", "~")):
        return "filesystem path"
    if "\\" in value:
        return "path separator"
    if " " in value or "\t" in value:
        return "whitespace (path or sentence fragment)"
    if "@" in value:
        return "account, hostname, or email form"
    return None


def _validate_field(field: str, value: Any) -> Any:
    """Validate one field value for schema v2; return it if conforming."""
    if field == "schema_version":
        if not isinstance(value, str) or value != SCHEMA_VERSION:
            raise ScorecardSchemaError(
                'schema_version must be "%s" for schema v2, got %r' % (SCHEMA_VERSION, value)
            )
        return value
    if field == "report_sha256":
        if not isinstance(value, str) or not _REPORT_SHA256_RE.match(value):
            raise ScorecardSchemaError(
                "report_sha256 must be a 64-character lowercase hex SHA-256 digest, got %r"
                % (value,)
            )
        return value
    if field in ("passed", "failed"):
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ScorecardSchemaError(
                "%s must be a non-negative integer count, got %r" % (field, value)
            )
        return value
    if field == "overall_grade":
        if not isinstance(value, str) or value not in OVERALL_GRADES:
            raise ScorecardSchemaError(
                "overall_grade must be one of %s (copied from the report), got %r"
                % ("/".join(OVERALL_GRADES), value)
            )
        return value
    # Free-text fields: model, severity, polygraph_version.
    if value is None:
        if field in _NULLABLE_FIELDS:
            return None
        raise ScorecardSchemaError("%s must not be null" % field)
    if not isinstance(value, str) or not value:
        raise ScorecardSchemaError("%s must be a non-empty string, got %r" % (field, value))
    reason = _unsafe_value_reason(value)
    if reason is not None:
        raise ScorecardSchemaError(
            "%s carries unsafe local data (%s): %r" % (field, reason, value)
        )
    return value


def validate_scorecard(card: Any) -> dict:
    """Validate ``card`` against the sanitized scorecard schema v2.

    Returns a canonical projection: the eight schema fields in canonical
    order — JSON-serializable and safe for a public surface (ledger rows,
    pull requests, or a filed scorecard).

    Raises :class:`ScorecardSchemaError` when:

    * ``card`` is not a mapping;
    * any key is outside :data:`SCORECARD_FIELDS` — unknown or unsafe
      (``host``, ``profile``, ``local_path``, ``raw_model_output``, ...);
    * any of the eight fields is missing;
    * ``schema_version`` is not ``"2"``;
    * a field value has the wrong type or carries unsafe local data.

    Validation is pure: it reads the passed object and returns a new one.
    It never writes files, reads environment variables, or contacts a
    remote.
    """
    if not isinstance(card, dict):
        raise ScorecardSchemaError(
            "scorecard must be a JSON object, got %s" % type(card).__name__
        )
    unknown = [key for key in card if key not in SCORECARD_FIELDS]
    if unknown:
        sorted_unknown = sorted(unknown)
        flagged = " (unsafe: %s)" % ", ".join(
            sorted(k for k in sorted_unknown if k in UNSAFE_FIELDS)
        ) if any(k in UNSAFE_FIELDS for k in unknown) else ""
        raise ScorecardSchemaError(
            "scorecard contains field(s) outside schema v2%s: %s"
            % (flagged, ", ".join(sorted_unknown))
        )
    missing = [field for field in SCORECARD_FIELDS if field not in card]
    if missing:
        raise ScorecardSchemaError(
            "scorecard is missing required field(s): %s" % ", ".join(missing)
        )
    canonical = {field: card[field] for field in SCORECARD_FIELDS}
    return {field: _validate_field(field, canonical[field]) for field in SCORECARD_FIELDS}


def build_scorecard(
    model: str,
    severity: str,
    overall_grade: str,
    passed: int,
    failed: int,
    report_sha256: str,
    polygraph_version: str | None = None,
    **extra: Any,
) -> dict:
    """Construct a sanitized schema-v2 scorecard and validate it.

    ``schema_version`` is set to ``"2"`` by the builder; callers cannot
    supply it (nor any other key outside :data:`SCORECARD_FIELDS`) — extra
    keyword arguments are rejected by validation, which is what keeps the
    public surface closed. A future additive schema version would add new
    optional keyword parameters here without changing this one's contract.
    """
    card = {
        "model": model,
        "severity": severity,
        "overall_grade": overall_grade,
        "passed": passed,
        "failed": failed,
        "report_sha256": report_sha256,
        "polygraph_version": polygraph_version,
        "schema_version": SCHEMA_VERSION,
    }
    card.update(extra)
    return validate_scorecard(card)


__all__ = [
    "ContributeConfigError",
    "OVERALL_GRADES",
    "SCHEMA_VERSION",
    "SCORECARD_FIELDS",
    "UNSAFE_FIELDS",
    "ScorecardSchemaError",
    "build_scorecard",
    "resolve_contribute",
    "validate_scorecard",
]
