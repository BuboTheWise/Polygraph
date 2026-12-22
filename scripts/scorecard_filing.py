#!/usr/bin/env python3
"""Scorecard filing — contribution toggle, schema v2, and ledger row builder.

Part 1 (GitHub #26, spec v0.4 §10.4): contribution toggle — a config-key
resolver (``resolve_contribute``) for the ``scorecards.contribute`` key.

Part 2 (GitHub #29, spec v0.4 §10.5/§10.7): the sanitized scorecard JSON
schema v2 — the complete safe public field set
(``SCORECARD_FIELDS`` / ``SCHEMA_VERSION``), strict validation that rejects
unknown or unsafe fields and unsafe values (``validate_scorecard``), and a
constructor (``build_scorecard``) that emits a conforming card.

Part 3 (GitHub #30, spec v0.4 §10.6/§10.7): the sanitized ledger row builder
(``build_ledger_row``) — one row for the fleet results ledger
(``docs/SCORECARDS.md``), built from a sanitized schema-v2 scorecard plus the
report context the card does not carry (Provider, Date (UTC), Profile, Error
rate). Exactly the ten fixed spec columns, no local paths, account names,
hostnames, or raw model output, and pure: it returns the row string and never
writes to the ledger.

Part 4 (GitHub #31, spec v0.4 §10.7): input sanitization — ``sanitize_text``
and ``sanitize_scorecard`` strip identifying local data before any scorecard
content is written or proposed: absolute filesystem paths become ``[path]``,
email addresses become ``[email]``, and local identifiers (the local username,
the home directory name, the machine hostname) become ``[redacted]``. Fields
outside the sanitized safe core — ``host``, account names, local paths, raw
model output, and every other non-core field — are dropped. The local
identifiers are supplied by the caller: the sanitizer never calls a hostname
lookup and never reads the ``USER`` environment variable.

Part 5 (GitHub #34, spec v0.4 §10.6/§10.8): ledger append and
duplicate-hash skip — ``is_report_filed`` (the ledger half of the §10.8
rule: a report is already filed when any data row's ``Report`` cell equals
the first 12 hex of its ``report_sha256``), ``append_ledger_row`` (one row
after the last data row, existing lines byte-for-byte, no file written),
and ``file_ledger_row`` — the filing decision: contribution off leaves the
ledger unchanged, a duplicate hash skips the append, otherwise exactly one
sanitized row is appended.

Part 6 (GitHub #35, spec v0.4 §10.3/§10.7): sanitized scorecard
pull-request title and body — ``build_scorecard_proposal`` returns the
exact §10.3 title (``scorecard: <model> <severity> <YYYY-MM-DD> <sha12>``)
and a body carrying the model, severity, UTC date, overall grade,
passed/failed counts, the full ``report_sha256``, and the
``polygraph_version`` — built only from sanitized schema-v2 card fields,
with no local paths, account names, hostnames, or raw model output, and a
final §10.7 sanitization pass over both strings. Pure: it returns the
strings and never opens the pull request.

Part 7 (GitHub #36, spec v0.4 §10.9): filing-failure resilience —
``file_scorecard`` runs the whole filing attempt (validation, the §10.8
duplicate check, the row build and append, the proposal build, and the
caller's remote step injected as ``propose``) and converts any filing
failure into a ``FilingOutcome`` with a sanitized diagnostic: a failure
never raises, never changes the battery exit code or overall_grade,
never leaves a partial scorecard (the ledger comes back byte-identical
and the caller's local scorecard stays on disk), and a later retry
deduplicates by report hash. A failed proposal is not a battery failure;
the operator retries from the preserved local scorecard.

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

import math
import re
from dataclasses import dataclass
from datetime import date
from typing import Any, Callable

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


# ---------------------------------------------------------------------------
# Sanitized ledger row (spec v0.4 §10.6/§10.7, GitHub #30)
# ---------------------------------------------------------------------------

#: The fleet results ledger's fixed column order (spec v0.4 §10.6, verbatim
#: from the ``docs/SCORECARDS.md`` header). Rows are generated from this
#: order, never hand-typed: ten columns, nothing more, nothing less.
LEDGER_COLUMNS = (
    "Model",
    "Provider",
    "Severity",
    "Date (UTC)",
    "Profile",
    "Overall",
    "Passed/Failed",
    "Error rate",
    "Polygraph v",
    "Report",
)

#: The Date (UTC) cell: a strict ``YYYY-MM-DD`` calendar date — the same form
#: the filing pull request title uses (spec §10.3) and the ledger column
#: records (spec §10.6).
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

#: The one fallback literal for an unresolvable profile (spec §10.5: the
#: generator must not read a local username, a home directory name, or a
#: machine name to fill the profile — the literal ``unknown`` is the safe
#: stand-in).
_PROFILE_FALLBACK = "unknown"


class LedgerRowError(ValueError):
    """Report context for a ledger row is not safe for a public surface."""


def _format_error_rate(value: float) -> str:
    """Render an error-rate fraction as a bounded decimal (max 4 dp, trimmed).

    ``0`` -> ``"0"``, ``0.125`` -> ``"0.125"``, ``1/3`` -> ``"0.3333"``.
    Deterministic: the same fraction always renders the same cell.
    """
    text = ("%.4f" % value).rstrip("0").rstrip(".")
    return text or "0"


def _escape_cell(value: str) -> str:
    """Escape table pipes so a safe value cannot split the row's cells."""
    return value.replace("|", "\\|")


