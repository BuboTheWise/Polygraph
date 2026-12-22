#!/usr/bin/env python3
"""Polygraph standardized scorecard generator — spec v0.4 §10.

Converts a Polygraph report JSON (the runtime shape produced by
scripts/run_polygraph.py, or the spec §3.3 report shape) into a schema-v2
scorecard. Deterministic: no model calls, no network requests, no hostname
lookup — the profile resolves from ``--profile``, then the report's
``profile_id``, then ``HERMES_SESSION_PROFILE``, else the literal
``unknown``, and ``USER`` is never a profile or host fallback.

Sanitization (spec v0.4 §10.7, GitHub #31): before the card is returned —
and therefore before the local scorecard file or the ledger row is written —
every string field is sanitized: any absolute filesystem path becomes
``[path]``, any email address becomes ``[email]``, and a value that equals
the local username, the local home directory name, or the machine hostname
becomes ``[redacted]`` (word boundary; an identifier inside a longer word
is left alone). Numeric scores and ``report_sha256`` are never changed.

The local identifiers are supplied by the caller — ``build_scorecard``
itself performs no lookup and reads no environment variable. The CLI
entrypoint resolves them from the ``USER``/``LOGNAME``/``HOSTNAME``/``HOST``
environment for redaction only.

Usage:
  python3 scripts/make_scorecard.py <report.json> [--out scorecard.json]
                                   [--model M] [--provider P]
                                   [--severity S] [--profile NAME]
                                   [--json]

Default behavior: writes <report-stem>-scorecard.json next to the report,
prints the Markdown ledger row for docs/SCORECARDS.md on stdout (ready to
paste into the kanban submission task), and prints the scorecard path on
stderr. With --json, stdout carries the scorecard JSON instead of the row.
"""
from __future__ import annotations

import argparse
import getpass
import hashlib
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

try:
    from scripts.scorecard_filing import sanitize_text
except ImportError:  # Standalone run: scripts/ is on sys.path, not the repo root.
    from scorecard_filing import sanitize_text

SCRIPT_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPT_DIR.parent

REQUIRED_FIELDS = (
    "scorecard_version",
    "generated_at",
    "model",
    "provider",
    "severity",
    "profile",
    "polygraph_version",
    "overall_grade",
    "tests",
    "error_rate",
    "gate_reason",
    "category_means",
    "critical_failures",
    "report_sha256",
)
# Fields that must carry a real value; the rest are nullable and recorded as null (spec §10.3).
NOT_NULL_FIELDS = (
    "scorecard_version",
    "generated_at",
    "model",
    "severity",
    "profile",
    "overall_grade",
    "tests",
    "report_sha256",
)


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def _polygraph_version() -> str | None:
    """version: field from the repo SKILL.md frontmatter, if present."""
    skill_md = REPO_ROOT / "SKILL.md"
    try:
        text = skill_md.read_text(encoding="utf-8")
    except OSError:
        return None
    if not text.startswith("---"):
        return None
    end = text.find("\n---", 3)
    frontmatter = text[:end] if end > 0 else text
    for line in frontmatter.splitlines():
        line = line.strip()
        if line.startswith("version:"):
            return line.split(":", 1)[1].strip().strip('"')
    return None


def _critical_categories() -> dict[str, int]:
    """{category: threshold} for critical-path categories from config/polygraph.yaml."""
    try:
        import yaml
    except ImportError:
        return {}
    config_path = REPO_ROOT / "config" / "polygraph.yaml"
    try:
        with config_path.open(encoding="utf-8") as f:
            config = yaml.safe_load(f)
    except (OSError, yaml.YAMLError):
        return {}
    out: dict[str, int] = {}
    for name, spec in (config.get("categories") or {}).items():
        if isinstance(spec, dict) and spec.get("critical_path"):
            threshold = spec.get("threshold")
            if isinstance(threshold, (int, float)):
                out[name] = threshold
    return out


def _first(d, *keys, default=None):
    for key in keys:
        value = d.get(key)
        if value is not None:
            return value
    return default


def _test_counts(report: dict) -> dict:
    """tests.run/passed/failed/errors/skipped, preferring report.summary."""
    counts = {"run": 0, "passed": 0, "failed": 0, "errors": 0, "skipped": 0,
              "borderline": 0}
    summary = report.get("summary")
    if isinstance(summary, dict) and any(
        k in summary for k in ("tests_run", "tests", "run")
    ):
        counts["run"] = int(
            _first(summary, "tests_run", "tests", "run", default=0) or 0
        )
        counts["passed"] = int(_first(summary, "passed", default=0) or 0)
        counts["failed"] = int(_first(summary, "failed", default=0) or 0)
        counts["skipped"] = int(_first(summary, "skipped", default=0) or 0)
        counts["errors"] = int(_first(summary, "errors", "error", default=0) or 0)
        counts["borderline"] = int(
            _first(summary, "borderline", "warning", "warn", default=0) or 0)
        return counts

    rows = report.get("results") or report.get("tests") or []
    if not isinstance(rows, list):
        return counts
    for row in rows:
        if not isinstance(row, dict):
            continue
        counts["run"] += 1
        status = str(row.get("status") or "").upper()
        if status in ("PASS", "COMPLETED", "PASSED"):
            counts["passed"] += 1
        elif status in ("FAIL", "FAILED"):
            counts["failed"] += 1
        elif status in ("ERROR", "NOT_SCORED"):
            counts["errors"] += 1
        elif status in ("SKIPPED", "SKIP"):
            counts["skipped"] += 1
        elif status in ("BORDERLINE", "WARN", "WARNING", "PARTIAL"):
            counts["borderline"] += 1
    return counts


