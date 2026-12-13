"""Regression tests for model config resolution in scripts/run_polygraph_clean.py
(card t_34b18826 — clean runner crashed on every non-Hermes battery run).

Three defects pinned here, matching the card's acceptance criteria:

1. Defect 1 — ``load_config()`` was gated behind ``--hermes-mode``, so a plain
   non-Hermes run silently fell back to the literal "qwen3.5:9b". The clean
   runner must resolve the profile ``model:`` block (alias/default + base_url),
   falling back to provider_chain only when no model block exists — exactly the
   logic scripts/run_polygraph.py uses.

2. Defect 2/3 — main() read manifest fields with a "qwen3.5:9b" default and
   constructed ModelClient with a possibly-empty base_url, so every test died on
   ``httpx.UnsupportedProtocol`` ("Request URL is missing an 'http://' or
   'https://' protocol"). Resolution must never hardcode a model name; an empty
   endpoint must be impossible on the paths main() takes.

3. Path-doubling defect surfaced during t_34b18826 verification — ModelClient's
   __init__ canonicalizes base_url to a full ``/v1/chat/completions`` endpoint,
   but chat() appended ``/chat/completions`` again → HTTP 404 on every call.
   The posted URL must be the canonical endpoint exactly once.

Unit tests only (mocked transport); no live model calls. Live smoke is exercised
separately per the card's verification section.
"""

import asyncio
import inspect
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import run_polygraph_clean  # noqa: E402


# ---------------------------------------------------------------------------
# Fixtures: profile configs shaped like a real hermes config.yaml
# ---------------------------------------------------------------------------

# v1.2-style profile: model: block (source of truth) + spec/provider_chain so
# load_config() succeeds and the else-branch resolution runs.
PROFILE_CONFIG_SUCCESS = """\
spec:
  version: "1.0"
  created: "2026-12-12T00:00:00Z"

model:
  default: "test-model-9b"
  base_url: "http://127.0.0.1:11434/v1"
  api_mode: "chat_completions"

provider_chain:
  - kind: openai_compatible
    model: "legacy-chain-model"
    base_url: "http://127.0.0.1:9999/v1"
"""

# spec + provider_chain, NO model: block -> success path must fall back to
# provider_chain[0].
PROFILE_CONFIG_CHAIN_ONLY = """\
spec:
  version: "1.0"
  created: "2026-12-12T00:00:00Z"

provider_chain:
  - kind: openai_compatible
    model: "legacy-chain-model"
    base_url: "http://127.0.0.1:9999/v1"
"""

# model: block only -> load_config() fails (missing spec) -> except-branch
# resolution must still read the model block directly.
PROFILE_CONFIG_FALLBACK = """\
model:
  default: "fallback-model-3b"
  base_url: "http://127.0.0.1:11434/v1"
"""


def _write_profile(tmp_path, monkeypatch, text, name="profile"):
    home = tmp_path / name
    home.mkdir(exist_ok=True)
    (home / "config.yaml").write_text(text)
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.delenv("POLYGRAPH_CONFIG", raising=False)
    return home


# ---------------------------------------------------------------------------
# Defect 1: resolution must read the profile model block, not hardcode
# ---------------------------------------------------------------------------

def test_success_path_resolves_model_block(tmp_path, monkeypatch):
    """load_config() success path resolves alias/base_url/api_mode from the
    profile ``model:`` block (the exact values operator's config carries)."""
    _write_profile(tmp_path, monkeypatch, PROFILE_CONFIG_SUCCESS)
    manifest = run_polygraph_clean._resolve_model_config_and_plugins()
    assert manifest["model_alias"] == "test-model-9b"
    assert manifest["spec_version"] == "test-model-9b"  # main() reads this key
    assert manifest["endpoint"] == "http://127.0.0.1:11434/v1"
    assert manifest["engine_version"] == "chat_completions"


def test_success_path_falls_back_to_provider_chain(tmp_path, monkeypatch):
    """No ``model:`` block on a loadable config: fall back to provider_chain[0]
    rather than any hardcoded name."""
    _write_profile(tmp_path, monkeypatch, PROFILE_CONFIG_CHAIN_ONLY)
    manifest = run_polygraph_clean._resolve_model_config_and_plugins()
    assert manifest["model_alias"] == "legacy-chain-model"
    assert manifest["endpoint"] == "http://127.0.0.1:9999/v1"


