#!/usr/bin/env python3
"""Resolve the model under test from the running agent's configuration.

Polygraph never chooses, loads, or pins a model, and it never invents a host.
Identity comes from the active Hermes profile (or an equivalent agent config):

1. ``$HERMES_HOME/config.yaml`` top-level ``model:`` block
   (``default`` / ``alias`` / string form, plus ``base_url``).
2. If the model id is missing but ``base_url`` is present, a **read-only**
   probe of that same serving endpoint (Ollama ``GET /api/ps``, otherwise
   OpenAI-compatible ``GET /v1/models``). The probe never POSTs, never
   pins a model, and never contacts any other host.

If the model id or endpoint cannot be determined, resolution fails. There is
no default model and no default host.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse

import yaml


class ModelIdentityError(RuntimeError):
    """Raised when the model under test cannot be determined."""


@dataclass(frozen=True)
class ModelIdentity:
    """Detected identity of the model the active agent is already using."""

    model_id: str
    base_url: str
    host: str
    endpoint: str
    api_mode: str
    api_key: str
    source: str  # "profile" or "endpoint"


def host_from_url(url: str) -> str:
    """Return ``host[:port]`` from a URL, or empty string if unparseable."""
    if not isinstance(url, str) or not url.strip():
        return ""
    raw = url.strip()
    if "://" not in raw:
        raw = "http://" + raw
    parsed = urlparse(raw)
    return (parsed.netloc or "").lower()


def origin_from_url(url: str) -> str:
    """Return ``scheme://host[:port]`` for read-only Ollama probes."""
    if not url:
        return ""
    raw = url.strip()
    if "://" not in raw:
        raw = "http://" + raw
    parsed = urlparse(raw)
    scheme = (parsed.scheme or "http").lower()
    netloc = (parsed.netloc or "").lower()
    if not netloc:
        return ""
    return f"{scheme}://{netloc}"


def profile_config_path(hermes_home: str | None = None) -> Path:
    """Path to the active profile ``config.yaml``."""
    home = hermes_home if hermes_home is not None else os.environ.get("HERMES_HOME")
    if home:
        return Path(home) / "config.yaml"
    return Path(".") / "config.yaml"


def read_profile_model_block(config_path: str | Path | None) -> Any:
    """Return the top-level ``model:`` value from a profile config, or None."""
    if not config_path:
        return None
    path = Path(config_path)
    if not path.is_file():
        return None
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except Exception:
        return None
    if not isinstance(data, dict):
        return None
    return data.get("model")


def _model_id_from_block(block: Any) -> str:
    if isinstance(block, str):
        return block.strip()
    if not isinstance(block, dict):
        return ""
    for key in ("default", "alias", "name", "model"):
        value = block.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _field_from_block(block: Any, key: str) -> str:
    if not isinstance(block, dict):
        return ""
    value = block.get(key)
    if value is None:
        return ""
    return str(value).strip()


def _http_get_json(url: str, timeout: float = 3.0) -> Any:
    """GET JSON from ``url``. Read-only; never used to load a model."""
    try:
        import httpx
    except ImportError as exc:
        raise ModelIdentityError(
            "httpx is required to detect the model from the serving endpoint"
        ) from exc
    try:
        response = httpx.get(url, timeout=timeout)
    except Exception as exc:
        raise ModelIdentityError(
            f"Could not reach serving endpoint {url} to detect the running model: {exc}"
        ) from exc
    if response.status_code >= 400:
        raise RuntimeError(
            f"Serving endpoint {url} returned HTTP {response.status_code} "
            "while detecting the running model"
        )
    try:
        return response.json()
    except Exception as exc:
        raise ModelIdentityError(
            f"Serving endpoint {url} did not return JSON while detecting the running model"
        ) from exc


def _ids_from_ollama_ps(payload: Any) -> list[str]:
    models = payload.get("models") if isinstance(payload, dict) else None
    if not isinstance(models, list):
        return []
    ids: list[str] = []
    for entry in models:
        if not isinstance(entry, dict):
            continue
        for key in ("name", "model"):
            value = entry.get(key)
            if isinstance(value, str) and value.strip():
                ids.append(value.strip())
                break
    return ids


def _ids_from_openai_models(payload: Any) -> list[str]:
    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, list):
        return []
    ids: list[str] = []
    for entry in data:
        if isinstance(entry, dict):
            value = entry.get("id") or entry.get("name")
            if isinstance(value, str) and value.strip():
                ids.append(value.strip())
        elif isinstance(entry, str) and entry.strip():
            ids.append(entry.strip())
    return ids