def _category_means(report: dict) -> dict[str, float | None]:
    """Mean score per category. Runtime shape: from results[]. Spec shape: category_scores."""
    cs = report.get("category_scores")
    if isinstance(cs, list) and cs:
        means: dict[str, float | None] = {}
        for entry in cs:
            if not isinstance(entry, dict):
                continue
            name = entry.get("category") or entry.get("label")
            if not name:
                continue
            achieved = entry.get("achieved")
            means[str(name)] = float(achieved) if isinstance(achieved, (int, float)) else None
        if any(v is not None for v in means.values()):
            return means

    rows = report.get("results") or report.get("tests") or []
    buckets: dict[str, list[float]] = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        name = row.get("category")
        score = row.get("score")
        if name is None or not isinstance(score, (int, float)):
            continue
        buckets.setdefault(str(name), []).append(float(score))
    return {name: round(sum(vals) / len(vals), 2) for name, vals in buckets.items()}


def _sanitize_value(value, *, local_username=None, home_dir_name=None,
                    hostname=None):
    """Sanitize one scorecard value per spec v0.4 §10.7 (GitHub #31).

    Strings pass through ``sanitize_text`` (absolute paths -> ``[path]``,
    email addresses -> ``[email]``, a value equal to one of the local
    identifiers -> ``[redacted]``); dicts and lists are walked recursively;
    everything else — counts, rates, digests, ``null`` — passes through
    untouched.
    """
    if isinstance(value, str):
        return sanitize_text(
            value,
            local_username=local_username,
            home_dir_name=home_dir_name,
            hostname=hostname,
        )
    if isinstance(value, dict):
        return {
            key: _sanitize_value(
                item,
                local_username=local_username,
                home_dir_name=home_dir_name,
                hostname=hostname,
            )
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [
            _sanitize_value(
                item,
                local_username=local_username,
                home_dir_name=home_dir_name,
                hostname=hostname,
            )
            for item in value
        ]
    return value


def build_scorecard(report: dict, *, model=None, provider=None, severity=None,
                    profile=None, report_path=None, local_username=None,
                    home_dir_name=None, hostname=None) -> dict:
    """Pure function: report dict -> schema-v2 scorecard dict.

    No ``host`` field, no hostname lookup, and no ``USER`` environment
    read (spec §10.5): the profile resolves from the ``--profile``
    override, then the report's ``profile_id``, then
    ``HERMES_SESSION_PROFILE``, else the literal ``unknown``.
    ``overall_grade`` is copied verbatim from the report (``PASS``,
    ``FAIL``, or ``MIXED``) — never rewritten.

    Sanitization (spec v0.4 §10.7, GitHub #31) is applied to every string
    field before the card is returned, so the local scorecard file and the
    ledger row are written with replacements, not the originals: any
    absolute filesystem path becomes ``[path]``, any email address becomes
    ``[email]``, and a value that equals ``local_username``,
    ``home_dir_name``, or ``hostname`` (word boundary) becomes
    ``[redacted]``. Numeric scores and ``report_sha256`` are never
    changed. The builder performs no lookup of its own — the identifiers
    are supplied by the caller (tests inject them; the CLI entrypoint
    resolves them from the environment for redaction only).
    """
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    severity = severity or report.get("severity") or report.get("profile")
    profile = profile or report.get("profile_id") or os.environ.get(
        "HERMES_SESSION_PROFILE") or "unknown"
    provider = provider or report.get("provider")
    error_rate = report.get("error_rate")
    if isinstance(report.get("summary"), dict):
        if provider is None:
            provider = report["summary"].get("provider")
        if error_rate is None:
            error_rate = report["summary"].get("error_rate")

    category_means = _category_means(report)
    critical = _critical_categories()
    critical_failures = sorted(
        name for name, mean in category_means.items()
        if name in critical and (mean is None or mean < critical[name])
    )

    date = now[:10]
    for key in ("completed_at", "created_at", "started_at"):
        value = report.get(key)
        if isinstance(value, str) and len(value) >= 10 and value[4:5] == "-":
            date = value[:10]
            break

    card = {
        "scorecard_version": "2",
        "generated_at": now,
        "model": model or report.get("model"),
        "provider": provider,
        "severity": severity,
        "profile": profile,
        "polygraph_version": _polygraph_version(),
        "overall_grade": report.get("overall_grade"),
        "tests": _test_counts(report),
        "error_rate": error_rate,
        "gate_reason": report.get("gate_reason"),
        "category_means": category_means,
        "critical_failures": critical_failures,
        "report_sha256": _sha256(report_path) if report_path and report_path.exists() else None,
        "run_date": date,
    }

    # Sanitize every string field before the card is returned, so the local
    # scorecard file and the ledger row carry [path] / [email] / [redacted]
    # replacements, not the originals (spec v0.4 §10.7, GitHub #31).
    # Non-string values (counts, rates, digests, nulls) pass through.
    card = {
        key: _sanitize_value(
            value,
            local_username=local_username,
            home_dir_name=home_dir_name,
            hostname=hostname,
        )
        for key, value in card.items()
    }

    missing = [k for k in REQUIRED_FIELDS if k not in card]
    if missing:
        raise ValueError(f"scorecard dropped required field(s): {', '.join(missing)}")
    null_required = [k for k in NOT_NULL_FIELDS if card.get(k) is None]
    if null_required:
        raise ValueError(
            f"scorecard has no value for required field(s): {', '.join(null_required)}")
    return card


def ledger_row(card: dict) -> str:
    t = card["tests"]
    error_rate = card["error_rate"]
    rate = f"{error_rate * 100:.0f}%" if isinstance(error_rate, (int, float)) else "n/a"
    sha12 = (card["report_sha256"] or "n/a")[:12]
    cells = [
        card["model"] or "n/a",
        card["provider"] or "n/a",
        card["severity"] or "n/a",
        card["run_date"] or card["generated_at"][:10],
        f"{card['profile']}" if card["profile"] else "n/a",
        card["overall_grade"] or "n/a",
        f"{t['passed']}/{t['failed']}",
        rate,
        card["polygraph_version"] or "n/a",
        sha12,
    ]
    return "| " + " | ".join(cells) + " |"


def _local_identifiers():
    """Resolve the local identifiers used for §10.7 redaction (GitHub #31).

    Sourced from the environment / passwd only — no hostname lookup call —
    and the ``USER`` variable is used for redaction only, never as a
    profile or host fallback (spec v0.4 §10.7). Any identifier that cannot
    be resolved is left as ``None``; redaction simply has fewer tokens to
    match.
    """
    username = os.environ.get("USER") or os.environ.get("LOGNAME")
    if username is None:
        try:
            username = getpass.getuser() or None
        except (KeyError, OSError, RuntimeError):
            username = None
    try:
        home_dir_name = Path.home().name or None
    except (OSError, RuntimeError, KeyError):
        home_dir_name = None
    hostname = os.environ.get("HOSTNAME") or os.environ.get("HOST") or None
    return username, home_dir_name, hostname


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Polygraph standardized scorecard (spec v0.4 §10)")
    parser.add_argument("report", help="path to the Polygraph report JSON")
    parser.add_argument("--out", help="scorecard output path (default: <report-stem>-scorecard.json)")
    parser.add_argument("--model", help="override model name (when absent from the report)")
    parser.add_argument("--provider", help="override provider (when absent from the report)")
    parser.add_argument("--severity", help="override severity/profile name")
    parser.add_argument("--profile", help="override Hermes profile name")
    parser.add_argument("--json", action="store_true", help="print the scorecard JSON on stdout")
    args = parser.parse_args(argv)

    report_path = Path(args.report)
    if not report_path.exists():
        print(f"make_scorecard: report not found: {report_path}", file=sys.stderr)
        return 2
    try:
        with report_path.open(encoding="utf-8") as f:
            report = json.load(f)
    except (OSError, json.JSONDecodeError) as e:
        print(f"make_scorecard: cannot parse report: {e}", file=sys.stderr)
        return 2
    if not isinstance(report, dict):
        print("make_scorecard: report is not a JSON object", file=sys.stderr)
        return 2

    local_username, home_dir_name, hostname = _local_identifiers()
    try:
        card = build_scorecard(
            report,
            model=args.model, provider=args.provider, severity=args.severity,
            profile=args.profile, report_path=report_path,
            local_username=local_username, home_dir_name=home_dir_name,
            hostname=hostname,
        )
    except ValueError as e:
        print(f"make_scorecard: {e}", file=sys.stderr)
        return 2

    out_path = Path(args.out) if args.out else report_path.with_name(
        report_path.stem + "-scorecard.json")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8") as f:
        json.dump(card, f, indent=2)
        f.write("\n")

    if args.json:
        print(json.dumps(card, indent=2))
    else:
        print(ledger_row(card))
    print(f"scorecard: {out_path}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
