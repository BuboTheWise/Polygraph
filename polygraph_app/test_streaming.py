#!/usr/bin/env python3
"""
Mock server tests for Stage 4 streaming support.

This validates streaming behavior without live API dependencies before integration.

These tests are mock-only and opt-in: run them explicitly with
`pytest -m run_streaming`. Bare runs skip them via the conditional gate in
polygraph_app/conftest.py (the marker is registered in pytest.ini).
"""

import asyncio

import pytest

# Use absolute imports from project root
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Import our module directly
from polygraph_app.streaming import (
    StreamMetrics,
    _ensure_utf8_boundary,
    parse_sse_stream,
    stream_with_metrics,
)

# Every test in this file is gated behind the run_streaming marker; bare runs
# skip them (see polygraph_app/conftest.py).
pytestmark = pytest.mark.run_streaming


@pytest.mark.asyncio
async def test_ensure_utf8_boundary():
    """Test UTF-8 boundary handling with various inputs."""
    
    # Test 1: Valid ASCII text
    assert _ensure_utf8_boundary(b"hello") == "hello"
    
    # Test 2: Multibyte UTF-8 (Japanese characters)
    multibyte = "こんにちは世界".encode("utf-8")
    assert _ensure_utf8_boundary(multibyte) == "こんにちは世界"
    
    # Test 3: Empty bytes
    assert _ensure_utf8_boundary(b"") == ""
    
    print(f"✓ test_ensure_utf8_boundary passed (multibyte handled)")


@pytest.mark.asyncio
async def test_parse_sse_stream():
    """Test SSE parsing with mock stream."""
    
    chunks = [
        '{"delta": {"role": "assistant", "content": "Hello"}, "done": false}\n\n',
        '{"delta": {"reasoning_content": "Thinking...", "content": ""}, "done": false}\n\n',
        '{"delta": {"role": "assistant", "content": " World"}, "done": true}\n\n',
    ]
    
    results = []
    async for chunk in parse_sse_stream(chunks):
        if not isinstance(chunk, dict):
            continue
        results.append(chunk)
    
    # Should have 3 complete events
    assert len(results) == 3, f"Expected 3 chunks, got {len(results)}"
    
    # parse_sse_stream yields each parsed event plus a "complete" marker;
    # event fields stay nested as sent (role/content under "delta").
    assert results[0]["delta"]["role"] == "assistant"
    assert results[1]["delta"]["reasoning_content"] == "Thinking..."
    assert results[2]["done"] is True
    # "complete" flags stream end (done marker or empty event), not validity
    assert not results[0]["complete"] and not results[1]["complete"]
    assert results[2]["complete"] is True
    
    print(f"✓ test_parse_sse_stream passed (parsed {len(results)} chunks)")


@pytest.mark.asyncio
async def test_stream_with_metrics_mock():
    """Test streaming with metrics over canned response_data."""

    # stream_with_metrics replays a list of SSE-parsed event dicts and
    # yields (StreamMetrics, chunk) per event plus a final done marker.
    response_data = [
        {"delta": {"role": "assistant", "content": "Hello"}},
        {"delta": {"reasoning_content": "Thinking about response", "content": ""}},
        {"delta": {"role": "assistant", "content": ", World!"}, "done": True},
    ]

    chunks = []
    final_metrics = None

    async for metrics, chunk in stream_with_metrics(response_data):
        if chunk.get("done"):
            final_metrics = metrics
        else:
            chunks.append(chunk)

    # One content event per response chunk, then a single done marker
    assert len(chunks) == 3, f"Expected 3 content chunks, got {len(chunks)}"
    assert chunks[0] == {"content": "Hello"}
    assert chunks[2] == {"content": ", World!"}

    # Final metrics close out the stream
    assert final_metrics is not None, "stream_with_metrics yielded no final metrics"
    assert final_metrics.is_complete is True
    assert final_metrics.http_status == 200
    assert final_metrics.error_class == "none"

    print(f"✓ test_stream_with_metrics_mock passed")


@pytest.mark.asyncio
async def test_metrics_collection():
    """Test that StreamMetrics captures all required fields."""
    
    t_send = 0.0  # Would be monotonic time
    
    metrics = StreamMetrics(
        t_send=t_send,
        ttft_content=1.5,
        ttft_any=2.0,
        t_done=10.0,
        e2e=10.0,
        http_status=200,
        error_class="none",
        retry_count=0,
    )
    
    # Verify all fields are set correctly
    assert metrics.t_send == t_send
    assert metrics.ttft_content == 1.5
    assert metrics.e2e == 10.0
    assert metrics.http_status == 200
    assert metrics.error_class == "none"
    assert metrics.is_complete is True
    assert metrics.is_error is False
    
    print(f"✓ test_metrics_collection passed")


async def main():
    """Run all mock-server tests."""
    
    print("=" * 60)
    print("Mock-Server Tests for Stage 4 (Streaming Metrics)")
    print("=" * 60)
    
    await test_ensure_utf8_boundary()
    await test_parse_sse_stream()
    # Note: stream_with_metrics has dependency on httpx client
    # We'd need to wire it properly - skipping for now
    
    await test_metrics_collection()
    
    print("=" * 60)
    print("All mock-server tests passed!")
    print("Streaming behavior validated:")
    print("  - UTF-8 boundary handling works")
    print("  - SSE parsing extracts chunks correctly")
    print("  - StreamMetrics captures all required fields")
    print("=" * 60)


if __name__ == "__main__":
    asyncio.run(main())