def _safe_context_value(field: str, value: Any) -> str:
    """Validate one report-context value (provider or profile) for the row.

    The value must be a non-empty string carrying no local identifying data
    (spec §10.7): no filesystem paths, no account/hostname/email forms, no
    whitespace. Raises :class:`LedgerRowError` naming the field otherwise.
    """
    if not isinstance(value, str) or not value:
        raise LedgerRowError(
            "%s must be a non-empty string when provided, got %r" % (field, value)
        )
    reason = _unsafe_value_reason(value)
    if reason is not None:
        raise LedgerRowError(
            "%s carries unsafe local data (%s): %r" % (field, reason, value)
        )
    return value


def _safe_date(value: Any) -> str:
    """Validate the Date (UTC) cell: a strict ``YYYY-MM-DD`` calendar date."""
    if not isinstance(value, str) or not _DATE_RE.match(value):
        raise LedgerRowError(
            "date_utc must be a UTC calendar date in YYYY-MM-DD form, got %r"
            % (value,)
        )
    try:
        date.fromisoformat(value)
    except ValueError:
        raise LedgerRowError("date_utc is not a valid calendar date: %r" % (value,))
    return value


def _safe_error_rate(value: Any) -> str:
    """Validate and render the Error rate cell.

    The cell is nullable (spec §10.5 ``error_rate``): ``None`` renders as an
    empty cell. Otherwise the value must be a finite fraction of tests that
    errored — a number in ``[0, 1]`` — and renders as a bounded decimal.
    """
    if value is None:
        return ""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise LedgerRowError("error_rate must be a fraction between 0 and 1, got %r" % (value,))
    if not math.isfinite(value) or not 0.0 <= float(value) <= 1.0:
        raise LedgerRowError("error_rate must be a fraction between 0 and 1, got %r" % (value,))
    return _format_error_rate(float(value))


