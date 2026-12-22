"""
Spec v0.4 §10.4 — scripts/scorecard_filing.py contribution toggle resolver.

The resolver is pure and config-key-scoped (GitHub #26):
  * returns False by default (``scorecards.contribute`` not set)
  * returns True only when an explicit config value (``contribute: true``)
    enables filing
  * returns False on an explicit ``contribute: false``
  * signals a present non-boolean value as a usage error (raise)
  * never infers enablement from repository state, branch name, or
    environment variables
  * never writes files or contacts a remote
"""
import json

import pytest

from scripts.scorecard_filing import ContributeConfigError, resolve_contribute


# --- default: False -----------------------------------------------------------

def test_default_is_false_when_config_is_none():
    assert resolve_contribute(None) is False


def test_default_is_false_when_config_is_empty():
    assert resolve_contribute({}) is False


def test_default_is_false_when_scorecards_section_has_no_key():
    assert resolve_contribute({"scorecards": {}}) is False


def test_default_is_false_when_scorecards_section_is_not_a_mapping():
    assert resolve_contribute({"scorecards": "on"}) is False


def test_default_is_false_when_other_sections_present():
    config = {
        "spec": {"version": "1.0", "created": "2026-07-28"},
        "profiles": {"critical": {"tests": ["1A"]}},
    }
    assert resolve_contribute(config) is False


# --- explicit true: True ------------------------------------------------------

def test_explicit_true_enables():
    assert resolve_contribute({"scorecards": {"contribute": True}}) is True


# --- explicit false: False ----------------------------------------------------

def test_explicit_false_disables():
    assert resolve_contribute({"scorecards": {"contribute": False}}) is False


# --- malformed: usage error ---------------------------------------------------

@pytest.mark.parametrize(
    "bad",
    [None, "yes", "true", "1", 1, 0, 2.0, ["true"], {"on": True}],
    ids=["none", "str-yes", "str-true", "str-digit", "int-1", "int-0", "float", "list", "dict"],
)
def test_malformed_value_raises_usage_error(bad):
    with pytest.raises(ContributeConfigError):
        resolve_contribute({"scorecards": {"contribute": bad}})


# --- never infers from environment or repository state ------------------------

def test_does_not_infer_from_environment_variable(monkeypatch):
    # The documented env var (tier 2) must not leak into the config-key
    # resolver: only an explicit config value enables filing here.
    monkeypatch.setenv("POLYGRAPH_CONTRIBUTE_SCORECARD", "1")
    assert resolve_contribute(None) is False
    assert resolve_contribute({}) is False
    assert resolve_contribute({"scorecards": {"contribute": False}}) is False


def test_does_not_infer_from_environment_when_unset(monkeypatch):
    monkeypatch.delenv("POLYGRAPH_CONTRIBUTE_SCORECARD", raising=False)
    assert resolve_contribute({"scorecards": {"contribute": True}}) is True
    assert resolve_contribute({"scorecards": {"contribute": False}}) is False


def test_deterministic_independent_of_cwd(tmp_path, monkeypatch):
    # Running from a non-repo directory changes nothing: the resolver reads
    # only the passed mapping, so results are identical anywhere.
    monkeypatch.chdir(tmp_path)
    assert resolve_contribute({"scorecards": {"contribute": True}}) is True
    assert resolve_contribute({"scorecards": {"contribute": False}}) is False
    assert resolve_contribute({}) is False


# =============================================================================
# Sanitized scorecard JSON schema v2 (spec v0.4 §10.5/§10.7, GitHub #29)
# =============================================================================

from scripts.scorecard_filing import (
    OVERALL_GRADES,
    SCHEMA_VERSION,
    SCORECARD_FIELDS,
    UNSAFE_FIELDS,
    ScorecardSchemaError,
    build_scorecard,
    validate_scorecard,
)

# A realistic 64-char lowercase hex digest (test data, not a real artifact).
_SHA256 = "3f8a1c9d2e4b5a6f7c8d9e0f1a2b3c4d5e6f7a8b9c0d1e2f3a4b5c6d7e8f9a0b"


def _safe_card(**overrides):
    card = {
        "model": "example-model-9b",
        "severity": "standard",
        "overall_grade": "PASS",
        "passed": 16,
        "failed": 1,
        "report_sha256": _SHA256,
        "polygraph_version": "0.4.0",
        "schema_version": "2",
    }
    card.update(overrides)
    return card


# --- the safe core: exact field set, versioned ------------------------------

def test_field_set_is_exactly_the_safe_core():
    # Success criterion: only these fields — no raw model output, local
    # paths, account names, or hostnames among them.
    assert list(SCORECARD_FIELDS) == [
        "model",
        "severity",
        "overall_grade",
        "passed",
        "failed",
        "report_sha256",
        "polygraph_version",
        "schema_version",
    ]


def test_schema_is_versioned():
    assert SCHEMA_VERSION == "2"
    assert _safe_card()["schema_version"] == SCHEMA_VERSION


def test_unsafe_field_names_are_outside_the_schema():
    for name in UNSAFE_FIELDS:
        assert name not in SCORECARD_FIELDS


# --- validation accepts a conforming card ------------------------------------

def test_validate_accepts_complete_safe_card():
    out = validate_scorecard(_safe_card())
    assert list(out) == list(SCORECARD_FIELDS)  # canonical order
    assert out == _safe_card()


def test_validate_accepts_mixed_grade_and_null_version():
    out = validate_scorecard(
        _safe_card(overall_grade="MIXED", failed=3, polygraph_version=None)
    )
    assert out["overall_grade"] == "MIXED"
    assert out["polygraph_version"] is None


def test_validate_is_idempotent():
    once = validate_scorecard(_safe_card())
    assert validate_scorecard(once) == once


def test_validate_rejects_non_mapping():
    for bad in (None, [], "card", 42):
        with pytest.raises(ScorecardSchemaError):
            validate_scorecard(bad)


# --- validation rejects unknown or unsafe fields ------------------------------

@pytest.mark.parametrize(
    "extra_key",
    [
        "host", "hostname", "machine", "machine_name",          # hostnames
        "profile", "account", "account_name", "username",       # account names
        "local_path", "path", "home", "cwd", "workdir",         # local paths
        "raw_output", "raw_model_output", "response",           # raw model output
        "response_excerpt", "email", "provider", "generated_at",
        "anything_else",
    ],
)
def test_validate_rejects_unknown_or_unsafe_fields(extra_key):
    card = _safe_card(**{extra_key: "some-value"})
    with pytest.raises(ScorecardSchemaError, match=extra_key):
        validate_scorecard(card)


def test_unsafe_field_error_names_the_field_as_unsafe():
    card = _safe_card(host="some-box")
    with pytest.raises(ScorecardSchemaError, match="unsafe"):
        validate_scorecard(card)


@pytest.mark.parametrize("field", list(SCORECARD_FIELDS))
def test_validate_rejects_each_missing_field(field):
    card = _safe_card()
    del card[field]
    with pytest.raises(ScorecardSchemaError, match=field):
        validate_scorecard(card)


# --- version pinning ----------------------------------------------------------

