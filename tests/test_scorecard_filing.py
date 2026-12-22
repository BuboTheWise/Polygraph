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
