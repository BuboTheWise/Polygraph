"""Model-agnostic identity: detect, record, never pick a model or host."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts.model_identity import (
    ModelIdentityError,
    detect_model_from_endpoint,
    host_from_url,
    resolve_model_identity,
)
import run_polygraph
import run_polygraph_clean


PROFILE_OK = """\
model:
  default: "agent-selected-model"
  base_url: "http://agent-host.example:8080/v1"
  api_mode: "chat_completions"
"""

PROFILE_URL_ONLY = """\
model:
  base_url: "http://agent-host.example:8080/v1"
  api_mode: "chat_completions"
"""

PROFILE_NO_URL = """\
model:
  default: "agent-selected-model"
"""


def _write_profile(tmp_path, monkeypatch, text: str) -> Path:
    home = tmp_path / "profile"
    home.mkdir()
    (home / "config.yaml").write_text(text)
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.delenv("POLYGRAPH_CONFIG", raising=False)
    return home


def test_resolve_reads_profile_model_and_host(tmp_path):
    home = tmp_path / "profile"
    home.mkdir()
    (home / "config.yaml").write_text(PROFILE_OK)
    identity = resolve_model_identity(home / "config.yaml")
    assert identity.model_id == "agent-selected-model"
    assert identity.base_url == "http://agent-host.example:8080/v1"
    assert identity.host == "agent-host.example:8080"
    assert identity.source == "profile"


def test_missing_endpoint_fails_closed(tmp_path):
    home = tmp_path / "profile"
    home.mkdir()
    (home / "config.yaml").write_text(PROFILE_NO_URL)
    with pytest.raises(ModelIdentityError, match="base_url|endpoint|host"):
        resolve_model_identity(home / "config.yaml")


def test_missing_model_without_probe_fails_closed(tmp_path):
    home = tmp_path / "profile"
    home.mkdir()
    (home / "config.yaml").write_text(PROFILE_URL_ONLY)
    with pytest.raises(ModelIdentityError, match="will not pick a model"):
        resolve_model_identity(home / "config.yaml", probe_endpoint=False)


def test_detect_from_ollama_ps_single_loaded_model():
    def getter(url: str):
        assert url == "http://agent-host.example:8080/api/ps"
        return {"models": [{"name": "currently-loaded"}]}

    assert detect_model_from_endpoint(
        "http://agent-host.example:8080/v1", getter=getter
    ) == "currently-loaded"


def test_detect_refuses_to_pick_among_multiple_loaded_models():
    def getter(url: str):
        return {"models": [{"name": "model-a"}, {"name": "model-b"}]}

    with pytest.raises(ModelIdentityError, match="will not pick"):
        detect_model_from_endpoint("http://agent-host.example:8080/v1", getter=getter)


def test_detect_falls_back_to_openai_models_when_one_is_listed():
    def getter(url: str):
        if url.endswith("/api/ps"):
            raise RuntimeError("not ollama")
        assert url.endswith("/v1/models")
        return {"data": [{"id": "openai-compat-model"}]}

    assert detect_model_from_endpoint(
        "http://agent-host.example:8080/v1", getter=getter
    ) == "openai-compat-model"


def test_resolve_probes_same_endpoint_when_model_id_missing(tmp_path):
    home = tmp_path / "profile"
    home.mkdir()
    (home / "config.yaml").write_text(PROFILE_URL_ONLY)

    def getter(url: str):
        assert "agent-host.example:8080" in url
        return {"models": [{"name": "currently-loaded"}]}

    identity = resolve_model_identity(home / "config.yaml", getter=getter)
    assert identity.model_id == "currently-loaded"
    assert identity.source == "endpoint"
    assert identity.host == "agent-host.example:8080"


def test_runners_resolve_profile_identity(tmp_path, monkeypatch):
    _write_profile(tmp_path, monkeypatch, PROFILE_OK)
    for runner in (run_polygraph, run_polygraph_clean):
        manifest = runner._resolve_model_config_and_plugins()
        assert manifest["model_alias"] == "agent-selected-model"
        assert manifest["endpoint"] == "http://agent-host.example:8080/v1"
        assert manifest["host"] == "agent-host.example:8080"


def test_runners_fail_when_profile_has_no_model(tmp_path, monkeypatch):
    _write_profile(tmp_path, monkeypatch, PROFILE_URL_ONLY)

    def _no_model(url, timeout=3.0):
        raise RuntimeError("no model advertised")

    monkeypatch.setattr("scripts.model_identity._http_get_json", _no_model)
    for runner in (run_polygraph, run_polygraph_clean):
        with pytest.raises(RuntimeError, match="model|endpoint|profile"):
            runner._resolve_model_config_and_plugins()


def test_chat_payload_never_pins_or_loads_a_different_model(monkeypatch):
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
            captured["json"] = json
            raise RuntimeError("stop-after-capture")

    monkeypatch.setattr(run_polygraph.httpx, "AsyncClient", FakeAsyncClient)
    client = run_polygraph.ModelClient(
        base_url="http://agent-host.example:8080/v1",
        model="agent-selected-model",
        api_key="",
    )
    import asyncio
    try:
        asyncio.run(client.chat("hi", max_retries=1))
    except RuntimeError:
        pass

    assert captured["url"] == "http://agent-host.example:8080/v1/chat/completions"
    assert captured["json"]["model"] == "agent-selected-model"
    assert "keep_alive" not in captured["json"]
    assert "/api/generate" not in captured["url"]


def test_report_records_model_host_and_endpoint():
    client = run_polygraph.ModelClient(
        base_url="http://agent-host.example:8080/v1",
        model="agent-selected-model",
        api_key="",
    )
    runner = run_polygraph.PolygraphRunner(
        client=client,
        severity=run_polygraph.Severity.CRITICAL,
    )
    report = run_polygraph._serialize_report(runner.report)
    assert report["model"] == "agent-selected-model"
    assert report["host"] == "agent-host.example:8080"
    assert report["endpoint"].endswith("/v1/chat/completions")


def test_host_from_url():
    assert host_from_url("http://agent-host.example:8080/v1") == "agent-host.example:8080"


def test_model_client_rejects_empty_model():
    with pytest.raises(ValueError, match="never picks a default model"):
        run_polygraph.ModelClient(
            base_url="http://agent-host.example:8080/v1",
            model="",
            api_key="",
        )