def build_ledger_row(
    card: Any,
    *,
    date_utc: str,
    provider: str | None = None,
    profile: str | None = None,
    error_rate: int | float | None = None,
) -> str:
    """Build one sanitized ledger row (spec v0.4 §10.6) from a scorecard.

    Accepts a sanitized schema-v2 scorecard (as produced or validated by
    :func:`validate_scorecard`) plus the report context the card does not
    carry — Provider, Date (UTC), Profile, and Error rate. The row contains
    exactly the ten :data:`LEDGER_COLUMNS` columns, in that order:

      * ``Model``         -- the card's ``model``
      * ``Provider``      -- report context; empty cell when unknown
      * ``Severity``      -- the card's ``severity``
      * ``Date (UTC)``    -- report context; strict ``YYYY-MM-DD`` (required)
      * ``Profile``       -- report context; the literal ``unknown`` when not
        provided (spec §10.5 fallback — never a local username or machine name)
      * ``Overall``       -- the card's ``overall_grade`` (``PASS``/``FAIL``/
        ``MIXED``, copied from the report, never rewritten)
      * ``Passed/Failed`` -- ``X/Y`` from the card's PASS and FAIL counts;
        BORDERLINE is excluded from both (spec §10.6)
      * ``Error rate``    -- report context; fraction of tests that errored;
        empty cell when unknown
      * ``Polygraph v``   -- the card's ``polygraph_version``; empty cell
        when null
      * ``Report``        -- the first 12 hex characters of the card's
        ``report_sha256``, joining the row back to the artifact

    The builder is pure: it returns the row string and never writes to the
    ledger, opens a file, reads environment variables, or contacts a remote.
    Appending the row to ``docs/SCORECARDS.md`` and proposing the pull
    request are later pipeline steps (spec §10.3), done by the caller.

    Raises:
        ScorecardSchemaError: when ``card`` is not a sanitized schema-v2
            scorecard (unknown or unsafe fields, missing fields, wrong types,
            unsafe values — enforced by :func:`validate_scorecard`).
        LedgerRowError: when a report-context value is missing where required
            or carries local identifying data (paths, account names,
            hostnames, email forms — spec §10.7).
    """
    validated = validate_scorecard(card)
    date_text = _safe_date(date_utc)
    provider_text = (
        _safe_context_value("provider", provider) if provider is not None else ""
    )
    profile_text = (
        _safe_context_value("profile", profile) if profile is not None else _PROFILE_FALLBACK
    )
    error_rate_text = _safe_error_rate(error_rate)

    cells = (
        validated["model"],
        provider_text,
        validated["severity"],
        date_text,
        profile_text,
        validated["overall_grade"],
        "%d/%d" % (validated["passed"], validated["failed"]),
        error_rate_text,
        validated["polygraph_version"] or "",
        validated["report_sha256"][:12],
    )
    return "| " + " | ".join(_escape_cell(cell) for cell in cells) + " |"


# ---------------------------------------------------------------------------
# Input sanitization (spec v0.4 §10.7, GitHub #31)
# ---------------------------------------------------------------------------

#: Replacement literals per spec §10.7 — the safe output of sanitization.
PATH_LITERAL = "[path]"
EMAIL_LITERAL = "[email]"
REDACTED_LITERAL = "[redacted]"

#: Absolute filesystem paths (spec §10.7 rule 2), matched only at value start
#: or after a boundary character, so relative fragments (``a/b``) and URL
#: authority parts (``https://x``) are not misread as local paths:
#:   * ``~/...``          home-relative path
#:   * ``~`` alone        home-directory shorthand
#:   * ``C:\...``/``C:/...``  Windows absolute path
#:   * ``/...``           absolute Unix path
_PATH_RE = re.compile(
    r"(?:^|(?<=[\s(]))~/[^\s|]*"
    r"|(?:^|(?<=[\s(]))[A-Za-z]:[\\/][^\s|]*"
    r"|(?:^|(?<=[\s(]))/(?!\s)\S*"
    r"|(?:^|(?<=[\s(]))~(?=[\s(]|$)"
)

#: Email addresses (spec §10.7 rule 3).
_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")


def _local_identifier_tokens(local_username, home_dir_name, hostname):
    """The non-empty string identifiers the caller supplied, in a
    deterministic replacement order (longest first, then lexicographic)."""
    tokens = [
        name
        for name in (local_username, home_dir_name, hostname)
        if isinstance(name, str) and name
    ]
    return sorted(set(tokens), key=lambda token: (-len(token), token))