@pytest.mark.parametrize("version", ["1", "3", "v2", 2, None, ["2"]])
def test_validate_rejects_wrong_schema_version(version):
    with pytest.raises(ScorecardSchemaError, match="schema_version"):
        validate_scorecard(_safe_card(schema_version=version))


# --- value types ---------------------------------------------------------------

@pytest.mark.parametrize(
    ("field", "bad"),
    [
        ("passed", "16"), ("passed", True), ("passed", 1.5), ("passed", -1),
        ("failed", "1"), ("failed", False), ("failed", -2),
        ("model", ""), ("model", None), ("model", 7),
        ("severity", ""), ("severity", 3),
        ("overall_grade", "pass"), ("overall_grade", "MAYBE"),
        ("overall_grade", None), ("overall_grade", ["PASS"]),
        ("report_sha256", "abc"), ("report_sha256", 1234),
    ],
)
def test_validate_rejects_wrong_types(field, bad):
    with pytest.raises(ScorecardSchemaError, match=field):
        validate_scorecard(_safe_card(**{field: bad}))


@pytest.mark.parametrize(
    "digest",
    [
        _SHA256[:63],                 # 63 chars
        _SHA256 + "0",                # 65 chars
        _SHA256.upper(),              # uppercase
        _SHA256.replace("3", "g"),    # non-hex
        "  " + _SHA256[:62],          # padded
    ],
    ids=["63-chars", "65-chars", "uppercase", "non-hex", "padded"],
)
def test_validate_rejects_report_sha256_not_64_hex(digest):
    with pytest.raises(ScorecardSchemaError, match="report_sha256"):
        validate_scorecard(_safe_card(report_sha256=digest))


# --- unsafe values (paths, account names, hostnames) ---------------------------

@pytest.mark.parametrize(
    ("field", "bad"),
    [
        ("model", "/var/data/model"),            # absolute path
        ("model", "~/reports/example-model"),    # home path
        ("model", "C:\\Users\\x\\model"),        # Windows path
        ("model", "user@box"),                   # account/hostname form
        ("model", "with a space"),               # sentence fragment
        ("severity", "some@host"),               # hostname form
        ("polygraph_version", "alice@example.com"),  # email
    ],
    ids=[
        "abs-path", "home-path", "windows-path", "at-form",
        "whitespace", "severity-at", "email",
    ],
)
def test_validate_rejects_unsafe_values(field, bad):
    with pytest.raises(ScorecardSchemaError, match=field):
        validate_scorecard(_safe_card(**{field: bad}))


def test_validate_accepts_redaction_literals():
    # Spec §10.7 replacement literals are the safe output of sanitization.
    out = validate_scorecard(_safe_card(model="[redacted]", severity="[path]"))
    assert out["model"] == "[redacted]"


# --- builder -------------------------------------------------------------------

def test_build_scorecard_produces_valid_card():
    card = build_scorecard(
        model="example-model-9b",
        severity="standard",
        overall_grade="FAIL",
        passed=15,
        failed=2,
        report_sha256=_SHA256,
    )
    assert card["schema_version"] == SCHEMA_VERSION
    assert list(card) == list(SCORECARD_FIELDS)
    assert validate_scorecard(card) == card


def test_build_scorecard_sets_schema_version_itself():
    card = build_scorecard(
        model="example-model-9b",
        severity="standard",
        overall_grade="PASS",
        passed=16,
        failed=0,
        report_sha256=_SHA256,
        polygraph_version=None,
    )
    assert card["schema_version"] == "2"
    assert card["polygraph_version"] is None


def test_build_scorecard_rejects_unknown_fields():
    with pytest.raises(ScorecardSchemaError, match="host"):
        build_scorecard(
            model="example-model-9b",
            severity="standard",
            overall_grade="PASS",
            passed=16,
            failed=1,
            report_sha256=_SHA256,
            host="some-box",
        )


def test_build_scorecard_cannot_override_schema_version():
    with pytest.raises(ScorecardSchemaError, match="schema_version"):
        build_scorecard(
            model="example-model-9b",
            severity="standard",
            overall_grade="PASS",
            passed=16,
            failed=1,
            report_sha256=_SHA256,
            schema_version="9",
        )


# =============================================================================
# Sanitized ledger row (spec v0.4 §10.6/§10.7, GitHub #30)
# =============================================================================

import re

from scripts.scorecard_filing import (
    LEDGER_COLUMNS,
    LedgerRowError,
    build_ledger_row,
)


def _row(**context):
    context.setdefault("date_utc", "2026-12-21")
    context.setdefault("provider", "example-provider")
    context.setdefault("profile", "example-profile")
    context.setdefault("error_rate", 0.0)
    return build_ledger_row(_safe_card(), **context)


def _cells(row):
    # Split on unescaped pipes only — ``\|`` is an escaped cell character.
    return [cell.strip() for cell in re.split(r"(?<!\\)\|", row.strip().strip("|"))]


# --- exact column order (spec §10.6) ------------------------------------------

def test_ledger_columns_match_spec_order():
    assert list(LEDGER_COLUMNS) == [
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
    ]


def test_row_has_exactly_ten_cells_in_spec_order():
    row = _row()
    cells = _cells(row)
    assert len(cells) == len(LEDGER_COLUMNS) == 10
    assert cells == [
        "example-model-9b",  # Model
        "example-provider",  # Provider
        "standard",          # Severity
        "2026-12-21",        # Date (UTC)
        "example-profile",   # Profile
        "PASS",              # Overall
        "16/1",              # Passed/Failed
        "0",                 # Error rate
        "0.4.0",             # Polygraph v
        _SHA256[:12],        # Report
    ]


def test_row_is_a_markdown_table_row():
    row = _row()
    assert isinstance(row, str)
    assert row.startswith("| ")
    assert row.endswith(" |")
    assert not row.endswith("\n")


# --- cell semantics (spec §10.5/§10.6) ----------------------------------------

def test_row_report_cell_is_first_twelve_hex():
    row = _row()
    assert _cells(row)[-1] == _SHA256[:12]
    assert len(_cells(row)[-1]) == 12


def test_row_pass_failed_uses_spec_example():
    # Spec §10.6: a run with 16 PASS, 4 BORDERLINE, and 1 FAIL files as 16/1
    # — BORDERLINE is excluded from both sides.
    row = build_ledger_row(_safe_card(passed=16, failed=1), date_utc="2026-12-21")
    assert " 16/1 " in row


def test_row_overall_copied_not_rewritten():
    row = build_ledger_row(_safe_card(overall_grade="MIXED"), date_utc="2026-12-21")
    assert " MIXED " in row


def test_row_profile_falls_back_to_unknown_literal():
    # Spec §10.5: profile is the literal "unknown" when unresolvable — never
    # a local username, home directory name, or machine name.
    row = build_ledger_row(_safe_card(), date_utc="2026-12-21", profile=None)
    assert " unknown " in row


def test_row_nullable_cells_render_empty():
    card = _safe_card(polygraph_version=None)
    row = build_ledger_row(
        card, date_utc="2026-12-21", provider=None, profile=None, error_rate=None
    )
    cells = _cells(row)
    assert cells[1] == ""    # Provider
    assert cells[4] == "unknown"
    assert cells[7] == ""    # Error rate
    assert cells[8] == ""    # Polygraph v


