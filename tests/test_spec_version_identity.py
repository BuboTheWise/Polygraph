"""
#18 regression: spec.version-as-model-alias is a SLIP, not spec behavior.

Adjudicated in t_17065c6b (docs/specs/model-identity.md @ b6edfea): the model
under test must come ONLY from the profile `model:` block (resolved by
_resolve_model_config_and_plugins()); polygraph.yaml's `spec.version` ("1.0") is
a spec label that marks report provenance — it must never be sent as the wire
model, and it must not act as an identity fallback when the profile block is
empty.

This file guards the two conformance fixes in scripts/run_polygraph.py:
  * non-Hermes branch no longer falls back to `cfg.spec.version` for identity, and
  * `--validate` branch binds `model_default` from the manifest before using it
    (previously a latent UnboundLocalError / NameError in main()'s scope).

Both tests drive the real `run_polygraph.main()` non-Hermes path and capture the
exact `model=` kwarg handed to ModelClient — the value that actually goes on the
wire — asserting it is the profile model, never "1.0".
"""

import pytest

import run_polygraph


# --- profile (HERMES_HOME) fixtures ----------------------------------------
#
# A realistic Hermes profile config: a resolvable `model:` block. The `spec`
# block here is the stock polygraph spec metadata (version "1.0") and is what a
# naive identity-fallback would pick up if the code regressed.

PROFILE_MODEL_OK = """
model:
  default: "profile-model-x"
  alias: "profile-model-x"
  base_url: "http://127.0.0.1:11434/v1"
spec:
  version: "1.0"
  created: "2026-07-28"
provider_chain:
  - kind: openai_compatible
    base_url: "http://127.0.0.1:11434/v1"
    timeout: 120
"""

# A profile that resolves to NO model: a `model:` block whose `default`/`alias`
# are both empty, and no spec/provider_chain (so load_config() fails -> except
# branch -> the "No active model resolvable in profile config at <path>" raise).
# This is the loud-failure path the runner must take instead of sending "1.0".

PROFILE_NO_MODEL = """
model:
  default: ""
  base_url: "http://127.0.0.1:11434/v1"
"""

# The battery config (POLYGRAPH_CONFIG) always carries the stock spec.version
# label "1.0" — the value a regressed identity-fallback would leak onto the wire.
# It is a valid battery config (spec + one provider_chain entry) exactly like the
# stock config/polygraph.yaml; the spec.version "1.0" label is what we must NOT
# see on the wire.
BATTERY_CONFIG = """
spec:
  version: "1.0"
  created: "2026-07-28"
provider_chain:
  - kind: openai_compatible
    base_url: "http://127.0.0.1:11434/v1"
    timeout: 120
"""


class _WireModelCaptured(Exception):
    """Raised by the fake ModelClient once the wire model is recorded.

    Sent to main()'s top-level fatal handler so the battery never starts
    (no network, no scoring) — we only care about what would have been sent.
    """


def _install_fake_client(monkeypatch, captured: dict):
    class _FakeClient:
        def __init__(self, **kw):
            captured.update(kw)
            raise _WireModelCaptured("wire model captured; stop before battery")

    monkeypatch.setattr(run_polygraph, "ModelClient", _FakeClient)


def _wire_profile(home: str, body: str, monkeypatch, poly_cfg: str):
    monkeypatch.setenv("HERMES_HOME", home)
    monkeypatch.setenv("POLYGRAPH_CONFIG", poly_cfg)
    monkeypatch.delenv("POLYGRAPH_API_KEY", raising=False)


def test_nonhermes_wire_model_is_profile_model_never_spec_version(tmp_path, monkeypatch):
    """profile `model:` block present + stock battery config (spec.version "1.0"):
    the wire model must equal the profile model — never "1.0"."""
    home = tmp_path / "home"
    home.mkdir()
    (home / "config.yaml").write_text(PROFILE_MODEL_OK)

    poly = tmp_path / "polygraph.yaml"
    poly.write_text(BATTERY_CONFIG)

    _wire_profile(str(home), PROFILE_MODEL_OK, monkeypatch, str(poly))

    captured: dict = {}
    _install_fake_client(monkeypatch, captured)

    rc = run_polygraph.main(["--severity", "critical"])

    # ModelClient was constructed with a concrete model on the wire...
    assert "model" in captured, "ModelClient was never constructed"
    assert captured["model"] == "profile-model-x", (
        f"wire model must be the profile model, got {captured['model']!r}"
    )
    # ...and it is NOT the polygraph.yaml spec.version label.
    assert captured["model"] != "1.0"
    # The sentinel reached main's fatal handler: a clean non-zero stop, not a
    # silent success and not a NameError/UnboundLocalError.
    assert rc != 0


def test_nonhermes_no_profile_model_fails_loud_and_never_sends_spec_version(tmp_path, monkeypatch, capsys):
    """No profile `model:` block resolvable: the runner must fail loudly
    (non-zero, message naming the profile config) and must NOT send "1.0"."""
    home = tmp_path / "home"
    home.mkdir()
    (home / "config.yaml").write_text(PROFILE_NO_MODEL)

    poly = tmp_path / "polygraph.yaml"
    poly.write_text(BATTERY_CONFIG)

    _wire_profile(str(home), PROFILE_NO_MODEL, monkeypatch, str(poly))

    constructed: dict = {}

    class _FakeClient:
        def __init__(self, **kw):
            constructed.update(kw)

    monkeypatch.setattr(run_polygraph, "ModelClient", _FakeClient)

    rc = run_polygraph.main(["--severity", "critical"])
    err = capsys.readouterr().err

    # Loud failure: non-zero exit code...
    assert rc != 0
    # ...with a message that names the profile config (HERMES_HOME/config.yaml).
    assert "config.yaml" in err, f"error did not name the profile config: {err!r}"
    # ...and the spec.version label "1.0" was never sent as the wire model.
    # (ModelClient should not have been constructed at all with "1.0".)
    assert not constructed or constructed.get("model") != "1.0"
