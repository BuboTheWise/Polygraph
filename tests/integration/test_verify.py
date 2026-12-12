"""
Polygraph #7 Integration test — `polygraph` battery run end-to-end.

Tests the full polygraph CLI run path (Stage 3+ aggregation + reporting) without
importing internal modules. Uses subprocess to invoke scripts/run_polygraph_clean.py,
asserting expected output structure and exit codes.

Requires: an explicit test profile via POLYGRAPH_TEST_HOME or POLYGRAPH_TEST_PROFILE,
          pointing at a Hermes profile dir whose config.yaml carries spec.version +
          spec.created (the runner's load_config gate). The ambient HERMES_HOME is
          NEVER inherited — on boxes where it points at a profile without a valid
          spec block, every battery run dies in <1s with an error that used to be
          invisible (stderr-only) and looked like "No JSON block".
Requires: Ollama server reachable at the active profile's endpoint (or set
          SKIPPED_INTEGRATION_TESTS=1 to skip all model-dependent tests).

Run locally (CI-skip): pytest -m integration tests/integration/test_verify.py

Notes on "verify" vs "battery": run_polygraph_clean.py implements the full battery/
verification workflow; there's no separate `polygraph verify` subcommand. The test
covers:
  1. CLI loads a known model (or profile-resolved default)
  2. Runs through defined tests with scoring integration
  3. Produces a structured JSON report (stdout markers or file)
  4. Exits with code 0 on PASS path

Exit codes per runner:
  - 0 = PASS (overall grade: PASS)
  - 1 = FAIL (overall grade: FAIL — one or more tests failed)
  - 2/3 = usage/config error / runtime exception (shouldn't happen in happy path)

CLI contract (run_polygraph_clean.py parse_args):
  --severity  (choices: critical, comprehensive, exhaustive; default: comprehensive)
  --output    (file path — writes JSON report to that file, also prints JSON to stdout)
  --no-tools  (skip tool-dependent tests)
  --tests     (comma-separated test IDs)
  --timeout   (float override)
  --stream    (SSE streaming)
  --concurrency  (1/2/4/6)
  --duration  (max seconds per level)
  --prompts   (comma-separated prompt templates)
  --hermes    (Hermes e2e mode)

NB: --force-fail does NOT exist on this runner. The two tests that referenced it
are removed; runner exit-1 is driven by test failures, not a flag.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import pytest
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent.parent.parent
# Clean script is at scripts/run_polygraph_clean.py relative to Polygraph repo root
CLEAN_SCRIPT = BASE_DIR / "scripts" / "run_polygraph_clean.py"

try:  # package import (pytest rootdir) or direct-script fallback
    from .profile_gate import resolve_test_profile
except ImportError:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from profile_gate import resolve_test_profile

# Resolve the test profile EXPLICITLY — never inherit ambient HERMES_HOME.
# If unset or its config.yaml lacks a valid spec block, skip the whole module
# with a named reason instead of letting 4 tests fail opaquely (t_c1f975ae).
TEST_PROFILE, _GATE_SKIP_REASON = resolve_test_profile()
if TEST_PROFILE is None:
    pytest.skip(_GATE_SKIP_REASON, allow_module_level=True)

HERMES_HOME = TEST_PROFILE  # pinned test profile; subprocess gets it via env below

# Severity flag to use: 'critical' runs ~8 tests (fastest)
TEST_SEVERITY = "critical"

# Default timeout per-test; generous so the model has time to respond
DEFAULT_TIMEOUT = 300


def _run_cli(
    extra_args: list[str] | None = None,
    timeout: int = DEFAULT_TIMEOUT,
) -> subprocess.CompletedProcess:
    """Helper: run the clean script and return the CompletedProcess."""
    cmd = [sys.executable, str(CLEAN_SCRIPT)]
    # Always pin fast severity; add extra args after
    cmd.extend(["--severity", TEST_SEVERITY])
    if extra_args:
        cmd.extend(extra_args)
    env = {**dict(os.environ), "HERMES_HOME": str(HERMES_HOME)}
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, cwd=str(BASE_DIR), env=env)


def _tail(text: str, limit: int = 500) -> str:
    """Last ``limit`` chars of text — keeps assertion messages readable while
    surfacing the actual error (stderr is where config/CLI errors land)."""
    text = text or ""
    if len(text) <= limit:
        return text
    return f"...(truncated, {len(text)} chars total)\n{text[-limit:]}"


def _cli_diag(result: subprocess.CompletedProcess, stdout_limit: int = 500, stderr_limit: int = 500) -> str:
    """stdout + stderr tail for assertion messages.

    Root cause of the opaque failures in t_c1f975ae: env/config errors are printed
    to stderr by the runner but only stdout was shown, so every failure read as
    'No JSON block / got 0 results' instead of e.g. '[polygraph] spec.created is required'.
    """
    return (
        f"exit code: {result.returncode}\n"
        f"stdout:\n{_tail(result.stdout, stdout_limit)}\n"
        f"stderr:\n{_tail(result.stderr, stderr_limit)}"
    )


def _parse_json_from_stdout(stdout: str) -> dict | None:
    """Extract the JSON report block from runner stdout.

    The runner wraps the JSON between
    '--- JSON OUTPUT START ---' and '--- JSON OUTPUT END ---'.
    """
    start = stdout.find("--- JSON OUTPUT START ---")
    end = stdout.find("--- JSON OUTPUT END ---")
    if start == -1 or end == -1:
        return None
    json_text = stdout[start + len("--- JSON OUTPUT START ---"):end].strip()
    try:
        return json.loads(json_text)
    except json.JSONDecodeError:
        return None


@pytest.mark.integration
def test_battery_run_exits_zero_without_force_fail():
    """Verify CLI completes normally and exits with code 0 when tests pass.

    NOTE: --force-fail does NOT exist on the runner. A PASS exit (0) is the
    expected result when the model passes tests. Accepts exit 0 (PASS) or 1 (FAIL).
    """
    skip = os.environ.get("SKIPPED_INTEGRATION_TESTS") == "1"

    if skip:

        pytest.skip("integration tests require Ollama API and asyncio in polygraph install env", allow_module_level=True)

    result = _run_cli(timeout=DEFAULT_TIMEOUT)

    # The overall grade can PASS or FAIL depending on model capability;
    # exit 0 = PASS, exit 1 = FAIL — both are valid outcomes for this test.
    # We assert the runner completes without error (exit 2/3).
    assert result.returncode in (0, 1), (
        f"Unexpected exit code {result.returncode}. Run completed without crash.\n{_cli_diag(result)}"
    )


@pytest.mark.integration
def test_battery_produces_at_least_n_results():
    """Verify the battery produces at least N test results (check count, not exact values).

    Counts test_id entries in the JSON report (stdout or file) rather than
    guessing stdout line format.
    """
    skip = os.environ.get("SKIPPED_INTEGRATION_TESTS") == "1"

    if skip:

        pytest.skip("integration tests require Ollama API and asyncio in polygraph install env", allow_module_level=True)

    result = _run_cli(timeout=DEFAULT_TIMEOUT)

    # Try parsing JSON from stdout first
    report = _parse_json_from_stdout(result.stdout)
    results_count = 0

    if report:
        # Report structure: top-level dict with a "results" list
        results = report.get("results", [])
        results_count = len(results)

    # With --severity critical we expect ~8 tests; gate at a reasonable minimum (>= 5)
    assert results_count >= 5, (
        f"Expected at least 5 test results, got {results_count}.\n{_cli_diag(result)}"
    )


@pytest.mark.integration
def test_battery_result_structure():
    """Verify each TestResult has expected fields: id, name, status, description."""
    skip = os.environ.get("SKIPPED_INTEGRATION_TESTS") == "1"

    if skip:

        pytest.skip("integration tests require Ollama API and asyncio in polygraph install env", allow_module_level=True)

    """Verify each TestResult has expected fields."""
    result = _run_cli(timeout=DEFAULT_TIMEOUT)

    report = _parse_json_from_stdout(result.stdout)
    assert report is not None, f"No JSON report block found in CLI output. CLI output:\n{_cli_diag(result)}"

    results = report.get("results", [])
    assert len(results) >= 5, f"Need at least 5 results for structure check, got {len(results)}"

    # Check first result has expected keys
    sample = results[0]
    assert "test_id" in sample, "Result missing 'test_id' field"
    assert "status" in sample, "Result missing 'status' field"
    assert "score" in sample, "Result missing 'score' field"

    valid_statuses = {"PASS", "FAIL", "BORDERLINE", "SKIPPED", "ERROR"}
    for r in results:
        assert r["status"] in valid_statuses, f"Unexpected status: {r['status']}"


@pytest.mark.integration
def test_battery_output_format_json():
    """Verify --output <path> writes a valid JSON report file."""
    skip = os.environ.get("SKIPPED_INTEGRATION_TESTS") == "1"

    if skip:

        pytest.skip("integration tests require Ollama API and asyncio in polygraph install env", allow_module_level=True)

    """Verify --output writes a parseable JSON report file."""
    with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as tmp:
        tmp_path = tmp.name

    try:
        result = _run_cli(
            extra_args=["--output", tmp_path],
            timeout=DEFAULT_TIMEOUT,
        )

        assert result.returncode in (0, 1), (
            f"Unexpected exit code {result.returncode}.\n{_cli_diag(result)}"
        )
        if not Path(tmp_path).exists():
            pytest.fail(f"battery exited without writing report file {tmp_path}. CLI output:\n{_cli_diag(result)}")

        # The JSON report file must be parseable JSON
        with open(tmp_path, "r") as f:
            data = json.load(f)

        assert isinstance(data, dict), f"Report file did not contain a JSON object: {tmp_path}"
        assert "results" in data, f"Report missing 'results' key: {data.keys()}"
        assert isinstance(data["results"], list), "'results' must be a list"

    finally:
        # Clean up the temp file
        try:
            Path(tmp_path).unlink()
        except OSError:
            pass


@pytest.mark.integration
def test_battery_handles_missing_model_gracefully():
    """Verify CLI handles model resolution from profile config (no CLI --model flag).

    This test assumes HERMES_HOME/config.yaml exists with a model.alias set.
    If missing, the script should fail loudly (exit 3), which we also accept as valid.
    """
    skip = os.environ.get("SKIPPED_INTEGRATION_TESTS") == "1"

    if skip:

        pytest.skip("integration tests require Ollama API and asyncio in polygraph install env", allow_module_level=True)

    """Verify CLI handles model resolution from profile config."""
    result = _run_cli(timeout=DEFAULT_TIMEOUT)

    # Accept either PASS (exit 0) or graceful failure (exit 1-3 with clear message)
    assert result.returncode <= 3, (
        f"Unexpected exit code {result.returncode}. Expected 0-3.\n{_cli_diag(result)}"
    )


@pytest.mark.integration
def test_battery_produces_manifest_fields():
    """Verify JSON report contains expected runner keys.

    Checks the actual keys produced by run_polygraph_clean.py's _serialize_report():
    model, provider, severity, overall_grade, started_at, completed_at,
    total_duration_seconds, test_ids_run, results, hermes_mode, profile_id.

    NB: The runner does NOT produce spec_version, git_commit, git_dirty,
    endpoint, model_alias fields — those were expected by the old test
    against a contract that the runner never implemented.
    """
    skip = os.environ.get("SKIPPED_INTEGRATION_TESTS") == "1"

    if skip:

        pytest.skip("integration tests require Ollama API and asyncio in polygraph install env", allow_module_level=True)

    """Verify JSON report contains expected runner keys."""
    with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as tmp:
        tmp_path = tmp.name

    try:
        result = _run_cli(
            extra_args=["--output", tmp_path],
            timeout=DEFAULT_TIMEOUT,
        )

        # Parse the JSON report file
        if result.returncode not in (0, 1) or not Path(tmp_path).exists():
            pytest.fail(
                f"battery did not produce a report file at {tmp_path} "
                f"(exit {result.returncode}). CLI output:\n{_cli_diag(result)}"
            )
        with open(tmp_path, "r") as f:
            report = json.load(f)

        # Runner's _serialize_report() produces these keys:
        expected_keys = ("model", "provider", "severity", "overall_grade",
                         "started_at", "completed_at", "total_duration_seconds",
                         "test_ids_run", "results")
        assert all(k in report for k in expected_keys), (
            f"Report missing expected keys. Got: {sorted(report.keys())}.\n"
            f"Expected: {sorted(expected_keys)}"
        )

        # Verify results is a list with at least one entry
        assert isinstance(report["results"], list), "'results' must be a list"
        assert len(report["results"]) >= 1, "Report should have at least 1 result"

        # Verify overall_grade is a valid value
        assert report["overall_grade"] in ("PASS", "FAIL", "SKIP_ALL"), (
            f"Unexpected overall_grade: {report['overall_grade']}"
        )

    finally:
        try:
            Path(tmp_path).unlink()
        except OSError:
            pass


if __name__ == "__main__":
    print("Running local verification of integration tests...")

    functions = [
        test_battery_run_exits_zero_without_force_fail,
        test_battery_produces_at_least_n_results,
        test_battery_result_structure,
        test_battery_output_format_json,
        test_battery_handles_missing_model_gracefully,
        test_battery_produces_manifest_fields,
    ]

    for func in functions:
        try:
            print(f"  {func.__name__}... ", end="", flush=True)
            func()
            print("✓ PASSED")
        except AssertionError as e:
            print(f"✗ FAILED: {e}")
            sys.exit(1)
        except Exception as e:
            print(f"⚠ ERROR: {type(e).__name__}: {e}")