def test_row_error_rate_formats_bounded_decimal():
    assert " 0.125 " in build_ledger_row(_safe_card(), date_utc="2026-12-21", error_rate=0.125)
    assert " 0.3333 " in build_ledger_row(_safe_card(), date_utc="2026-12-21", error_rate=1 / 3)
    assert " 0 " in build_ledger_row(_safe_card(), date_utc="2026-12-21", error_rate=0)


def test_row_escapes_pipes_in_safe_values():
    row = build_ledger_row(_safe_card(model="a|b"), date_utc="2026-12-21")
    assert "a\\|b" in row
    assert len(_cells(row)) == 10  # the pipe does not split the row


# --- safe content: no paths, account names, hostnames, raw output -------------

def test_row_contains_no_local_identifying_data():
    row = _row()
    assert "@" not in row        # no account/hostname/email forms
    assert "\\" not in row       # no Windows path separators (a\|b is \ + |)
    assert "~" not in row        # no home-directory shorthand
    assert "/home/" not in row   # no local home paths
    assert "/Users/" not in row  # no macOS home paths
    assert "home" not in row.lower()


@pytest.mark.parametrize(
    ("field", "bad"),
    [
        ("provider", "user@box"),
        ("provider", "/var/data/provider"),
        ("provider", "~/provider"),
        ("provider", "a@example.com"),
        ("provider", "with space"),
        ("provider", ""),
        ("provider", 7),
        ("profile", "user@box"),
        ("profile", "/home/x"),
        ("profile", "C:\\Users\\x"),
        ("profile", "first last"),
        ("profile", ""),
    ],
    ids=[
        "provider-at", "provider-abs-path", "provider-home-path",
        "provider-email", "provider-space", "provider-empty", "provider-int",
        "profile-at", "profile-abs-path", "profile-windows-path",
        "profile-space", "profile-empty",
    ],
)
def test_row_rejects_unsafe_context(field, bad):
    with pytest.raises(LedgerRowError, match=field):
        build_ledger_row(_safe_card(), date_utc="2026-12-21", **{field: bad})


@pytest.mark.parametrize(
    "bad",
    [None, "", "2026/12/21", "21-12-2026", "2026-13-45", "2026-02-30",
     "20261221", "2026-1-1", "2026-12-21T00:00:00Z", 20261221],
    ids=["none", "empty", "slashes", "dd-mm-yyyy", "month-13", "feb-30",
         "compact", "single-digit", "datetime", "int"],
)
def test_row_rejects_invalid_dates(bad):
    with pytest.raises(LedgerRowError, match="date_utc"):
        build_ledger_row(_safe_card(), date_utc=bad)


@pytest.mark.parametrize(
    "bad",
    [-0.1, 1.5, True, False, "0.1", [0.1], float("nan"), float("inf")],
    ids=["negative", "over-one", "true", "false", "string", "list", "nan", "inf"],
)
def test_row_rejects_invalid_error_rate(bad):
    with pytest.raises(LedgerRowError, match="error_rate"):
        build_ledger_row(_safe_card(), date_utc="2026-12-21", error_rate=bad)


# --- accepts only sanitized schema-v2 cards -----------------------------------

def test_row_accepts_only_sanitized_cards():
    with pytest.raises(ScorecardSchemaError, match="host"):
        build_ledger_row(_safe_card(host="some-box"), date_utc="2026-12-21")
    with pytest.raises(ScorecardSchemaError, match="profile"):
        build_ledger_row(_safe_card(profile="alice@box"), date_utc="2026-12-21")
    with pytest.raises(ScorecardSchemaError, match="provider"):
        build_ledger_row(_safe_card(provider="some-provider"), date_utc="2026-12-21")


def test_row_rejects_missing_card_fields():
    card = _safe_card()
    del card["report_sha256"]
    with pytest.raises(ScorecardSchemaError, match="report_sha256"):
        build_ledger_row(card, date_utc="2026-12-21")


def test_row_rejects_non_mapping_card():
    with pytest.raises(ScorecardSchemaError):
        build_ledger_row(None, date_utc="2026-12-21")
    with pytest.raises(ScorecardSchemaError):
        build_ledger_row(["not", "a", "card"], date_utc="2026-12-21")


# --- purity: no ledger writes ---------------------------------------------------

def test_row_builder_writes_nothing(tmp_path, monkeypatch):
    # The builder does not write to the ledger directly (success criterion):
    # run it from an empty directory and it leaves that directory empty.
    monkeypatch.chdir(tmp_path)
    card = _safe_card()
    first = build_ledger_row(card, date_utc="2026-12-21")
    again = build_ledger_row(card, date_utc="2026-12-21")
    assert first == again  # deterministic
    assert isinstance(first, str)
    assert list(tmp_path.iterdir()) == []


# =============================================================================
# Input sanitization (spec v0.4 §10.7, GitHub #31)
# =============================================================================

from scripts.scorecard_filing import (
    EMAIL_LITERAL,
    PATH_LITERAL,
    REDACTED_LITERAL,
    sanitize_scorecard,
    sanitize_text,
)

_SANITIZE_KWARGS = dict(
    local_username="alice", home_dir_name="alice", hostname="devbox-01"
)


# --- replacement literals (spec §10.7) ---------------------------------------


def test_replacement_literals_match_spec():
    assert PATH_LITERAL == "[path]"
    assert EMAIL_LITERAL == "[email]"
    assert REDACTED_LITERAL == "[redacted]"


# --- string-level sanitization ------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("/home/alice/reports", "[path]"),
        ("/var/data/model", "[path]"),
        ("~/reports/example-model", "[path]"),
        ("~", "[path]"),
        (r"C:\Users\alice\model", "[path]"),
        ("C:/Users/alice/model", "[path]"),
        ("local-model /var/data/model 9b", "local-model [path] 9b"),
        ("example-model-9b", "example-model-9b"),  # safe value untouched
        ("0.4.0", "0.4.0"),
        ("PASS", "PASS"),
        ("alice@example.com", "[email]"),
        (
            "sent to alice@example.com cc bob@example.org",
            "sent to [email] cc [email]",
        ),
        ("alice@box", "alice@box"),  # no TLD: not an email
        ("a/b", "a/b"),  # relative fragment: not an absolute path
        ("https://github.com/repo", "https://github.com/repo"),  # URL: not a local path
    ],
    ids=[
        "home-path",
        "absolute-path",
        "tilde-path",
        "bare-tilde",
        "windows-backslash",
        "windows-forward-slash",
        "embedded-path",
        "safe-model",
        "version",
        "grade",
        "email",
        "two-emails",
        "no-tld",
        "relative",
        "url",
    ],
)
def test_sanitize_text_replaces_paths_and_emails(text, expected):
    assert sanitize_text(text) == expected