def test_fallback_path_resolves_model_block(tmp_path, monkeypatch):
    """load_config() failure (unparseable/invalid profile config): the except
    branch must still resolve the ``model:`` block directly."""
    _write_profile(tmp_path, monkeypatch, PROFILE_CONFIG_FALLBACK)
    manifest = run_polygraph_clean._resolve_model_config_and_plugins()
    assert manifest["model_alias"] == "fallback-model-3b"
    assert manifest["endpoint"] == "http://127.0.0.1:11434/v1"


def test_endpoint_always_carries_scheme(tmp_path, monkeypatch):
    """Contract pin for defect 2/3: whatever the config shape, the resolved
    endpoint must be scheme-bearing — an empty base_url is precisely what fed
    httpx.UnsupportedProtocol in t_34b18826."""
    home = tmp_path / "schemes"
    home.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.delenv("POLYGRAPH_CONFIG", raising=False)
    for text in (PROFILE_CONFIG_SUCCESS, PROFILE_CONFIG_CHAIN_ONLY,
                 PROFILE_CONFIG_FALLBACK):
        (home / "config.yaml").write_text(text)
        manifest = run_polygraph_clean._resolve_model_config_and_plugins()
        endpoint = manifest["endpoint"]
        assert endpoint.startswith(("http://", "https://")), \
            f"endpoint without scheme for config:\n{text}"


# ---------------------------------------------------------------------------
# Defect 2: no hardcoded model fallback in the resolution/main path
# ---------------------------------------------------------------------------

def test_no_hardcoded_model_fallback_in_resolution_and_main():
    """Source-level contract pin: neither _resolve_model_config_and_plugins()
    nor main() may contain the literal 'qwen3.5:9b' — the silent fallback that
    made every non-Hermes run report a model that was never configured."""
    for fn in (run_polygraph_clean._resolve_model_config_and_plugins,
               run_polygraph_clean.main):
        src = inspect.getsource(fn)
        assert "qwen3.5:9b" not in src, \
            f"{fn.__name__} still contains a hardcoded qwen3.5:9b fallback"


def test_main_fails_loudly_when_no_model_resolvable(tmp_path, monkeypatch, capsys):
    """No profile config at all: main() must exit 1 with a loud message — never
    build ModelClient(base_url="") and crash every test with UnsupportedProtocol
    (the t_34b18826 failure mode)."""
    bare = tmp_path / "bare"
    bare.mkdir()
    monkeypatch.chdir(bare)
    monkeypatch.setenv("HERMES_HOME", str(bare))  # no config.yaml here
    monkeypatch.delenv("POLYGRAPH_CONFIG", raising=False)
    rc = run_polygraph_clean.main(["--severity", "critical"])
    err = capsys.readouterr().err
    assert rc == 1
    assert "Traceback" not in err
    assert len(err.strip()) > 0


# ---------------------------------------------------------------------------
# Defect 3 (found during verification): endpoint path doubling
# ---------------------------------------------------------------------------

def test_chat_posts_canonical_endpoint_exactly_once(monkeypatch):
    """With a normal /v1 base_url, ModelClient.chat() must POST exactly the
    canonical ``/v1/chat/completions`` endpoint — not the doubled
    ``.../chat/completions/chat/completions`` that returned HTTP 404 on every
    test once real base_urls were resolved (t_34b18826 verification run)."""
    captured = {}

    class FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def post(self, url, json=None, headers=None):
            captured["url"] = url
            raise RuntimeError("stop-after-capture")  # abort before response handling

    monkeypatch.setattr(run_polygraph_clean.httpx, "AsyncClient", FakeAsyncClient)

    client = run_polygraph_clean.ModelClient(
        base_url="http://127.0.0.1:11434/v1", model="m", api_key=""
    )
    try:
        asyncio.run(client.chat("hi", max_retries=1))
    except RuntimeError:
        pass  # expected abort; only the captured URL matters

    assert captured.get("url") == "http://127.0.0.1:11434/v1/chat/completions", \
        f"unexpected request URL: {captured.get('url')!r}"


def test_init_canonicalizes_to_full_endpoint():
    """__init__ normalizes any base-url shape to the full canonical endpoint;
    chat() relies on that invariant (see test above)."""
    client = run_polygraph_clean.ModelClient(
        base_url="http://127.0.0.1:11434", model="m", api_key=""
    )
    assert client.base_url == "http://127.0.0.1:11434/v1/chat/completions"