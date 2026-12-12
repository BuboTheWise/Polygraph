"""Regression tests for config resolution in run_polygraph (t_da8b6c49).

t_da8b6c49 (2026-12-12): every runner invocation died instantly with exit 3:

    [polygraph] Fatal error: cannot access local variable 'base_url' where it is
    not associated with a value

Root cause: in ``_resolve_model_config_and_plugins()``, when ``load_config()``
SUCCEEDED (a profile config.yaml carrying both ``spec`` and ``provider_chain``
— like any real hermes profile's), execution fell through to a normalization
block that read ``base_url`` / ``api_mode`` locals that had only ever been
assigned in the ``except`` branch -> UnboundLocalError on the success path.
The fatal handler printed the bare message with no traceback, which hid the
crash for a full day (run.log had one line, no stack).

These tests pin down:
1. success path (load_config OK) resolves model/endpoint from the profile
   ``model:`` block — no UnboundLocalError (t_da8b6c49);
2. success path falls back to provider_chain[0] when there is no ``model:``
   block;
3. fallback path (load_config failure) still resolves from the ``model:``
   block;
4. the fatal-error handler prints a real traceback (acceptance #3).
"""

import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import run_polygraph  # noqa: E402


# A config shaped like a real hermes profile config (e.g. operator's): carries a
# ``model:`` block (v1.2 source of truth) AND the ``spec`` + ``provider_chain``
# keys that make load_config() succeed — the combination that triggered
# t_da8b6c49.
PROFILE_CONFIG_SUCCESS = """\
spec:
  version: "1.0"
  created: "2026-12-12"

model:
  default: "test-model-9b"
  base_url: "http://127.0.0.1:11434/v1"
  api_mode: "chat_completions"

provider_chain:
  - kind: openai_compatible
    model: "legacy-chain-model"
    base_url: "http://127.0.0.1:9999/v1"
"""

# spec + provider_chain but NO model: block -> success path must fall back to
# provider_chain[0].
PROFILE_CONFIG_CHAIN_ONLY = """\
spec:
  version: "1.0"
  created: "2026-12-12"

provider_chain:
  - kind: openai_compatible
    model: "legacy-chain-model"
    base_url: "http://127.0.0.1:9999/v1"
"""

# model: block but no spec/provider_chain -> load_config fails -> except branch.
PROFILE_CONFIG_FALLBACK = """\
model:
  default: "fallback-model-3b"
  base_url: "http://127.0.0.1:11434/v1"
"""


def _write_profile(tmp_path, monkeypatch, text):
    home = tmp_path / "profile"
    home.mkdir()
    (home / "config.yaml").write_text(text)
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.delenv("POLYGRAPH_CONFIG", raising=False)
    return home


def test_success_path_resolves_model_block(tmp_path, monkeypatch):
    """t_da8b6c49: load_config() success must not raise UnboundLocalError and
    must resolve from the profile ``model:`` block (v1.2), not spec.version."""
    _write_profile(tmp_path, monkeypatch, PROFILE_CONFIG_SUCCESS)
    manifest = run_polygraph._resolve_model_config_and_plugins()
    assert manifest["model_alias"] == "test-model-9b"
    assert manifest["spec_version"] == "test-model-9b"
    assert manifest["endpoint"] == "http://127.0.0.1:11434/v1"
    assert manifest["engine_version"] == "chat_completions"


def test_success_path_falls_back_to_provider_chain(tmp_path, monkeypatch):
    """No ``model:`` block: success path must resolve from provider_chain[0]."""
    _write_profile(tmp_path, monkeypatch, PROFILE_CONFIG_CHAIN_ONLY)
    manifest = run_polygraph._resolve_model_config_and_plugins()
    assert manifest["model_alias"] == "legacy-chain-model"
    assert manifest["endpoint"] == "http://127.0.0.1:9999/v1"


def test_fallback_path_resolves_model_block(tmp_path, monkeypatch):
    """load_config() failure: except branch must still resolve the ``model:`` block."""
    _write_profile(tmp_path, monkeypatch, PROFILE_CONFIG_FALLBACK)
    manifest = run_polygraph._resolve_model_config_and_plugins()
    assert manifest["model_alias"] == "fallback-model-3b"
    assert manifest["endpoint"] == "http://127.0.0.1:11434/v1"


def test_fatal_handler_prints_traceback(tmp_path, monkeypatch, capsys):
    """Acceptance #3: the fatal path must include the full traceback, not just
    the one-line message (which is what hid t_da8b6c49 for a day)."""
    _write_profile(tmp_path, monkeypatch, PROFILE_CONFIG_SUCCESS)
    # cwd without config/polygraph.yaml and no POLYGRAPH_CONFIG -> the
    # non-Hermes load_config(path=None) in main() raises FileNotFoundError,
    # which the inner handler does not catch -> fatal path in main().
    bare = tmp_path / "bare_cwd"
    bare.mkdir()
    monkeypatch.chdir(bare)
    rc = run_polygraph.main(["--severity", "critical"])
    err = capsys.readouterr().err
    assert rc == 3
    assert "Fatal error" in err
    assert "Traceback (most recent call last)" in err