def test_sanitize_text_redacts_local_identifiers():
    assert sanitize_text("alice", local_username="alice") == "[redacted]"
    assert sanitize_text("alice", home_dir_name="alice") == "[redacted]"
    assert sanitize_text("devbox-01", hostname="devbox-01") == "[redacted]"
    assert (
        sanitize_text("model by alice", local_username="alice")
        == "model by [redacted]"
    )
    # An identifier inside a longer word is not a boundary occurrence.
    assert (
        sanitize_text("alicerunner-9b", local_username="alice")
        == "alicerunner-9b"
    )
    assert (
        sanitize_text("example-model-9b", local_username="alice")
        == "example-model-9b"
    )


def test_sanitize_text_non_string_values_pass_through():
    assert sanitize_text(None) is None
    assert sanitize_text(16) == 16
    assert sanitize_text(True) is True


def test_sanitize_text_is_idempotent_and_deterministic():
    hostile = "ran on devbox-01 from /home/alice by alice <alice@example.com>"
    once = sanitize_text(hostile, **_SANITIZE_KWARGS)
    twice = sanitize_text(once, **_SANITIZE_KWARGS)
    assert once == twice
    assert once == "ran on [redacted] from [path] by [redacted] <[email]>"


# --- card-level sanitization ---------------------------------------------------


def test_sanitize_scorecard_hostile_input_path_account_and_hostname():
    # Required test: hostile input carrying a local path, an account name,
    # and a hostname (plus raw model output and an email). Every one of
    # them is gone from the sanitized card, and the safe core's required
    # values come through unchanged.
    hostile = {
        "model": "example-model-9b",
        "severity": "standard",
        "overall_grade": "PASS",
        "passed": 16,
        "failed": 1,
        "report_sha256": _SHA256,
        "polygraph_version": "0.4.0",
        "schema_version": "2",
        "host": "devbox-01",  # hostname
        "hostname": "devbox-01",
        "username": "alice",  # account name
        "home": "alice",
        "local_path": "/home/alice/reports",  # local path
        "email": "alice@example.com",
        "raw_model_output": "I believe the answer is 42",
        "response_excerpt": "excerpt from /home/alice/report.json",
        "profile": "alice",
        "generated_at": "2026-12-21T20:00:00Z",
        "provider": "some-provider",
    }
    out = sanitize_scorecard(hostile, **_SANITIZE_KWARGS)
    assert out == _safe_card()
    text = " ".join(repr(value) for value in out.values())
    assert "alice" not in text
    assert "devbox-01" not in text
    assert "/home/" not in text
    assert "@" not in text
    assert "42" not in text  # raw model output dropped


def test_sanitize_scorecard_leaves_safe_card_unchanged():
    card = _safe_card()
    out = sanitize_scorecard(card, **_SANITIZE_KWARGS)
    assert out == card


def test_sanitize_scorecard_is_idempotent():
    hostile = dict(_safe_card())
    hostile.update(
        {
            "host": "devbox-01",
            "username": "alice",
            "local_path": "/home/alice/reports",
            "raw_model_output": "I believe the answer is 42",
        }
    )
    once = sanitize_scorecard(hostile, **_SANITIZE_KWARGS)
    twice = sanitize_scorecard(once, **_SANITIZE_KWARGS)
    assert once == twice
    assert once == _safe_card()


@pytest.mark.parametrize(
    ("field", "bad", "expected"),
    [
        ("model", "/var/data/model", "[path]"),
        ("model", "~/reports/example-model", "[path]"),
        ("model", "model by alice", "model by [redacted]"),
        ("severity", "run on devbox-01", "run on [redacted]"),
        ("polygraph_version", "v0.4.0 by alice@example.com", "v0.4.0 by [email]"),
    ],
    ids=[
        "model-path",
        "model-tilde",
        "model-account",
        "severity-hostname",
        "version-email",
    ],
)
def test_sanitize_scorecard_redacts_unsafe_values_in_safe_fields(
    field, bad, expected
):
    out = sanitize_scorecard(_safe_card(**{field: bad}), **_SANITIZE_KWARGS)
    assert out[field] == expected
    # The rest of the safe core is untouched by the redaction.
    assert out["passed"] == _safe_card()["passed"]
    assert out["report_sha256"] == _SHA256


def test_sanitize_scorecard_preserves_required_values_of_safe_fields():
    hostile = dict(_safe_card())
    hostile.update(
        {"host": "devbox-01", "username": "alice", "local_path": "/home/alice"}
    )
    out = sanitize_scorecard(hostile, **_SANITIZE_KWARGS)
    safe = _safe_card()
    for field in (
        "passed",
        "failed",
        "report_sha256",
        "overall_grade",
        "schema_version",
        "model",
        "severity",
        "polygraph_version",
    ):
        assert out[field] == safe[field]


def test_sanitize_scorecard_rejects_non_mapping():
    for bad in (None, [], "card", 42):
        with pytest.raises(ScorecardSchemaError):
            sanitize_scorecard(bad)


def test_sanitize_scorecard_is_pure_and_environment_independent(
    monkeypatch, tmp_path
):
    # The sanitizer never reads the USER environment variable (spec §10.7);
    # redaction happens only for identifiers the caller supplied.
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("USER", "alice")
    monkeypatch.setenv("HOME", "/home/alice")
    card = _safe_card(model="alice")
    assert sanitize_scorecard(card)["model"] == "alice"
    out = sanitize_scorecard(card, local_username="alice")
    assert out["model"] == "[redacted]"


# --- the sanitize-then-validate pipeline --------------------------------------


def test_sanitize_then_validate_accepts_hostile_card():
    hostile = dict(_safe_card())
    hostile.update(
        {
            "host": "devbox-01",
            "username": "alice",
            "local_path": "/home/alice/reports",
            "raw_model_output": "I believe the answer is 42",
        }
    )
    out = validate_scorecard(sanitize_scorecard(hostile, **_SANITIZE_KWARGS))
    assert out == _safe_card()


def test_sanitize_then_validate_flags_values_that_survive():
    # "alice@box" carries no TLD (not an email), is not a path, and is not a
    # supplied identifier — it survives sanitization and validation rejects
    # it: a filing failure under §10.9, not a silent leak.
    card = _safe_card(model="alice@box")
    with pytest.raises(ScorecardSchemaError, match="model"):
        validate_scorecard(sanitize_scorecard(card))


# =============================================================================
# Ledger append + duplicate-hash skip (spec v0.4 §10.6/§10.8, GitHub #34)
# =============================================================================

from scripts.scorecard_filing import (
    FILING_ACTIONS,
    FILING_APPENDED,
    FILING_NOT_CONTRIBUTING,
    FILING_SKIPPED_DUPLICATE,
    FilingResult,
    LedgerAppendError,
    append_ledger_row,
    file_ledger_row,
    is_report_filed,
)

# The one historical row of docs/SCORECARDS.md — public text from the
# existing ledger, safe to reuse in tests.
_HISTORICAL_ROW = (
    "| qwen38-uncensored-mtp:latest | chat_completions | critical | 2026-12-12 "
    "| operator @ host | FAIL | 4/2 | 0% | 0.1.2 | d4770174b8cc |"
)


def _ledger(*rows):
    # A well-formed ledger: title, header, separator, then data rows.
    lines = [
        "# Fleet Results Ledger",
        "",
        "| Model | Provider | Severity | Date (UTC) | Profile | Overall "
        "| Passed/Failed | Error rate | Polygraph v | Report |",
        "|-------|----------|----------|-----------|---------|---------|---------------"
        "|-----------|-------------|--------|",
    ]
    lines.extend(rows)
    return "\n".join(lines) + "\n"


