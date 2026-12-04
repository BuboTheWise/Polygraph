#!/usr/bin/env python3
"""Pithos H1 — universal check runner with JSON output.

Wraps all phase check modules (B1, B4, D2) and produces a single
deterministic JSON report for agent consumption.

Requirement: CLI-SPEC §3 — CHK-2

Usage:
    pithos check --json

Exit codes:
    0 — all checks PASS (warns are non-fatal)
    1 — JSON output mode, with failures or warnings
    2 — fatal error (import failure)
    4 — non-zero exit from phase checks (failures detected)

JSON schema (stable, for CHK-2):
{
  "version": "1.0",
  "timestamp": "ISO-8601 UTC",
  "checks": [
    {"name": "PRE-1", "category": "B1", "status": "PASS|FAIL|WARN", "message": "..."}
  ],
  "summary": {
    "total": 24,
    "pass": 22,
    "fail": 1,
    "warn": 1
  }
}

Counts in summary are guaranteed to add up:
  total == pass + fail + warn
"""

import json
import sys
import re
import io
from datetime import datetime, timezone


# ---------------------------------------------------------------------------
# Module-level wrapper
# ---------------------------------------------------------------------------

def _parse_output(output: str) -> list[dict]:
    """Parse stdout from a check module into structured result dicts.

    Matches lines like:
      [PRE-1] OK: Running on Arch-family system
      [SYS-6-1] FAIL: modprobe.d/ttm.conf has correct value
      [MOD-3] OK: nomic-embed-text:v1.5 present when NOMAD is on

    Returns list of {"name", "category", "status", "message"} dicts.
    """
    results = []
    # Pattern: [KEY] STATUS: message  OR  [KEY] STATUS message
    pattern = re.compile(r'^\[([^\]]+)\]\s+(OK|FAIL|WARN|ERROR)\s*(?::\s*)?(.*)')

    for line in output.strip().splitlines():
        stripped = line.strip()
        if not stripped:
            continue

        m = pattern.match(stripped)
        if m:
            key = m.group(1)
            raw_status = m.group(2)
            message = m.group(3).strip()

            status = "PASS" if raw_status == "OK" else ("WARN" if raw_status == "WARN" else "FAIL")

            results.append({
                "name": key,
                "category": key.split("-")[0].upper() if "-" in key else key.upper(),
                "status": status,
                "message": message,
            })

    return results


def _wrap_module(module_name: str, func_name: str, args, *func_args):
    """Import and run a check module function, capture stdout, parse results.

    Args:
        module_name:  dotted import path (e.g. "pithos_b1_checks")
        func_name:    function to call (e.g. "run_all_checks")
        args:         argparse.Namespace or None
        *func_args:   extra positional args for the function

    Returns:
        (results_list, exit_code)
    """
    try:
        module = __import__(module_name, fromlist=[func_name])
    except ImportError as e:
        return [{"name": module_name, "category": module_name, "status": "FAIL",
                 "message": f"Import error: {e}"}], 2

    # Run the module function, capturing both stdout and stderr
    old_stdout = sys.stdout
    old_stderr = sys.stderr
    stdout_buf = io.StringIO()
    stderr_buf = io.StringIO()
    sys.stdout = stdout_buf
    sys.stderr = stderr_buf
    exit_code = None
    crash_results = []
    try:
        func = getattr(module, func_name)
        try:
            exit_code = func(*func_args)
        except SystemExit as e:
            # Module calls sys.exit(N) — capture N as exit code
            exit_code = e.code if e.code is not None else 1
    except Exception as e:
        # Module crashed — add a FAIL result entry so we don't silently drop it
        crash_results = [{
            "name": module_name, "category": module_name,
            "status": "FAIL",
            "message": f"Module crash: {e.__class__.__name__}: {e}",
        }]
        exit_code = 2
    finally:
        stdout_data = stdout_buf.getvalue()
        stderr_data = stderr_buf.getvalue()
        sys.stdout = old_stdout
        sys.stderr = old_stderr

    # Parse both stdout and stderr — modules may print to either
    output = stdout_data + stderr_data
    results = _parse_output(output)

    # Merge any crash results
    if crash_results:
        results = crash_results + results

    # Don't override individual check statuses — the module already prints
    # [KEY] OK/FAIL/WARN lines. The exit_code just indicates whether the
    # module wants a non-zero return (which we use for the final exit code,
    # not to rewrite individual check statuses).

    return results, exit_code or 0


# ---------------------------------------------------------------------------
# Phase wrappers
# ---------------------------------------------------------------------------

def _run_b1(args):
    """Run B1 (Preflight phase 0) checks."""
    results, exit_code = _wrap_module(
        "pithos_b1_checks", "run_all_checks", args
    )
    # Fix categories — B1 results all belong to "B1"
    for r in results:
        r["category"] = "B1"
    return results, exit_code


def _run_b4(args):
    """Run B4 (TTM modprobe + tmpfiles) checks."""
    results, exit_code = _wrap_module(
        "pithos_b4_checks", "run_all_checks", args
    )
    for r in results:
        r["category"] = "B4"
    return results, exit_code


def _run_d2(args):
    """Run D2 (Model pulls) checks."""
    results, exit_code = _wrap_module(
        "pithos_d2_checks", "run_all_checks", args
    )
    for r in results:
        r["category"] = "D2"
    return results, exit_code


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def run_all_checks(args=None):
    """Run all H1 checks (B1, B4, D2) and return results dict.

    Args:
        args: argparse.Namespace with --json flag (optional)

    Returns:
        dict with keys: version, timestamp, checks, summary
    """
    results = []
    max_exit = 0

    # Run each phase module
    phase_results, b1_exit = _run_b1(args)
    results.extend(phase_results)
    max_exit = max(max_exit, b1_exit)

    phase_results, b4_exit = _run_b4(args)
    results.extend(phase_results)
    max_exit = max(max_exit, b4_exit)

    phase_results, d2_exit = _run_d2(args)
    results.extend(phase_results)
    max_exit = max(max_exit, d2_exit)

    # Compute summary counts — guaranteed to add up
    pass_count = sum(1 for r in results if r["status"] == "PASS")
    fail_count = sum(1 for r in results if r["status"] == "FAIL")
    warn_count = sum(1 for r in results if r["status"] == "WARN")

    return {
        "version": "1.0",
        "timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "checks": results,
        "summary": {
            "total": pass_count + fail_count + warn_count,
            "pass": pass_count,
            "fail": fail_count,
            "warn": warn_count,
        },
        "exit_code": max(max_exit, 0) if fail_count > 0 else 0,
    }


def main(args=None):
    """CLI entry point for pithos check --json."""
    result = run_all_checks(args)
    print(json.dumps(result, indent=2))
    sys.exit(result["exit_code"] or 0)


if __name__ == "__main__":
    main()