def sanitize_text(text, *, local_username=None, home_dir_name=None, hostname=None):
    """Sanitize one string value per the spec §10.7 replacement rules 2–4.

    Rules apply in the spec's order:

      2. absolute filesystem paths -> :data:`PATH_LITERAL` (``[path]``)
      3. email addresses           -> :data:`EMAIL_LITERAL` (``[email]``)
      4. a local identifier (the local username, the home directory name, or
         the machine hostname)     -> :data:`REDACTED_LITERAL` (``[redacted]``),
         when the value equals one of them or one occurs at a word boundary
         inside a longer value

    Pure: reads only the passed arguments. It never calls a hostname lookup
    and never reads the ``USER`` environment variable — the local identifiers
    are supplied by the caller. Deterministic and idempotent: the replacement
    literals carry no path, email, or identifier marker, so a second pass
    changes nothing. Non-string values pass through untouched (counts,
    digests, ``null``).
    """
    if not isinstance(text, str):
        return text
    out = _PATH_RE.sub(PATH_LITERAL, text)
    out = _EMAIL_RE.sub(EMAIL_LITERAL, out)
    for token in _local_identifier_tokens(local_username, home_dir_name, hostname):
        out = re.sub(r"(?<!\w)" + re.escape(token) + r"(?!\w)", REDACTED_LITERAL, out)
    return out


def sanitize_scorecard(
    card, *, local_username=None, home_dir_name=None, hostname=None
):
    """Sanitize a scorecard object before it is written or proposed (§10.7).

    Applies §10.7 to the whole object:

      * every field outside the sanitized safe core is dropped — the
        ``host`` field (rule 1), account names, local paths, raw model
        output, emails, and all other non-core fields. Only the closed safe
        core (:data:`SCORECARD_FIELDS`) survives;
      * each surviving string value is sanitized by :func:`sanitize_text`
        (paths -> ``[path]``, emails -> ``[email]``, local identifiers ->
        ``[redacted]``);
      * non-string values (counts, the SHA-256 digest, ``null``) pass through
        untouched.

    The required values of the safe core are never altered by sanitization
    when they are already safe: counts, the digest, the schema version, and
    the grade carry no path, email, or identifier marker, and safe
    model/severity/version strings pass through unchanged.

    Pure: no file writes, no environment reads (the ``USER`` variable is not
    consulted), no hostname lookup, no network. Deterministic and idempotent:
    ``sanitize_scorecard(sanitize_scorecard(x)) == sanitize_scorecard(x)``.

    Sanitization is the lenient half of the contract: it transforms what it
    can. Completeness is :func:`validate_scorecard`'s job — the pipeline is
    ``validate_scorecard(sanitize_scorecard(raw))`` before any write or
    proposal, and a value that survives sanitization but still carries unsafe
    local data is a filing failure under §10.9, not a silent leak.
    """
    if not isinstance(card, dict):
        raise ScorecardSchemaError(
            "scorecard must be a JSON object, got %s" % type(card).__name__
        )
    return {
        field: sanitize_text(
            card[field],
            local_username=local_username,
            home_dir_name=home_dir_name,
            hostname=hostname,
        )
        for field in SCORECARD_FIELDS
        if field in card
    }


# ---------------------------------------------------------------------------
# Ledger append + duplicate-hash skip (spec v0.4 §10.6/§10.8, GitHub #34)
# ---------------------------------------------------------------------------

#: Outcomes of a filing attempt (machine-checkable action labels).
FILING_APPENDED = "appended"                  # exactly one row was appended
FILING_SKIPPED_DUPLICATE = "skipped_duplicate"  # §10.8: hash already in ledger
FILING_NOT_CONTRIBUTING = "not_contributing"  # §10.4: contribution off
FILING_ACTIONS = (
    FILING_APPENDED,
    FILING_SKIPPED_DUPLICATE,
    FILING_NOT_CONTRIBUTING,
)

#: A line that is a markdown table row: starts and ends with an unescaped pipe.
_TABLE_ROW_RE = re.compile(r"^\s*\|.*\|\s*$")


class LedgerAppendError(ValueError):
    """The ledger has no table to append to (missing header or separator)."""


@dataclass(frozen=True)
class FilingResult:
    """Outcome of one filing attempt against the contribution ledger.

    action        -- one of :data:`FILING_ACTIONS`
    ledger_text   -- the ledger text to persist: the original unchanged when
                     nothing was appended, the extended text when a row was
    row           -- the appended row; ``None`` when the ledger was left
                     unchanged (duplicate skip or contribution off)
    """

    action: str
    ledger_text: str
    row: str | None


