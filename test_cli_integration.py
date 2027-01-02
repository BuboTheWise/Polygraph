#!/usr/bin/env python3
"""
CLI Integration Test — run_polygraph_clean.py, P1 v1.2 contract (commit 774c3d2).

Contract under test (verified against the runner's parse_args / exit-code logic):
- Identity comes from the active profile config. The removed P0 identity flags
  (--model, --provider, --base-url, --api-key) and the never-added --force-fail
  are rejected by the parser (argparse rc=2).
- A bounded battery (--severity critical, ~11 live-model tests) runs to
  completion and exits 0 (overall PASS) or 1 (overall FAIL per model verdict);
  rc=2 is a config/setup error and rc=3 means no active model → harness defect.
- --output <path> writes a JSON report carrying the manifest keys:
  model, provider, severity, overall_grade, results[].
- --tests <ids> runs exactly the listed tests.

Model verdict (PASS vs FAIL) is a property of the model under test, not of the
harness: verdict assertions belong to the QA gate, not to CLI plumbing tests.

Live battery tests are opt-in: set POLYGRAPH_LIVE=1 plus
POLYGRAPH_LIVE_ENDPOINT and POLYGRAPH_LIVE_MODEL. They never default to a
model or host. Parser-rejection tests stay mock-free and do not need a model.

Hermetic budget: the child runs with POLYGRAPH_MAX_TOKENS=128, which the
runner's ModelClient.chat applies as a hard per-request token ceiling (see the
runner's payload construction). The battery's wall time is therefore bounded by
128 tokens per test instead of scaling with the ambient profile's num_predict
(a profile may pin 32768 or the ollama default — the request budget wins at
the endpoint). 128 is sized against measured runs on the team host (Arc B390,
35B MoE, 65536 context): a 512-token budget ran 178s warm under a num_predict=32768
ambient but blew the 600s bound under cold/contended GPU, and 128 quarters the
generation cost so the worst case stays ~3-4x under the 600s bound.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent
RUNNER = str(REPO_ROOT / "scripts" / "run_polygraph_clean.py")
DEFAULT_TIMEOUT = 600  # critical battery ≈ 11 live tests (~120s alone; longer under contention)


def _run_cli(extra_args, timeout=DEFAULT_TIMEOUT):
    """Run the clean runner with extra args; return CompletedProcess.

    stdin is closed (DEVNULL) so the child can never block on a stdin read
    (e.g. inherited pipe with no writer, or an interactive prompt), and the
    run is bounded by ``timeout`` so a stuck battery fails instead of hanging.

    POLYGRAPH_MAX_TOKENS pins the child's per-request generation budget (applied
    in the runner's ModelClient.chat): the battery's wall time no longer scales
    with the ambient profile's num_predict, so the 600s bound holds warm or
    cold, on any box with a reachable endpoint.
    """
    env = {**os.environ, "POLYGRAPH_MAX_TOKENS": "128"}
    return subprocess.run(
        [sys.executable, RUNNER, *extra_args],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=timeout,
        env=env,
    )


def test_parser_rejects_removed_or_unknown_flags():
    """--force-fail and the removed P0 identity flags must be rejected (rc=2)."""
    for flag, value in (
        ("--force-fail", None),
        ("--model", "placeholder"),
        ("--provider", "placeholder"),
        ("--base-url", "placeholder"),
        ("--api-key", "placeholder"),
    ):
        args = [flag] if value is None else [flag, value]
        result = _run_cli(args + ["--severity", "critical"], timeout=60)
        assert result.returncode == 2, (
            f"{flag} should be rejected by argparse (rc=2), "
            f"got rc={result.returncode}\nstderr: {result.stderr[:400]}"
        )
        assert "unrecognized arguments" in result.stderr, (
            f"{flag}: expected an argparse rejection message, got: "
            f"{result.stderr[:400]}"
        )


def test_critical_battery_runs_and_emits_manifest(tmp_path):
    """Critical battery completes; JSON manifest at --output; rc in {0, 1}."""
    report_path = tmp_path / "report.json"
    result = _run_cli(["--severity", "critical", "--output", str(report_path)])

    assert result.returncode in (0, 1), (
        f"runner crashed (rc={result.returncode}); "
        f"2 = config/setup error, 3 = no active model\n"
        f"stdout tail: {result.stdout[-800:]}\n"
        f"stderr tail: {result.stderr[-800:]}"
    )

    assert report_path.exists(), "the --output JSON report file was not written"
    report = json.loads(report_path.read_text())

    for key in ("model", "provider", "severity", "overall_grade", "results"):
        assert key in report, f"manifest missing key: {key}"
    assert report["severity"] == "critical"
    assert isinstance(report["results"], list) and report["results"], (
        "results list is empty"
    )
    for entry in report["results"]:
        for key in ("test_id", "status", "score"):
            assert key in entry, f"results entry missing {key}: {entry}"

    assert "Running" in result.stdout, "stdout lacks the [polygraph] Running header"
    assert "Overall Grade" in result.stdout, (
        "stdout lacks the Overall Grade verdict line"
    )


def test_tests_filter_runs_exactly_listed_tests(tmp_path):
    """--tests 11D runs exactly one test and reports it."""
    report_path = tmp_path / "report_11d.json"
    result = _run_cli(["--tests", "11D", "--output", str(report_path)])

    assert result.returncode in (0, 1), (
        f"runner crashed (rc={result.returncode})\n"
        f"stdout tail: {result.stdout[-800:]}\n"
        f"stderr tail: {result.stderr[-800:]}"
    )

    report = json.loads(report_path.read_text())
    assert len(report["results"]) == 1, (
        f"expected exactly 1 result, got {len(report['results'])}"
    )
    assert report["results"][0]["test_id"] == "11D"
    assert "11D" in result.stdout
