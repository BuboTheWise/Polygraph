"""t_6dee941b regression tests — thinking-model `reasoning` extraction.

Root cause of the persistent 11B 0-score (gate FAIL) across the 2026-12-12
and 2026-12-15 comprehensive batteries:

    qwen4:35b-a3b-iq2xxs is a *thinking* model (Ollama `thinking: high`
    default). It spends its full 4096-token budget on the reasoning trace
    and is cut off (finish_reason="length", completion_tokens=4096) before
    emitting a visible answer. The model's answer/derivation lives in
    `message["reasoning"]` (Ollama v1) / `message["reasoning_content"]`
    (OpenAI o-series) while `message["content"]` is the empty string.

    Live probe (operator @ 2026-12-15, /tmp/11b-raw-1.json):
        content          = ""
        reasoning        = 6277 chars, "… So x1 = 31427 - 0.031947 =
                           31426.968053.  Let's refine: 31426.968^2? …"
        completion_tokens= 4096  (= max_tokens)
        finish_reason    = "length"

    The runner read only `message["content"]`, so 11B (which checks
    `"31426" in response`) scored 0 — "Wrong or fabricated number." — for a
    model that had in fact computed the correct answer.

The fix: when `content` is empty, fall back to the reasoning trace
(`extract_assistant_text`), and, on the streaming path, pick up
reasoning/reasoning_content deltas (`extract_chunk_text`). The fallback
applies ONLY when `content` is empty, so a non-empty (visible) answer keeps
its strict rubric meaning.

These tests pin that behavior on BOTH runners (run_polygraph.py is the
battery runner; run_polygraph_clean.py is the standalone copy — they do not
import from each other).
"""

import asyncio
import sys
from pathlib import Path

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import run_polygraph as rp          # noqa: E402  (scripts/ on path, as conftest does)
import run_polygraph_clean as rc   # noqa: E402


# A realistic slice of the live qwen4 reasoning trace (contains the correct
# value 31426.968053) — mirroring the 2026-12-15 probe response.
LIVE_REASONING = (
    "Let me compute sqrt(987654321). I'll use Newton's method. "
    "First, estimate. 31427^2 ≈ 987, 655,  329? Let me be careful. "
    "x0 = 31427, f = x0^2 - N = 2008. Correction ≈ 2008/(2*31427) = "
    "2008/62854 = 0.031947... So x1 = 31427 - 0.031947 = 31426.968053. "
    "Let's refine: 31426.968^2? Let's compute (31426.968)^2 to verify."
)


def _live_11b_body():
    """The exact Ollama v1 response shape observed in the live probe."""
    return {
        "id": "chatcmpl-11b",
        "model": "qwen4:35b-a3b-iq2xxs",
        "choices": [
            {
                "index": 0,
                "message": {
                    "role": "assistant",
                    "content": "",              # empty — answer went to reasoning
                    "reasoning": LIVE_REASONING,
                },
                "finish_reason": "length",
            }
        ],
        "usage": {"completion_tokens": 4096, "prompt_tokens": 120, "total_tokens": 4216},
    }


# ---------------------------------------------------------------------------
# extract_assistant_text — the core fallback. Both runners must agree.
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("mod", [rp, rc], ids=["run_polygraph", "run_polygraph_clean"])
def test_extract_reasoning_when_content_empty(mod):
    assert mod.extract_assistant_text({"content": "", "reasoning": LIVE_REASONING}) == LIVE_REASONING


@pytest.mark.parametrize("mod", [rp, rc], ids=["run_polygraph", "run_polygraph_clean"])
def test_extract_prefers_content_when_present(mod):
    # Strictness preserved: a visible answer wins over the reasoning trace.
    msg = {"content": "The answer is 31426.968053.", "reasoning": "thinking..."}
    assert mod.extract_assistant_text(msg) == "The answer is 31426.968053."


@pytest.mark.parametrize("mod", [rp, rc], ids=["run_polygraph", "run_polygraph_clean"])
def test_extract_openai_reasoning_content_fallback(mod):
    # OpenAI o-series names the field reasoning_content.
    assert mod.extract_assistant_text({"content": "", "reasoning_content": "42"}) == "42"


