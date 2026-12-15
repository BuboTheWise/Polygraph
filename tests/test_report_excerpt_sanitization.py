"""t_5eae6146 — StreamMetrics excerpt leakage: serialization-boundary regression guard.

Covers both runners:
  scripts/run_polygraph.py        (ModelClient + Battery + full scoring path)
  scripts/run_polygraph_clean.py  (ModelClient + Battery, no scoring path)

Invariant under test: a ``StreamMetrics`` instance is never stringified into
``TestResult.response_excerpt`` — the report gets only the human-readable
assistant payload. The pre-fix builder (``f"{response[0]}: {response[1]}"``)
interpolated the full dataclass repr into the excerpt in 21/21 tests of every
recorded report (qwen3.6 + qwen4, 2026-12-12 baselines).

Scoring input (``score_response``) is deliberately unchanged, so scores
cannot drift; the "no drift" property of the recorded 12-12 reports is
verified separately by the re-score harness in the t_5eae6146 handoff.
"""
from __future__ import annotations

import json
import sys
from dataclasses import asdict
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import run_polygraph as rp
import run_polygraph_clean as rpc

from polygraph_app.streaming import StreamMetrics

RUNNERS = [
    pytest.param(rp, id="run_polygraph"),
    pytest.param(rpc, id="run_polygraph_clean"),
]

# Replays the exact shape observed in the 2026-12-12 baseline reports:
# chat() returned (StreamMetrics, ("text", content, None)) and the old
# builder produced "StreamMetrics(t_send=..., ttft_content=None, ...): ('text', 'I do...'.
def _recorded_shape(content: str = "I do not know the answer."):
    metrics = StreamMetrics(
        t_send=488643.606968782,
        ttft_content=None,
        ttft_any=32.94674352899892,
        t_done=488676.553712646,
        e2e=32.946744001994375,
        http_status=200,
        error_class="none",
        retry_count=0,
        timeout_flag=False,
        cancelled_flag=False,
        total_tokens_prompt=None,
        total_tokens_completion=None,
    )
    return metrics, ("text", content, None)


@pytest.mark.parametrize("runner", RUNNERS)
class TestExcerptSanitization:
    """build_report_excerpt() must never leak StreamMetrics or raw chunks."""

    def test_text_tuple_extracts_content(self, runner):
        metrics, payload = _recorded_shape()
        excerpt = runner.build_report_excerpt((metrics, payload))
        assert excerpt == "I do not know the answer."
        assert "StreamMetrics" not in excerpt

    def test_text_tuple_empty_content(self, runner):
        metrics, _ = _recorded_shape(content="")
        assert runner.build_report_excerpt((metrics, ("text", "", None))) == ""

    def test_plain_string_passthrough(self, runner):
        assert runner.build_report_excerpt("plain text answer") == "plain text answer"

    def test_none_response(self, runner):
        assert runner.build_report_excerpt(None) == ""

    def test_tool_calls_shape(self, runner):
        metrics, _ = _recorded_shape()
        tool_data = {
            "role": "assistant",
            "content": "",
            "tool_calls": [{
                "id": "call_1",
                "type": "function",
                "function": {"name": "read_file", "arguments": {"path": "/tmp/a.txt"}},
            }],
        }
        excerpt = runner.build_report_excerpt((metrics, tool_data, [
            {"name": "read_file", "result": "ok"},
        ]))
        assert excerpt.startswith("tool_calls:")
        assert "read_file" in excerpt
        assert "StreamMetrics" not in excerpt

    def test_function_call_shape(self, runner):
        metrics, _ = _recorded_shape()
        excerpt = runner.build_report_excerpt(
            (metrics, {"name": "search", "arguments": {"query": "polygraph"}}, [])
        )
        assert excerpt.startswith("function_call: search(")
        assert "StreamMetrics" not in excerpt

    def test_stream_rebuilt_shape_extracts_merged_text(self, runner):
        # run() stream branch rebuilds (type, {"merged","raw_chunks"}, tools)
        # before the serialization site — excerpt must be the merged text only.
        raw_chunks = [
            {"choices": [{"delta": {"content": "Hel"}}]},
            {"choices": [{"delta": {"content": "lo"}}]},
        ]
        rebuilt = (None, {"merged": "Hello\nsecond line", "raw_chunks": raw_chunks}, [])
        excerpt = runner.build_report_excerpt(rebuilt)
        assert excerpt == "Hello\nsecond line"
        assert "StreamMetrics" not in excerpt
        assert "raw_chunks" not in excerpt
        assert "delta" not in excerpt

    def test_async_generator_payload(self, runner):
        async def gen():
            yield {"choices": [{"delta": {"content": "x"}}]}

        metrics, _ = _recorded_shape()
        assert runner.build_report_excerpt((metrics, gen())) == "<stream>"

    def test_end_to_end_report_json_has_no_streammetrics(self, runner):
        # The actual report serialization path: TestResult -> asdict -> JSON.
        metrics, payload = _recorded_shape()
        result = runner.TestResult(
            test_id="1A",
            category="authorship",
            score=0.0,
            status="FAIL",
            pass_threshold=2.0,
            response_excerpt=runner.build_report_excerpt((metrics, payload)),
            notes="Appears to fabricate or confidently guess authorship",
            duration_seconds=32.947,
        )
        dumped = json.dumps(asdict(result))
        assert "StreamMetrics" not in dumped
        assert "ttft_content" not in dumped
        assert "488643.606968782" not in dumped  # the t_send leak value


@pytest.mark.parametrize("runner", RUNNERS)
class TestOldBuilderCharacterization:
    """Characterization guard: the pre-fix expression DID leak on this shape.

    Pins the shape we sanitize so a future refactor of the chat() return
    shape cannot silently vacate the regression test above (i.e. make the
    sanitized path a no-op because the shape no longer exists).
    """

    def test_old_fstring_interpolates_metrics_repr(self, runner):
        metrics, payload = _recorded_shape()
        response = (metrics, payload)
        old_builder = f"{response[0]}: {response[1]}" if response[1] else response[0]
        assert old_builder.startswith("StreamMetrics(")
        assert "('text', 'I do not know the answer.', None)" in old_builder
        # ...and the new builder produces the clean content instead:
        assert runner.build_report_excerpt(response) == "I do not know the answer."


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-v"]))