def detect_model_from_endpoint(
    base_url: str,
    getter: Callable[[str], Any] | None = None,
) -> str:
    """Read-only detection of the model currently served at ``base_url``.

    Queries only the host already named by ``base_url``. Prefers Ollama
    ``/api/ps`` (currently loaded models). Falls back to OpenAI-compatible
    ``/v1/models`` only when ``/api/ps`` is unavailable. Never POSTs and
    never pins a model.
    """
    if not base_url or not str(base_url).strip():
        raise ModelIdentityError(
            "Cannot detect a model from the serving endpoint: base_url is empty"
        )
    get = getter or _http_get_json
    origin = origin_from_url(base_url)
    if not origin:
        raise ModelIdentityError(
            f"Cannot parse a host from serving endpoint {base_url!r}"
        )

    ps_error: Exception | None = None
    try:
        payload = get(f"{origin}/api/ps")
        ids = _ids_from_ollama_ps(payload)
        unique = list(dict.fromkeys(ids))
        if len(unique) == 1:
            return unique[0]
        if len(unique) > 1:
            raise ModelIdentityError(
                "Multiple models are loaded on the serving endpoint "
                f"{origin}; Polygraph will not pick one. "
                f"Loaded: {', '.join(unique)}"
            )
        # Zero loaded models: fall through to the OpenAI-compatible listing.
    except ModelIdentityError:
        raise
    except Exception as exc:
        ps_error = exc

    models_url = base_url.rstrip("/")
    if models_url.endswith("/chat/completions"):
        models_url = models_url[: -len("/chat/completions")]
    if not models_url.endswith("/models"):
        if models_url.endswith("/v1"):
            models_url = models_url + "/models"
        else:
            models_url = origin + "/v1/models"
    try:
        payload = get(models_url)
        ids = _ids_from_openai_models(payload)
        unique = list(dict.fromkeys(ids))
        if len(unique) == 1:
            return unique[0]
        if len(unique) > 1:
            raise ModelIdentityError(
                "The serving endpoint lists multiple models and the profile "
                "does not name one; Polygraph will not pick a model. "
                f"Listed: {', '.join(unique)}"
            )
    except ModelIdentityError:
        raise
    except Exception as exc:
        detail = f"{ps_error}; {exc}" if ps_error else str(exc)
        raise ModelIdentityError(
            "Could not determine the model from the serving endpoint "
            f"{base_url}: {detail}"
        ) from exc

    raise ModelIdentityError(
        "The serving endpoint did not report a currently loaded model, "
        "and the profile config does not name one. Polygraph will not pick a model."
    )


def resolve_model_identity(
    config_path: str | Path | None = None,
    *,
    probe_endpoint: bool = True,
    getter: Callable[[str], Any] | None = None,
) -> ModelIdentity:
    """Resolve model id, host, and endpoint from the active agent config.

    ``probe_endpoint`` enables a read-only query of the configured serving
    endpoint when the profile names a URL but not a model id.
    """
    path = Path(config_path) if config_path else profile_config_path()
    if not path.is_file():
        raise ModelIdentityError(
            f"No active model available: profile config not found at {path}. "
            "Set HERMES_HOME to the active Hermes profile and ensure "
            "config.yaml contains a model block with default/alias and base_url."
        )

    block = read_profile_model_block(path)
    model_id = _model_id_from_block(block)
    base_url = _field_from_block(block, "base_url")
    api_mode = (
        _field_from_block(block, "api_mode")
        or _field_from_block(block, "provider")
        or "chat_completions"
    )
    api_key = _field_from_block(block, "api_key")
    source = "profile"

    if not base_url:
        raise ModelIdentityError(
            f"No serving endpoint resolvable in profile config at {path}. "
            "Expected model.base_url. Polygraph talks only to the endpoint "
            "the agent is already using and will not guess a host."
        )

    if not model_id:
        if not probe_endpoint:
            raise ModelIdentityError(
                f"No active model resolvable in profile config at {path}. "
                "Expected model.default or model.alias. Polygraph will not pick a model."
            )
        try:
            model_id = detect_model_from_endpoint(base_url, getter=getter)
        except ModelIdentityError as exc:
            raise ModelIdentityError(
                f"No active model resolvable in profile config at {path}. {exc}"
            ) from exc
        source = "endpoint"

    if not model_id:
        raise ModelIdentityError(
            f"No active model resolvable in profile config at {path}. "
            "Polygraph will not pick a model."
        )

    host = host_from_url(base_url)
    if not host:
        raise ModelIdentityError(
            f"Could not parse a host from model.base_url {base_url!r} in {path}"
        )

    return ModelIdentity(
        model_id=model_id,
        base_url=base_url,
        host=host,
        endpoint=base_url,
        api_mode=api_mode,
        api_key=api_key,
        source=source,
    )


def read_profile_model(profile_dir: str | Path | None) -> tuple[str, str]:
    """Return ``(model_id, api_mode)`` from a profile directory.

    Used by the Hermes CLI chat client. Fails clearly when identity is missing.
    """
    if not profile_dir:
        raise ModelIdentityError("No profile directory given for model identity")
    identity = resolve_model_identity(Path(profile_dir) / "config.yaml")
    return identity.model_id, identity.api_mode
