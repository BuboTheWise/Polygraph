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