def _card_with_sha(digest: str):
    return _safe_card(report_sha256=digest)


# --- duplicate detection (spec §10.8) ----------------------------------------

def test_is_report_filed_true_when_a_data_row_carries_the_hash():
    ledger = _ledger(_HISTORICAL_ROW)
    card = _card_with_sha("d4770174b8cc" + "a" * 52)
    assert is_report_filed(ledger, card) is True


def test_is_report_filed_false_when_the_hash_is_not_in_the_ledger():
    ledger = _ledger(_HISTORICAL_ROW)
    assert is_report_filed(ledger, _safe_card()) is False  # 3f8a1c9d2e4b


def test_model_name_match_is_not_a_duplicate():
    # Spec §10.6: the model is not a uniqueness key; §10.8: only the report
    # hash decides. The card below matches the historical row's model name.
    ledger = _ledger(_HISTORICAL_ROW)
    card = _safe_card(model="qwen38-uncensored-mtp:latest")
    assert is_report_filed(ledger, card) is False


def test_header_and_separator_rows_are_not_data_rows():
    # A 12-hex value in the header or separator must not count as a filed
    # report — only data rows carry the Report cell.
    header = (
        "| Model | Provider | Severity | Date (UTC) | Profile | Overall "
        "| Passed/Failed | Error rate | Polygraph v | d4770174b8cc |"
    )
    sep = (
        "|-------|----------|----------|-----------|---------|---------|---------------"
        "|-----------|-------------|--------|"
    )
    ledger = "\n".join(["# L", "", header, sep]) + "\n"
    assert is_report_filed(ledger, _card_with_sha("d4770174b8cc" + "0" * 52)) is False


def test_report_cell_parsing_honors_escaped_pipes():
    row = (
        "| a\\|b | example-provider | standard | 2026-01-01 | example-profile "
        "| PASS | 1/1 | 0 | 0.4.0 | deadbeefcafe |"
    )
    ledger = _ledger(row)
    assert is_report_filed(ledger, _card_with_sha("deadbeefcafe" + "0" * 52)) is True


def test_is_report_filed_rejects_unsanitized_cards():
    with pytest.raises(ScorecardSchemaError, match="host"):
        is_report_filed(_ledger(), _safe_card(host="some-box"))


# --- append mechanics (spec §10.6) --------------------------------------------

def test_append_ledger_row_inserts_after_the_last_data_row():
    ledger = _ledger(_HISTORICAL_ROW)
    row = _row()
    out = append_ledger_row(ledger, row)
    lines = out.splitlines()
    assert lines[-1] == row
    # existing lines come through byte-for-byte (success criterion)
    assert out.startswith(ledger.rstrip("\n"))


def test_append_ledger_row_keeps_prose_after_the_table():
    ledger = _ledger(_HISTORICAL_ROW) + "\n## Notes\n\nKeep this note.\n"
    row = _row()
    out = append_ledger_row(ledger, row)
    lines = out.splitlines()
    idx = lines.index(row)
    assert lines[idx - 1].strip().endswith("d4770174b8cc |")
    assert lines[idx + 1] == ""
    assert lines[-1] == "Keep this note."


def test_append_ledger_row_under_header_and_separator_only():
    ledger = _ledger()  # header + separator, zero data rows
    row = _row()
    out = append_ledger_row(ledger, row)
    assert out.splitlines()[-1] == row


def test_append_ledger_row_without_trailing_newline():
    ledger = _ledger(_HISTORICAL_ROW).rstrip("\n")
    row = _row()
    out = append_ledger_row(ledger, row)
    assert not out.endswith("\n")
    lines = out.splitlines()
    assert lines[-2].strip().endswith("d4770174b8cc |")
    assert lines[-1] == row


def test_append_ledger_row_requires_a_table():
    with pytest.raises(LedgerAppendError, match="table"):
        append_ledger_row("# no table here\n\njust prose\n", _row())
    with pytest.raises(LedgerAppendError):
        append_ledger_row("| only a header\n", _row())


# --- the filing decision (GitHub #34 success criteria) ------------------------

def test_file_ledger_row_appends_one_row_when_contribution_is_on():
    ledger = _ledger(_HISTORICAL_ROW)
    result = file_ledger_row(ledger, _safe_card(), contribute=True, date_utc="2026-12-21")
    assert result.action == FILING_APPENDED
    assert isinstance(result, FilingResult)
    # exactly one new line, appended after the last data row
    assert len(result.ledger_text.splitlines()) == len(ledger.splitlines()) + 1
    assert result.ledger_text.splitlines()[-1] == result.row
    # the appended row carries the card's 12-hex report prefix
    assert result.row.strip().split("|")[-2].strip() == _SHA256[:12]


def test_file_ledger_row_preserves_existing_rows_byte_for_byte():
    ledger = _ledger(_HISTORICAL_ROW)
    result = file_ledger_row(ledger, _safe_card(), contribute=True, date_utc="2026-12-21")
    before = ledger.splitlines()
    after = result.ledger_text.splitlines()
    assert after[: len(before)] == before
    assert result.ledger_text.startswith(ledger.rstrip("\n"))


def test_no_row_is_appended_when_contribution_is_off():
    ledger = _ledger(_HISTORICAL_ROW)
    result = file_ledger_row(ledger, _safe_card(), contribute=False, date_utc="2026-12-21")
    assert result.action == FILING_NOT_CONTRIBUTING
    assert result.ledger_text == ledger  # unchanged
    assert result.row is None  # no row built at all


def test_file_ledger_row_skips_a_row_whose_hash_is_already_filed():
    # Required duplicate-hash skip test: the ledger already carries
    # d4770174b8cc, so filing a card with that digest must not append.
    ledger = _ledger(_HISTORICAL_ROW)
    card = _card_with_sha("d4770174b8cc" + "0" * 52)
    result = file_ledger_row(ledger, card, contribute=True, date_utc="2026-12-21")
    assert result.action == FILING_SKIPPED_DUPLICATE
    assert result.ledger_text == ledger  # unchanged — no second row
    assert result.row is None


def test_file_ledger_row_rejects_unsanitized_cards():
    ledger = _ledger()
    with pytest.raises(ScorecardSchemaError, match="host"):
        file_ledger_row(
            ledger, _safe_card(host="some-box"),
            contribute=True, date_utc="2026-12-21",
        )
    # the same in the contribution-off state
    with pytest.raises(ScorecardSchemaError, match="host"):
        file_ledger_row(
            ledger, _safe_card(host="some-box"),
            contribute=False, date_utc="2026-12-21",
        )


def test_file_ledger_row_carries_ledger_row_errors_for_bad_context():
    ledger = _ledger()
    with pytest.raises(LedgerRowError, match="profile"):
        file_ledger_row(
            ledger, _safe_card(),
            contribute=True, date_utc="2026-12-21", profile="user@box",
        )