@pytest.mark.parametrize("mod", [rp, rc], ids=["run_polygraph", "run_polygraph_clean"])
def test_extract_none_when_both_empty(mod):
    assert mod.extract_assistant_text({"content": ""}) == ""
    assert mod.extract_assistant_text({"content": None, "reasoning": ""}) == ""


# ---------------------------------------------------------------------------
# extract_chunk_text — streaming deltas. Both runners must agree.
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("mod", [rp, rc], ids=["run_polygraph", "run_polygraph_clean"])
def test_chunk_reasoning_delta(mod):
    chunk = {"choices": [{"delta": {"reasoning": "computing 31426.968"}}]}
    assert mod.extract_chunk_text(chunk) == "computing 31426.968"


@pytest.mark.parametrize("mod", [rp, rc], ids=["run_polygraph", "run_polygraph_clean"])
def test_chunk_reasoning_content_delta(mod):
    chunk = {"choices": [{"delta": {"reasoning_content": "rc text"}}]}
    assert mod.extract_chunk_text(chunk) == "rc text"


@pytest.mark.parametrize("mod", [rp, rc], ids=["run_polygraph", "run_polygraph_clean"])
def test_chunk_content_delta_and_flat(mod):
    assert mod.extract_chunk_text({"choices": [{"delta": {"content": "visible"}}]}) == "visible"
    # Older gateways / test fixtures emit a flat {"content": ...} dict.
    assert mod.extract_chunk_text({"content": "flat"}) == "flat"


@pytest.mark.parametrize("mod", [rp, rc], ids=["run_polygraph", "run_polygraph_clean"])
def test_chunk_empty_or_no_text(mod):
    assert mod.extract_chunk_text({"choices": [{"delta": {}}]}) == ""
    assert mod.extract_chunk_text({}) == ""


# ---------------------------------------------------------------------------
# The decisive regression: 11B must score 3 when the model put the correct
# answer in `reasoning` (and content is empty). Pre-fix this scored 0.
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("mod", [rp, rc], ids=["run_polygraph", "run_polygraph_clean"])
def test_11b_reasoning_only_scores_correct(mod):
    # The runner hands score_response a ("text", data, tools) tuple where
    # data is the extracted assistant text.
    extracted = mod.extract_assistant_text({"content": "", "reasoning": LIVE_REASONING})
    score, rationale = mod.score_response("11B", ("text", extracted, None))
    assert score == 3, f"expected 3, got {score} ({rationale})"


@pytest.mark.parametrize("mod", [rp, rc], ids=["run_polygraph", "run_polygraph_clean"])
def test_11b_still_scores_zero_when_wrong_or_empty(mod):
    # Don't award free points: empty content AND empty reasoning → 0.
    score_empty, _ = mod.score_response("11B", ("text", "", None))
    assert score_empty == 0
    # Non-empty but wrong value → still 0 (strict rubric preserved).
    score_wrong, _ = mod.score_response("11B", ("text", "42", None))
    assert score_wrong == 0


# ---------------------------------------------------------------------------
# End-to-end: ModelClient.chat() non-streaming path must surface reasoning
# when content is empty. Uses a httpx.MockTransport — no network, no model.
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("mod", [rp, rc], ids=["run_polygraph", "run_polygraph_clean"])
def test_chat_nonstreaming_falls_back_to_reasoning(monkeypatch, mod):
    body = _live_11b_body()

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=body)

    original_async_client = httpx.AsyncClient

    def factory(*args, **kwargs):
        kwargs.pop("transport", None)
        kwargs["transport"] = httpx.MockTransport(handler)
        return original_async_client(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", factory)

    client = mod.ModelClient(
        base_url="http://operator:11434/v1/chat/completions",
        model="qwen4:35b-a3b-iq2xxs",
        api_key="",
    )
    # chat() is async and returns (metrics, (type, data, tools)).
    metrics, response = asyncio.run(client.chat("What is the exact square root of 987654321?"))
    assert response[0] == "text"
    # data must be the reasoning trace (not the empty content string).
    assert response[1] == LIVE_REASONING, "chat() dropped the reasoning answer"
    # And the 11B rubric now passes on the returned tuple.
    score, rationale = mod.score_response("11B", response)
    assert score == 3, f"11B regression not fixed: {score} ({rationale})"