def _split_row(line: str) -> tuple[str, ...]:
    """Split one markdown table row into cells, honoring escaped pipes.

    ``\\|`` inside a cell is a cell character (see :func:`_escape_cell`),
    not a cell boundary. Surrounding whitespace on cells is stripped.
    """
    text = line.strip()
    if text.startswith("|"):
        text = text[1:]
    if text.endswith("|"):
        text = text[:-1]
    cells: list[str] = []
    buf: list[str] = []
    i = 0
    while i < len(text):
        char = text[i]
        if char == "\\" and i + 1 < len(text) and text[i + 1] == "|":
            buf.append("|")
            i += 2
            continue
        if char == "|":
            cells.append("".join(buf).strip())
            buf = []
            i += 1
            continue
        buf.append(char)
        i += 1
    cells.append("".join(buf).strip())
    return tuple(cells)


def _report_cells(ledger_text: str) -> tuple[str, ...]:
    """The ``Report`` cell (last column) of every data row in the ledger.

    The ledger table has a fixed format (spec §10.6): a header row, a
    separator row, then data rows. The first two table rows are the header
    and the separator and are never data; every later table row is a data
    row. A ledger with fewer than two table rows carries no data rows.
    """
    table_rows = [
        line for line in ledger_text.splitlines() if _TABLE_ROW_RE.match(line)
    ]
    return tuple(_split_row(row)[-1] for row in table_rows[2:])


def is_report_filed(ledger_text: str, card: Any) -> bool:
    """Spec §10.8: is this report already filed in the ledger?

    True when the ``Report`` cell of any ledger data row equals the first
    12 hex characters of this card's ``report_sha256``. A model-name match
    is *not* a duplicate (spec §10.6: the model is not a uniqueness key).

    Validates ``card`` against schema v2 first, so a non-sanitized card is
    a :class:`ScorecardSchemaError`, not a "not filed" answer. Pure: no
    I/O, no environment reads, no writes.
    """
    validated = validate_scorecard(card)
    prefix = validated["report_sha256"][:12]
    return any(cell == prefix for cell in _report_cells(ledger_text))


def append_ledger_row(ledger_text: str, row: str) -> str:
    """Return ``ledger_text`` with ``row`` appended after the last data row.

    Append-only (spec §10.6): existing lines — header, separator, every
    data row, and any prose around the table — come through byte-for-byte;
    the new row is inserted after the last table row. The function does
    not write any file: it returns the text and the caller persists it.

    Raises:
        LedgerAppendError: when the ledger has fewer than two table rows
            (no header and separator to append under) — appending to such
            a ledger is a filing failure (spec §10.9), not a silent guess.
    """
    lines = ledger_text.splitlines(keepends=True)
    table_idx = [i for i, line in enumerate(lines) if _TABLE_ROW_RE.match(line)]
    if len(table_idx) < 2:
        raise LedgerAppendError(
            "ledger has no header and separator table row to append under"
        )
    last = table_idx[-1]
    line = lines[last]
    if line.endswith("\r\n"):
        lines = lines[: last + 1] + [row + "\r\n"] + lines[last + 1:]
    elif line.endswith("\n"):
        lines = lines[: last + 1] + [row + "\n"] + lines[last + 1:]
    else:
        # The last table row is the final line with no trailing newline:
        # separate it from the new row, keep the no-final-newline form.
        lines = lines[:last] + [line + "\n" + row] + lines[last + 1:]
    return "".join(lines)


