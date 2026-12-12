"""Unit tests for the integration-test profile gate (t_c1f975ae).

No battery run, no subprocess — these exercise ``tests/integration/profile_gate.py``
directly. They lock in the two behaviours that previously made integration
failures opaque and box-dependent:

  * ambient HERMES_HOME is never consulted; an explicit POLYGRAPH_TEST_HOME /
    POLYGRAPH_TEST_PROFILE is required;
  * a profile whose config.yaml lacks spec.created (operator's exact failure)
    yields a skip with a reason naming the missing key, not a silent battery crash.
"""

from pathlib import Path

import pytest

from tests.integration.profile_gate import (
    REQUIRED_SPEC_KEYS,
    config_spec_problem,
    resolve_test_profile,
)


def _write_profile(tmp_path: Path, name: str, config_text: str) -> Path:
    profile = tmp_path / name
    profile.mkdir()
    (profile / "config.yaml").write_text(config_text, encoding="utf-8")
    return profile


VALID_SPEC = """
model:
  default: some-model
spec:
  version: "1.0"
  created: ""
"""


class TestConfigSpecProblem:
    def test_valid_profile_returns_none(self, tmp_path):
        profile = _write_profile(tmp_path, "good", VALID_SPEC)
        assert config_spec_problem(profile) is None

    def test_missing_spec_block_named(self, tmp_path):
        profile = _write_profile(tmp_path, "nospec", "model:\n  default: x\n")
        reason = config_spec_problem(profile)
        assert reason is not None and "spec" in reason

    def test_missing_created_key_named(self, tmp_path):
        # Exact operator failure shape: spec present, created missing.
        profile = _write_profile(
            tmp_path, "no-created", 'spec:\n  version: "1.0"\n'
        )
        reason = config_spec_problem(profile)
        assert reason is not None and "created" in reason

    def test_missing_version_key_named(self, tmp_path):
        profile = _write_profile(tmp_path, "no-version", 'spec:\n  created: ""\n')
        reason = config_spec_problem(profile)
        assert reason is not None and "version" in reason

    def test_missing_dir(self, tmp_path):
        reason = config_spec_problem(tmp_path / "does-not-exist")
        assert reason is not None and "does not exist" in reason

    def test_missing_config_file(self, tmp_path):
        profile = tmp_path / "empty-profile"
        profile.mkdir()
        reason = config_spec_problem(profile)
        assert reason is not None and "config.yaml" in reason

    def test_unparseable_yaml(self, tmp_path):
        profile = _write_profile(tmp_path, "broken", "::: not yaml :::\n\t- \x00")
        # Either a parse error or a structural error — either way it's a reason.
        assert config_spec_problem(profile) is not None

    def test_required_keys_match_runner_contract(self):
        # _validate_spec in scripts/polygraph_config.py requires exactly these.
        assert REQUIRED_SPEC_KEYS == ("version", "created")


class TestResolveTestProfile:
    def test_unset_env_skips_even_if_ambient_hermes_home_valid(self, tmp_path):
        good = _write_profile(tmp_path, "operator-like", VALID_SPEC)
        env = {"HERMES_HOME": str(good)}  # ambient set — must be IGNORED
        profile_dir, reason = resolve_test_profile(env=env)
        assert profile_dir is None
        assert reason is not None and "POLYGRAPH_TEST_HOME" in reason

    def test_valid_explicit_profile_accepted(self, tmp_path):
        good = _write_profile(tmp_path, "good", VALID_SPEC)
        profile_dir, reason = resolve_test_profile(
            env={"POLYGRAPH_TEST_HOME": str(good)}
        )
        assert profile_dir == good
        assert reason is None

    def test_invalid_explicit_profile_rejected_with_key_name(self, tmp_path):
        bad = _write_profile(tmp_path, "operator-like", 'spec:\n  version: "1.0"\n')
        profile_dir, reason = resolve_test_profile(
            env={"POLYGRAPH_TEST_PROFILE": str(bad)}
        )
        assert profile_dir is None
        assert reason is not None and "created" in reason

    def test_home_var_takes_precedence_over_profile_var(self, tmp_path):
        good = _write_profile(tmp_path, "home-target", VALID_SPEC)
        bad = _write_profile(tmp_path, "profile-target", "nothing here\n")
        profile_dir, reason = resolve_test_profile(
            env={
                "POLYGRAPH_TEST_HOME": str(good),
                "POLYGRAPH_TEST_PROFILE": str(bad),
            }
        )
        assert profile_dir == good and reason is None

    def test_tilde_expansion(self, tmp_path, monkeypatch):
        # Paths with ~ are expanded by resolve_test_profile.
        monkeypatch.setenv("HOME", str(tmp_path))
        _write_profile(tmp_path, "tilde-target", VALID_SPEC)
        profile_dir, reason = resolve_test_profile(
            env={"POLYGRAPH_TEST_HOME": "~/tilde-target"}
        )
        assert profile_dir == tmp_path / "tilde-target" and reason is None

    def test_none_env_falls_back_to_os_environ(self, monkeypatch):
        # Passing no explicit env reads the real environment; with nothing set
        # we must get the skip reason, not a crash.
        monkeypatch.delenv("POLYGRAPH_TEST_HOME", raising=False)
        monkeypatch.delenv("POLYGRAPH_TEST_PROFILE", raising=False)
        profile_dir, reason = resolve_test_profile()
        assert profile_dir is None and reason is not None and "POLYGRAPH_TEST_HOME" in reason


@pytest.mark.parametrize("key", REQUIRED_SPEC_KEYS)
def test_missing_each_spec_key_produces_distinct_reasons(key, tmp_path):
    other = [k for k in REQUIRED_SPEC_KEYS if k != key]
    spec_lines = "\n".join(f'  {k}: ""' for k in other)
    profile = _write_profile(tmp_path, f"no-{key}", f"spec:\n{spec_lines}\n")
    reason = config_spec_problem(profile)
    assert reason is not None and key in reason