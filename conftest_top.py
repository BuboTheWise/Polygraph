"""Top-level conftest to exclude slow/mock tests from bare runs."""
import pytest

# Skip polygraph_app/test_streaming.py in bare runs (mock tests)
pytestmark = pytest.mark.skip(reason="exclude mock streaming tests from bare pytest run")