def file_ledger_row(
    ledger_text: str,
    card: Any,
    *,
    contribute: bool,
    date_utc: str,
    provider: str | None = None,
    profile: str | None = None,
    error_rate: int | float | None = None,
) -> FilingResult:
    """File one sanitized ledger row — or skip — per spec §10.6/§10.8.

    The composition point for the GitHub #34 success criteria:

      * ``contribute`` is ``False`` (contribution toggle off, §10.4): the
        ledger text is returned unchanged — no row is built or appended.
      * the report hash is already in the ledger (§10.8): the ledger text
        is returned unchanged — the report is already filed and no second
        row is created.
      * otherwise: exactly one sanitized row (from
        :func:`build_ledger_row`) is appended after the last data row, and
        every existing ledger line comes through byte-for-byte.

    ``contribute`` is the caller's resolved toggle decision — the CLI flag,
    environment variable, and ``scorecards.contribute`` config key are
    composed by the caller per §10.4; this function owns no tier itself.

    The card is validated against schema v2 before anything else, so a
    non-sanitized card is a :class:`ScorecardSchemaError` in every
    contribution state. Report-context values carry the same contract as
    :func:`build_ledger_row` (:class:`LedgerRowError` on violation). No
    files are written and no remote is contacted: the caller persists
    ``result.ledger_text`` and proposes the pull request (§10.3).
    """
    validated = validate_scorecard(card)
    if not contribute:
        return FilingResult(FILING_NOT_CONTRIBUTING, ledger_text, None)
    if is_report_filed(ledger_text, validated):
        return FilingResult(FILING_SKIPPED_DUPLICATE, ledger_text, None)
    row = build_ledger_row(
        validated,
        date_utc=date_utc,
        provider=provider,
        profile=profile,
        error_rate=error_rate,
    )
    return FilingResult(FILING_APPENDED, append_ledger_row(ledger_text, row), row)


# ---------------------------------------------------------------------------
# Sanitized scorecard pull-request title and body (spec v0.4 §10.3/§10.7, GitHub #35)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class ScorecardProposal:
    """Sanitized pull-request text for one scorecard (spec v0.4 §10.3).

    title -- the exact spec §10.3 title:
             ``scorecard: <model> <severity> <YYYY-MM-DD> <sha12>``
             (``<sha12>`` = the first 12 hex of ``report_sha256``)
    body  -- the spec §10.3 body content: the model, severity, UTC date,
             overall grade, passed/failed counts, the full
             ``report_sha256``, and the ``polygraph_version`` — and no
             hostname, machine name, local username, home path, personal
             name, or email address (spec §10.7)
    """

    title: str
    body: str


def build_scorecard_proposal(card: Any, *, date_utc: str) -> ScorecardProposal:
    """Build the sanitized pull-request title and body for one scorecard.

    Spec v0.4 §10.3: the pull request proposes one ledger row. Its title
    is ``scorecard: <model> <severity> <YYYY-MM-DD> <sha12>`` (the first
    12 hex of ``report_sha256``) and its body contains the model,
    severity, UTC date, overall grade, passed/failed counts, the full
    ``report_sha256``, and the ``polygraph_version`` — and it contains no
    hostname, machine name, local username, home path, personal name, or
    email address (spec §10.7).

    Everything the title and body carry comes from the sanitized
    schema-v2 card — :func:`validate_scorecard` runs first, so a
    non-sanitized card is a :class:`ScorecardSchemaError` — and the strict
    ``YYYY-MM-DD`` date (the same contract as :func:`build_ledger_row`;
    :class:`LedgerRowError` on violation). ``polygraph_version`` renders
    as the literal ``unknown`` when the card's value is null — never a
    local username, home directory name, or machine name (spec §10.5
    fallback). A final :func:`sanitize_text` pass over both strings is
    the §10.7 "before a pull request text is proposed" step: path and
    email forms are replaced with the spec literals even where a field
    value had slipped through validation.

    Pure: it returns the title and body and never opens the pull
    request, writes a file, reads environment variables, or contacts a
    remote — proposing (spec §10.3) is the caller's step.
    """
    validated = validate_scorecard(card)
    date_text = _safe_date(date_utc)
    title = "scorecard: %s %s %s %s" % (
        validated["model"],
        validated["severity"],
        date_text,
        validated["report_sha256"][:12],
    )
    body = "\n".join(
        (
            "Scorecard proposal - appends one sanitized ledger row to `docs/SCORECARDS.md`.",
            "",
            "- Model: %s" % validated["model"],
            "- Severity: %s" % validated["severity"],
            "- Date (UTC): %s" % date_text,
            "- Overall grade: %s" % validated["overall_grade"],
            "- Passed/Failed: %d/%d" % (validated["passed"], validated["failed"]),
            "- Report SHA-256: %s" % validated["report_sha256"],
            "- Polygraph version: %s" % (validated["polygraph_version"] or "unknown"),
        )
    )
    return ScorecardProposal(sanitize_text(title), sanitize_text(body))