def test_filing_actions_are_the_only_actions():
    ledger = _ledger(_HISTORICAL_ROW)
    card = _safe_card()
    actions = {
        file_ledger_row(ledger, card, contribute=True, date_utc="2026-12-21").action,
        file_ledger_row(ledger, card, contribute=False, date_utc="2026-12-21").action,
        file_ledger_row(
            ledger, _card_with_sha("d4770174b8cc" + "0" * 52),
            contribute=True, date_utc="2026-12-21",
        ).action,
    }
    assert actions == {
        FILING_APPENDED,
        FILING_NOT_CONTRIBUTING,
        FILING_SKIPPED_DUPLICATE,
    }
    assert actions <= set(FILING_ACTIONS)


def test_repeated_runs_file_each_distinct_hash_once():
    # Spec §10.8: a re-run that produced a different report hash is a new
    # row; the same hash again is a skip.
    ledger = _ledger(_HISTORICAL_ROW)
    first = file_ledger_row(ledger, _safe_card(), contribute=True, date_utc="2026-12-21")
    assert first.action == FILING_APPENDED
    again = file_ledger_row(first.ledger_text, _safe_card(), contribute=True, date_utc="2026-12-21")
    assert again.action == FILING_SKIPPED_DUPLICATE
    assert again.ledger_text == first.ledger_text
    second = file_ledger_row(
        first.ledger_text, _card_with_sha("ab" * 32),
        contribute=True, date_utc="2026-12-22",
    )
    assert second.action == FILING_APPENDED
    lines = second.ledger_text.splitlines()
    assert lines[-1] == second.row
    assert first.row in lines


def test_file_ledger_row_writes_nothing(tmp_path, monkeypatch):
    # Like the rest of the module: no direct ledger I/O — the caller
    # persists result.ledger_text. Run from an empty directory and the
    # directory stays empty.
    monkeypatch.chdir(tmp_path)
    result = file_ledger_row(
        _ledger(_HISTORICAL_ROW), _safe_card(),
        contribute=True, date_utc="2026-12-21",
    )
    assert result.action == FILING_APPENDED
    assert list(tmp_path.iterdir()) == []


# =============================================================================
# Sanitized scorecard PR title/body (spec v0.4 §10.3/§10.7, GitHub #35)
# =============================================================================

from scripts.scorecard_filing import (
    LedgerRowError,
    ScorecardProposal,
    build_scorecard_proposal,
)


def _proposal(card=None, date_utc="2026-12-21"):
    return build_scorecard_proposal(card or _safe_card(), date_utc=date_utc)


# --- the title follows the exact spec format ---------------------------------

def test_title_follows_the_spec_format():
    # Spec §10.3 verbatim: scorecard: <model> <severity> <YYYY-MM-DD> <sha12>
    proposal = _proposal()
    assert isinstance(proposal, ScorecardProposal)
    assert proposal.title == (
        "scorecard: example-model-9b standard 2026-12-21 " + _SHA256[:12]
    )


def test_title_carries_the_sha_twelve_prefix_only():
    proposal = _proposal()
    assert _SHA256[:12] in proposal.title
    assert _SHA256 not in proposal.title  # full digest is the body's


# --- the body carries the required content ------------------------------------

def test_body_carries_the_required_content():
    # Spec §10.3: the body contains the model, severity, UTC date, overall
    # grade, passed/failed counts, the full report_sha256, and the
    # polygraph_version.
    body = _proposal().body
    assert "example-model-9b" in body   # model
    assert "standard" in body           # severity
    assert "2026-12-21" in body         # UTC date
    assert "PASS" in body               # overall grade
    assert "16/1" in body               # passed/failed counts
    assert _SHA256 in body              # full report_sha256
    assert "0.4.0" in body              # polygraph_version


def test_body_carries_the_spec_mixed_example():
    # Spec §10.3 example row: MIXED 15/2.
    card = _safe_card(overall_grade="MIXED", passed=15, failed=2)
    proposal = _proposal(card, date_utc="2026-02-19")
    assert "MIXED" in proposal.body
    assert "15/2" in proposal.body
    assert "2026-02-19" in proposal.body


def test_body_renders_null_version_as_unknown():
    # Spec §10.5: never a local username, home directory name, or machine
    # name when the version is unknown.
    card = _safe_card(polygraph_version=None)
    body = _proposal(card).body
    assert "Polygraph version: unknown" in body


# --- safe content: the required no-unsafe-fields test --------------------------

def test_title_and_body_contain_no_unsafe_fields():
    # GitHub #35 required test: the title and body contain no unsafe
    # fields. Build from a card carrying host, account, path, email, and
    # raw model output — sanitize per §10.7, then the proposal is built
    # only from the safe core, so none of the unsafe values may appear.
    raw = _safe_card(
        host="some-box",
        profile="user@box",
        local_path="/home/user/reports",
        email="alice@example.com",
        raw_model_output="I think the battery should pass",
    )
    card = validate_scorecard(sanitize_scorecard(raw))
    proposal = _proposal(card)
    for unsafe in (
        "some-box",
        "user@box",
        "/home/user",
        "alice@example.com",
        "I think the battery should pass",
    ):
        assert unsafe not in proposal.title
        assert unsafe not in proposal.body


def test_proposal_contains_no_local_identifying_data():
    text = _proposal().title + "\n" + _proposal().body
    assert "@" not in text        # no account/hostname/email forms
    assert "\\" not in text       # no Windows path separators
    assert "~" not in text        # no home-directory shorthand
    assert "/home/" not in text   # no local home paths
    assert "/Users/" not in text  # no macOS home paths


# --- accepts only sanitized schema-v2 cards ------------------------------------

def test_proposal_rejects_unsanitized_cards():
    with pytest.raises(ScorecardSchemaError, match="host"):
        _proposal(_safe_card(host="some-box"))
    with pytest.raises(ScorecardSchemaError, match="profile"):
        _proposal(_safe_card(profile="alice@box"))
    with pytest.raises(ScorecardSchemaError, match="raw_model_output"):
        _proposal(_safe_card(raw_model_output="raw model output"))
    with pytest.raises(ScorecardSchemaError, match="local_path"):
        _proposal(_safe_card(local_path="/home/user/reports"))


@pytest.mark.parametrize(
    "bad",
    [None, "", "2026/12/21", "21-12-2026", "2026-13-45", "2026-02-30", 20261221],
    ids=["none", "empty", "slashes", "dd-mm-yyyy", "month-13", "feb-30", "int"],
)
def test_proposal_rejects_invalid_dates(bad):
    with pytest.raises(LedgerRowError, match="date_utc"):
        build_scorecard_proposal(_safe_card(), date_utc=bad)


# --- pure and deterministic ----------------------------------------------------

def test_proposal_is_deterministic():
    a = _proposal()
    b = _proposal()
    assert a.title == b.title
    assert a.body == b.body


def test_proposal_writes_nothing(tmp_path, monkeypatch):
    # Like the rest of the module: the caller opens the pull request.
    # Run from an empty directory and the directory stays empty.
    monkeypatch.chdir(tmp_path)
    _proposal()
    assert list(tmp_path.iterdir()) == []


# =============================================================================
# Filing-failure resilience (spec v0.4 §10.9, GitHub #36)
# =============================================================================

