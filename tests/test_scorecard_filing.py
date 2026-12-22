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