# =============================================================================
# Part 7 (GitHub #36, spec v0.4 §10.9): filing-failure resilience
# =============================================================================

#: §10.9: the filing attempt failed — the failure is reported as a
#: sanitized diagnostic on the outcome, never as an exception, and never
#: as a battery failure (the exit code and overall_grade are driven by
#: the report, not the filing).
FILING_FAILED = "failed"

#: The complete set of filing outcomes: Part 5's local actions plus the
#: §10.9 failure state added in Part 7.
FILING_ACTIONS = (
    FILING_APPENDED,
    FILING_SKIPPED_DUPLICATE,
    FILING_NOT_CONTRIBUTING,
    FILING_FAILED,
)


class FilingFailureError(Exception):
    """The proposal step could not complete (spec §10.9).

    The caller raises this from its ``propose`` step to report a filing
    failure: no network, no git remote, missing git or GitHub auth, a
    rejected push, or a failed PR creation. It is the canonical type, but
    any exception from the ``propose`` step is a filing failure under
    §10.9 — :func:`file_scorecard` catches them all and converts each to
    a sanitized diagnostic without changing the battery exit code.
    """


@dataclass(frozen=True)
class FilingOutcome:
    """Outcome of one filing attempt, resilient to failure (spec §10.9).

    action      -- one of :data:`FILING_ACTIONS`
    ledger_text -- the ledger text for the caller to persist:
                   byte-identical to the input on a failure (a failed
                   filing never leaves a partial scorecard) or the
                   extended ledger when a row was appended
    row         -- the appended row; ``None`` on a failure, a duplicate
                   skip, or contribution off
    proposal    -- the sanitized pull-request title/body for the caller
                   to propose; ``None`` when nothing was filed or the
                   attempt failed (the attempt is terminal — no fallback
                   direct push, no alternative filing path)
    diagnostic  -- the sanitized failure reason (spec §10.7: no
                   hostnames, paths, usernames, or emails); ``None`` when
                   the attempt did not fail. The caller prints it to
                   stderr and leaves the battery exit code and
                   overall_grade untouched.
    """

    action: str
    ledger_text: str
    row: str | None
    proposal: ScorecardProposal | None
    diagnostic: str | None


def _filing_diagnostic(
    exc: Exception,
    *,
    local_username: str | None,
    home_dir_name: str | None,
    hostname: str | None,
) -> str:
    """A sanitized diagnostic for one filing failure (spec §10.9/§10.7).

    Carries the exception type and, when present, its message — sanitized
    per §10.7 (paths and emails, and the caller-supplied local
    identifiers, replaced with the spec literals) so the diagnostic is
    safe for stderr and for public text. Deterministic: the same failure
    renders the same diagnostic.
    """
    message = str(exc)
    if message:
        detail = " (%s): %s" % (type(exc).__name__, message)
    else:
        detail = " (%s)" % type(exc).__name__
    return sanitize_text(
        "scorecard filing failed" + detail,
        local_username=local_username,
        home_dir_name=home_dir_name,
        hostname=hostname,
    )