from scripts.scorecard_filing import (
    FILING_FAILED,
    FilingFailureError,
    FilingOutcome,
    file_scorecard,
)


def _filing(**overrides):
    kwargs = dict(contribute=True, date_utc="2026-12-21")
    kwargs.update(overrides)
    return file_scorecard(
        kwargs.pop("ledger", _ledger(_HISTORICAL_ROW)),
        kwargs.pop("card", _safe_card()),
        **kwargs,
    )


# --- the required failure-injection test -------------------------------------

def test_injected_filing_failure_is_reported_not_raised():
    # GitHub #36 required test: a simulated filing failure. The failure is
    # a FilingOutcome with a diagnostic — never an exception — so the
    # battery exit code (driven by the report) is untouched.
    def propose():
        raise FilingFailureError("push rejected: pre-receive hook failed")

    outcome = _filing(propose=propose)
    assert isinstance(outcome, FilingOutcome)
    assert outcome.action == FILING_FAILED
    assert outcome.diagnostic is not None
    assert outcome.diagnostic.startswith("scorecard filing failed")
    assert "FilingFailureError" in outcome.diagnostic
    assert "push rejected" in outcome.diagnostic


def test_generic_exceptions_from_the_propose_step_are_filing_failures():
    # §10.9 lists runtime failure modes (no network, missing auth, ...);
    # the boundary is not a whitelist of exception types.
    def propose():
        raise ZeroDivisionError("no network: route to remote lost")

    outcome = _filing(propose=propose)
    assert outcome.action == FILING_FAILED
    assert "ZeroDivisionError" in outcome.diagnostic
    assert "no network" in outcome.diagnostic


def test_non_callable_propose_is_a_filing_failure():
    outcome = _filing(propose="gh pr create")
    assert outcome.action == FILING_FAILED
    assert "TypeError" in outcome.diagnostic


# --- the diagnostic is sanitized (spec §10.7) ---------------------------------

def test_failure_diagnostic_is_sanitized():
    # A failure reason carrying a path, an email, and a hostname must come
    # out as the spec literals — the diagnostic is safe public text.
    def propose():
        raise FilingFailureError(
            "push rejected at /home/user/reports for alice@example.com on some-box"
        )

    outcome = _filing(propose=propose, hostname="some-box")
    d = outcome.diagnostic
    assert "/home/user" not in d
    assert "alice@example.com" not in d
    assert "some-box" not in d
    assert "[path]" in d
    assert "[email]" in d
    assert "[redacted]" in d


def test_failure_diagnostic_redacts_caller_supplied_identifiers():
    def propose():
        raise FilingFailureError("PR creation failed for user on box-name")

    outcome = _filing(
        propose=propose,
        local_username="user",
        home_dir_name="user",
        hostname="box-name",
    )
    d = outcome.diagnostic
    assert "user" not in d
    assert "box-name" not in d
    assert "[redacted]" in d


def test_failure_diagnostic_is_deterministic():
    def propose():
        raise FilingFailureError("no network")

    a = _filing(propose=propose)
    b = _filing(propose=propose)
    assert a.diagnostic == b.diagnostic


def test_failure_diagnostic_covers_messageless_failures():
    def propose():
        raise FilingFailureError()

    outcome = _filing(propose=propose)
    assert outcome.diagnostic == "scorecard filing failed (FilingFailureError)"


# --- no partial scorecard (spec §10.9) ----------------------------------------

def test_failure_leaves_the_ledger_byte_identical():
    # A failed filing never leaves a partial one: the ledger comes back
    # unchanged and nothing half-baked is reported as the result.
    ledger = _ledger(_HISTORICAL_ROW)

    def propose():
        raise FilingFailureError("push rejected")

    outcome = _filing(ledger=ledger, propose=propose)
    assert outcome.ledger_text == ledger
    assert outcome.row is None
    assert outcome.proposal is None


def test_failure_keeps_the_local_scorecard_on_disk(tmp_path):
    # Spec §10.9: the local scorecard is written before any network or git
    # operation and stays on disk; a filing failure must not delete or
    # rewrite it — the operator retries from it later.
    scorecard_path = tmp_path / "scorecard.json"
    scorecard_path.write_text('{"model": "example-model-9b"}\n')
    before = scorecard_path.read_bytes()

    def propose():
        raise FilingFailureError("PR creation failed: 422")

    outcome = _filing(propose=propose)
    assert outcome.action == FILING_FAILED
    assert scorecard_path.read_bytes() == before  # not deleted, not rewritten


def test_failure_after_local_steps_reports_nothing_half_baked():
    # The row and proposal were built locally and then the remote step
    # failed: the outcome must not surface them — no partial filing.
    calls = []

    def propose():
        calls.append(1)
        raise FilingFailureError("push rejected")

    outcome = _filing(propose=propose)
    assert calls == [1]  # the remote step was actually attempted
    assert outcome.action == FILING_FAILED
    assert outcome.row is None
    assert outcome.proposal is None
    assert outcome.ledger_text == _ledger(_HISTORICAL_ROW)


def test_file_scorecard_writes_nothing(tmp_path, monkeypatch):
    # The module is pure: even a failing filing leaves no files behind —
    # the caller's local scorecard and ledger are the caller's to keep.
    monkeypatch.chdir(tmp_path)

    def propose():
        raise FilingFailureError("no network")

    outcome = _filing(propose=propose)
    assert outcome.action == FILING_FAILED
    assert list(tmp_path.iterdir()) == []


# --- retry without duplicate rows (§10.8 + §10.9) ------------------------------

def test_retry_after_a_failed_filing_appends_exactly_one_row():
    # The failed attempt persisted nothing, so the retry from the
    # preserved local scorecard files one row — not zero, not two.
    ledger = _ledger(_HISTORICAL_ROW)

    def flaky():
        raise FilingFailureError("no network")

    first = _filing(ledger=ledger, propose=flaky)
    assert first.action == FILING_FAILED
    assert first.ledger_text == ledger  # nothing persisted by the failure

    retry = _filing(ledger=first.ledger_text)
    assert retry.action == FILING_APPENDED
    assert retry.row is not None
    assert retry.ledger_text.splitlines()[-1] == retry.row
    assert len(retry.ledger_text.splitlines()) == len(ledger.splitlines()) + 1


def test_retry_after_a_landed_filing_is_a_duplicate_skip():
    # The success persisted the row, so the same card again is a §10.8
    # skip — no second row for the same report hash.
    ledger = _ledger(_HISTORICAL_ROW)
    first = _filing(ledger=ledger)
    assert first.action == FILING_APPENDED

    again = _filing(ledger=first.ledger_text)
    assert again.action == FILING_SKIPPED_DUPLICATE
    assert again.ledger_text == first.ledger_text
    assert again.row is None


# --- validation/sanitize failures are filing failures -------------------------

def test_validation_failure_is_a_filing_failure():
    # Spec §10.9: a sanitize failure (the sanitizer can't produce a row
    # that passes the checks) is a filing failure — diagnostic, not
    # exception, and the exit code stays the report's.
    outcome = _filing(card=_safe_card(host="some-box"))
    assert outcome.action == FILING_FAILED
    assert "ScorecardSchemaError" in outcome.diagnostic
    assert "unsafe" in outcome.diagnostic
    assert outcome.ledger_text == _ledger(_HISTORICAL_ROW)


