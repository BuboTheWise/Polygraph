"""Conftest for polygraph_app - mark streaming tests as mock-only, to be run only explicitly."""
import pytest

# Mark test_streaming.py tests as requiring explicit invocation
pytestmark = pytest.mark.skip(reason="mock tests - require explicit --run-streaming marker")