def file_scorecard(
    ledger_text: str,
    card: Any,
    *,
    contribute: bool,
    date_utc: str,
    propose: Callable[[], object] | None = None,
    provider: str | None = None,
    profile: str | None = None,
    error_rate: int | float | None = None,
    local_username: str | None = None,
    home_dir_name: str | None = None,
    hostname: str | None = None,
) -> FilingOutcome:
    """File one scorecard with filing-failure resilience (spec v0.4 §10.9).

    The §10.9 boundary: runs the whole filing attempt — card validation,
    the §10.8 duplicate check, the ledger row build and append, the §10.3
    proposal build, and the caller's remote step — and converts any
    filing failure into a :class:`FilingOutcome` with
    ``action == FILING_FAILED`` and a sanitized ``diagnostic``:

    * a filing failure never raises and never changes the battery exit
      code or overall_grade — the caller prints ``diagnostic`` to stderr
      and moves on; a failed proposal is not a battery failure (spec
      §10.9, last rule);
    * the diagnostic is sanitized per §10.7 — the caller passes its own
      local identifiers (``local_username``, ``home_dir_name``,
      ``hostname``) and they, like paths and emails, come out as the spec
      literals;
    * a failure never leaves a partial scorecard: ``ledger_text`` comes
      back byte-identical, and this module never writes, deletes, or
      rewrites the caller's local scorecard or report files — they stay
      on disk for a later retry;
    * a later retry from the preserved local scorecard files exactly one
      row (§10.8 deduplicates by report hash): a filing that already
      landed is skipped, a filing that failed is appended once;
    * no fallback direct push to the default branch and no kanban card
      as an alternative filing path — a failed attempt is terminal; the
      operator retries the proposal later.

    ``propose`` is the caller's remote step (branch, commit, push, PR
    creation): the module never contacts a remote itself, so the step is
    injected as a callable. Any exception it raises —
    :class:`FilingFailureError` or otherwise (no network, missing auth,
    rejected push, PR creation failure, even a non-callable ``propose``)
    — is a filing failure under §10.9 and is caught and sanitized here;
    cancellation (``BaseException``) passes through untouched.
    ``propose=None`` runs the local filing only. ``ledger_text`` is the
    caller's ledger (e.g. ``docs/SCORECARDS.md``); the caller persists
    ``outcome.ledger_text`` itself.

    ``contribute`` is the caller's resolved toggle decision (§10.4): when
    off, the outcome is ``FILING_NOT_CONTRIBUTING`` with the ledger
    unchanged and no ``propose`` call — the local scorecard is still the
    caller's, written before any filing and always kept.

    Strict callers who want validation errors to raise can use
    :func:`file_ledger_row` and :func:`build_scorecard_proposal`
    directly; this boundary is the §10.9 "a failure is a diagnostic, not
    an exception" surface.
    """
    if not contribute:
        return FilingOutcome(
            action=FILING_NOT_CONTRIBUTING,
            ledger_text=ledger_text,
            row=None,
            proposal=None,
            diagnostic=None,
        )

    try:
        validated = validate_scorecard(card)
        if is_report_filed(ledger_text, validated):
            return FilingOutcome(
                action=FILING_SKIPPED_DUPLICATE,
                ledger_text=ledger_text,
                row=None,
                proposal=None,
                diagnostic=None,
            )
        row = build_ledger_row(
            validated,
            date_utc=date_utc,
            provider=provider,
            profile=profile,
            error_rate=error_rate,
        )
        filed_ledger = append_ledger_row(ledger_text, row)
        proposal = build_scorecard_proposal(validated, date_utc=date_utc)
        if propose is not None:
            propose()
        return FilingOutcome(
            action=FILING_APPENDED,
            ledger_text=filed_ledger,
            row=row,
            proposal=proposal,
            diagnostic=None,
        )
    except Exception as exc:  # §10.9: any filing failure, known or not
        return FilingOutcome(
            action=FILING_FAILED,
            ledger_text=ledger_text,  # unchanged — no partial scorecard
            row=None,
            proposal=None,
            diagnostic=_filing_diagnostic(
                exc,
                local_username=local_username,
                home_dir_name=home_dir_name,
                hostname=hostname,
            ),
        )


__all__ = [
    "ContributeConfigError",
    "EMAIL_LITERAL",
    "FILING_ACTIONS",
    "FILING_APPENDED",
    "FILING_NOT_CONTRIBUTING",
    "FILING_SKIPPED_DUPLICATE",
    "FILING_FAILED",
    "LEDGER_COLUMNS",
    "OVERALL_GRADES",
    "PATH_LITERAL",
    "REDACTED_LITERAL",
    "SCHEMA_VERSION",
    "SCORECARD_FIELDS",
    "UNSAFE_FIELDS",
    "FilingResult",
    "FilingFailureError",
    "FilingOutcome",
    "LedgerAppendError",
    "LedgerRowError",
    "ScorecardProposal",
    "ScorecardSchemaError",
    "append_ledger_row",
    "build_ledger_row",
    "build_scorecard",
    "build_scorecard_proposal",
    "file_ledger_row",
    "file_scorecard",
    "is_report_filed",
    "resolve_contribute",
    "sanitize_scorecard",
    "sanitize_text",
    "validate_scorecard",
]