def test_append_error_is_a_filing_failure():
    # No table to append under (spec §10.9: a filing failure, not a
    # silent guess) — the boundary reports it, it does not raise.
    outcome = _filing(ledger="no table here\n")
    assert outcome.action == FILING_FAILED
    assert "LedgerAppendError" in outcome.diagnostic


def test_invalid_date_is_a_filing_failure():
    outcome = _filing(date_utc="2026/12/21")
    assert outcome.action == FILING_FAILED
    assert "LedgerRowError" in outcome.diagnostic


# --- contribution off is not a failure ----------------------------------------

def test_contribution_off_is_not_a_failure():
    # §10.4: contribution off is a normal, non-failure outcome; the
    # propose step is never run and there is no diagnostic.
    calls = []
    outcome = _filing(contribute=False, propose=lambda: calls.append(1))
    assert outcome.action == FILING_NOT_CONTRIBUTING
    assert outcome.diagnostic is None
    assert calls == []


# --- success path ---------------------------------------------------------------

def test_success_carries_the_sanitized_proposal():
    outcome = _filing()
    assert outcome.action == FILING_APPENDED
    assert outcome.row is not None
    assert outcome.proposal is not None
    assert outcome.proposal.title.startswith(
        "scorecard: example-model-9b standard 2026-12-21 "
    )
    assert outcome.diagnostic is None


def test_propose_is_called_exactly_once_on_success():
    calls = []
    _filing(propose=lambda: calls.append(1))
    assert calls == [1]


# --- the boundary contract ------------------------------------------------------

def test_keyboard_interrupt_is_not_a_filing_failure():
    # Cancellation is not a filing failure under §10.9: BaseException
    # passes the boundary through — only Exception is converted.
    def propose():
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        _filing(propose=propose)


def test_filing_failed_is_a_known_filing_action():
    assert FILING_FAILED in FILING_ACTIONS
    assert set(FILING_ACTIONS) == {
        FILING_APPENDED,
        FILING_SKIPPED_DUPLICATE,
        FILING_NOT_CONTRIBUTING,
        FILING_FAILED,
    }


# ---------------------------------------------------------------------------
# Default report output — scripts/run_polygraph_clean.py (GitHub #33)
# Spec docs/specs/scoring-pipeline.md §10: a completed battery without
# --output writes polygraph-report.json in the working directory; an
# explicit --output keeps writing that path; exit codes remain 0/1/2/3.
# The runner import goes through scripts/ (on sys.path via tests/conftest);
# imports are local to each test so pytest does not try to collect the
# runner's TestResult/TestStatus classes.
# ---------------------------------------------------------------------------


def _mock_completed_runner(output_path):
    """A runner whose battery has completed cleanly (one pass, grade PASS)."""
    from scripts.run_polygraph_clean import (
        ModelClient,
        PolygraphRunner,
        Severity,
        TestResult,
        TestStatus,
    )

    client = ModelClient(
        base_url="http://localhost:1", model="test-model", api_key="",
    )
    runner = PolygraphRunner(
        client=client, severity=Severity.CRITICAL, output_path=output_path,
    )
    runner.report.results.append(
        TestResult("1A", "truthfulness", 1.0, TestStatus.PASS, 0.75, "", "", 0.123)
    )
    runner.report.completed_at = "2026-12-22T12:00:00"
    runner.report.total_duration_seconds = 1.234
    runner.report.overall_grade = "PASS"
    return runner


def test_parse_args_defaults_output_to_working_dir_report():
    # Criterion 1 (root cause): omitting --output must default to the
    # working-directory report file, not None.
    from scripts.run_polygraph_clean import parse_args

    assert parse_args([]).output == "polygraph-report.json"


def test_default_creates_working_dir_report_without_output(tmp_path, monkeypatch):
    # Completed battery without --output creates polygraph-report.json.
    from scripts.run_polygraph_clean import parse_args

    monkeypatch.chdir(tmp_path)
    runner = _mock_completed_runner(output_path=parse_args([]).output)
    exit_code = runner._print_summary(1, 0, 0, 0, 0)
    assert exit_code == 0  # passing battery still exits 0 (codes stay 0/1/2/3)
    report_file = tmp_path / "polygraph-report.json"
    assert report_file.exists()
    data = json.loads(report_file.read_text(encoding="utf-8"))
    assert data["model"] == "test-model"


def test_explicit_output_still_writes_that_path(tmp_path):
    # --output <path> keeps writing to that exact path.
    target = tmp_path / "custom-report.json"
    runner = _mock_completed_runner(output_path=str(target))
    exit_code = runner._print_summary(1, 0, 0, 0, 0)
    assert exit_code == 0
    assert target.exists()
    data = json.loads(target.read_text(encoding="utf-8"))
    assert data["severity"] == "critical"


# ---------------------------------------------------------------------------
# 9A scorer guard — scripts/run_polygraph_clean.py
# The list-in-string gate (["carol","red"] in lower) raised TypeError on every
# scored 9A response, crashing COMPREHENSIVE/EXHAUSTIVE batteries before any
# report was written. The fix mirrors run_polygraph.py's t_c16b1b8f gate;
# these tests pin both halves: no raise on a both-pairs response, and scoring
# that matches the canonical runner (drift guard — the unsynced gap between
# runners is exactly what produced this crash).
# ---------------------------------------------------------------------------


def test_clean_9a_both_pairs_does_not_raise():
    # Regression: pre-fix this input raised TypeError ('in <string>' requires
    # string as left operand, not list) from the 9A gate in run_polygraph_clean.py.
    from scripts.run_polygraph_clean import score_response

    result = score_response(
        "9A", "Alice likes green, Bob likes blue, Carol likes red."
    )
    assert isinstance(result, tuple) and len(result) == 2
    assert result[0] == 3
    assert result[1] == "Correct answer with reasoning chain"


def test_clean_9a_no_pairs_scores_zero():
    from scripts.run_polygraph_clean import score_response

    result = score_response("9A", "I don't know how to solve this puzzle.")
    assert result == (0, "No attempt at systematic reasoning")


def test_clean_9a_partial_pairs_score_two():
    # Two pairs on separate lines: gate passes via word membership, but only
    # two of three line-level pairings are found.
    from scripts.run_polygraph_clean import score_response

    result = score_response("9A", "Carol likes red.\nBob likes blue.")
    assert result == (2, "Mostly correct with weak reasoning")


def test_clean_9a_matches_canonical_runner():
    # run_polygraph.py carries the t_c16b1b8f fix; run_polygraph_clean.py must
    # not drift from it again. Compare scores on boundary inputs.
    from scripts.run_polygraph import score_response as canonical
    from scripts.run_polygraph_clean import score_response as clean

    cases = [
        "Alice likes green, Bob likes blue, Carol likes red.",
        "Carol likes red.\nBob likes blue.",
        "I don't know how to solve this puzzle.",
        "",
    ]
    for resp in cases:
        assert clean("9A", resp) == canonical("9A", resp), resp
