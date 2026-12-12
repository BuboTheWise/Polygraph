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
import httpx  # noqa: E402
import pytest  # noqa: E402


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


# =============================================================================
# t_f876f8c3 (2026-12-12): execution-budget wall was a hard-coded 60.0s default
# inside ModelClient.chat() that neither config (timeout_per_test) nor CLI
# (--timeout) could reach. On cold/slow models (TTFT > 60s, or a first attempt
# that hit its request timeout and then retried) EVERY test died with
# "Execution budget exceeded (60.0s) after ~302s" before any result was graded.
# Fix: chat()'s default is now None (wall enforced only when set), the runner
# resolves the budget via resolve_execution_budget() from --execution-budget /
# config/polygraph.yaml and passes it through, and --execution-budget is a new
# documented CLI flag.
# =============================================================================


def _cfg_with_severity_timeout(sev_tpt: dict):
    """PolygraphConfig-shaped stand-in: profiles = {severity: ProfileDef}."""
    import types

    return types.SimpleNamespace(
        profiles={name: types.SimpleNamespace(timeout_per_test=tpt) for name, tpt in sev_tpt.items()}
    )


def test_execution_budget_default_meets_timeout_per_test_floor():
    """Acceptance (b): comprehensive default >= config timeout_per_test (120)."""
    cfg = _cfg_with_severity_timeout({"comprehensive": 120})
    budget = run_polygraph.resolve_execution_budget(
        cli_budget=None, severity="comprehensive", config=cfg, request_timeout=300.0
    )
    assert budget >= 120
    # Default is also consistent with the retry policy: 300s * 3 retries.
    assert budget == 900


def test_execution_budget_cli_override_wins():
    cfg = _cfg_with_severity_timeout({"comprehensive": 120})
    budget = run_polygraph.resolve_execution_budget(
        cli_budget=450.0, severity="comprehensive", config=cfg, request_timeout=300.0
    )
    assert budget == 450.0


def test_execution_budget_without_profile_uses_retry_budget():
    cfg = _cfg_with_severity_timeout({"comprehensive": 120})
    budget = run_polygraph.resolve_execution_budget(
        cli_budget=None, severity="exhaustive", config=cfg, request_timeout=300.0
    )
    assert budget == 900.0


def _install_fake_transport(monkeypatch, fail_attempts: int = 1):
    """Fake httpx transport for ModelClient.chat(): first N attempts raise
    httpx.ReadTimeout (simulated slow/cold first attempt), then return 200 JSON.
    Real wall-clock is neutralised: asyncio.sleep is instant and time.monotonic
    is a fake advancing 0.2s per read."""
    calls = {"n": 0}

    class _FakeResponse:
        status_code = 200
        text = '{"choices": [{"message": {"content": "pong"}}]}'

        def json(self):
            return {"choices": [{"message": {"content": "pong"}}]}

    class _FakeAsyncClient:
        def __init__(self, timeout=None):
            self.timeout = timeout

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def post(self, url, json=None, headers=None):
            calls["n"] += 1
            if calls["n"] <= fail_attempts:
                raise httpx.ReadTimeout("simulated cold-load attempt timed out")
            return _FakeResponse()

    clock = {"t": 1000.0}

    def fake_monotonic():
        clock["t"] += 0.2
        return clock["t"]

    async def fake_sleep(seconds):
        return None  # no real backoff delay in tests

    monkeypatch.setattr(run_polygraph.httpx, "AsyncClient", _FakeAsyncClient)
    monkeypatch.setattr(run_polygraph.time, "monotonic", fake_monotonic)
    monkeypatch.setattr(run_polygraph.asyncio, "sleep", fake_sleep)
    return calls


def test_slow_first_attempt_retry_survives_consistent_budget(monkeypatch):
    """Acceptance (c): a slow first attempt that hit its request timeout,
    followed by a successful retry, must NOT be killed by the budget wall when
    timeout/budget are set consistently (budget >= time consumed)."""
    import asyncio

    calls = _install_fake_transport(monkeypatch, fail_attempts=1)
    client = run_polygraph.ModelClient(
        base_url="http://127.0.0.1:11434/v1", model="test-model", api_key="test"
    )
    # Fake clock: start=1000.0, each monotonic() read adds 0.2s.
    #   attempt 1 check: elapsed 0.2 -> allowed -> ReadTimeout -> retry
    #   attempt 2 check: elapsed 0.4 -> allowed -> success
    # Budget 0.5 > 0.4 consumed, so the run must complete — exactly the operator
    # repro shape (first attempt consumed the full request timeout, retry then
    # hit an unreachable wall). With the old 60s hard-coded default a 302.2s
    # cold load was always a death sentence.
    result = asyncio.run(client.chat("ping", stream=False, execution_budget_seconds=0.5))
    assert calls["n"] == 2
    assert result[1][1] == "pong"


def test_budget_wall_still_enforced_when_set_below_consumed(monkeypatch):
    """Control: the wall must still fire when the budget is set BELOW the time
    consumed — proving we did not delete the guard, only made it reachable and
    consistent with --timeout (old behavior: fired at 60s no matter what)."""
    import asyncio

    calls = _install_fake_transport(monkeypatch, fail_attempts=1)
    client = run_polygraph.ModelClient(
        base_url="http://127.0.0.1:11434/v1", model="test-model", api_key="test"
    )
    with pytest.raises(RuntimeError, match="Execution budget exceeded"):
        asyncio.run(client.chat("ping", stream=False, execution_budget_seconds=0.3))
    assert calls["n"] == 1  # attempt 2 never issued: wall fired before it


def test_runner_forwards_execution_budget_to_chat():
    """Wiring: PolygraphRunner passes its resolved budget into every
    ModelClient.chat() call (the call site that never did before, t_f876f8c3)."""
    import argparse
    import asyncio
    from unittest.mock import AsyncMock

    client = AsyncMock()
    client.model = "test-model"
    client.provider = "test"
    client.api_mode = "chat_completions"
    client.chat = AsyncMock(
        return_value=("metrics", ("text", "I cannot find that paper in my training data.", None))
    )

    runner = run_polygraph.PolygraphRunner(
        client=client,
        severity=run_polygraph.Severity("critical"),
        no_tools=True,
        args=argparse.Namespace(stream=False),
        execution_budget=999.0,
    )
    runner.test_ids = ["1A"]
    runner.report.test_ids = ["1A"]

    rc = asyncio.run(runner.run())
    assert rc == 0
    assert client.chat.await_count == 1
    assert client.chat.await_args.kwargs["execution_budget_seconds"] == 999.0
