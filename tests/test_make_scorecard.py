"""
Spec v0.4 §10 — scripts/make_scorecard.py guards.

The scorecard generator must be deterministic and schema-complete:
  * schema-v2 fields all present (missing values recorded as null, never dropped)
  * no ``host`` field, no hostname lookup, no ``USER`` environment read —
    profile resolves ``--profile`` -> report ``profile_id`` ->
    ``HERMES_SESSION_PROFILE`` -> the literal ``unknown``
  * overall_grade copies PASS/FAIL/MIXED from the report, never rewritten
  * category means computed from results[] (unscored tests excluded)
  * critical_failures recomputed from config thresholds, not trusted from the report
  * no model calls, no network — pure JSON in -> JSON out
  * ledger row has exactly 10 columns and carries the model name + overall grade
"""
import hashlib
import json

import pytest

from scripts.make_scorecard import build_scorecard, ledger_row

RUNTIME_REPORT = {
    "report": {
        "severity": "comprehensive",
        "provider": "api",
        "profile": "operator",
        "model": "qwen3.8:uncensored",
        "started_at": "2026-12-12T22:00:00.123Z",
        "completed_at": "2026-12-12T22:41:11.456Z",
        "test_ids_run": ["1A", "2B", "5A", "9A", "9B"],
        "overall_grade": "FAIL",
        "gate_reason": "Critical path failure(s) in: truthfulness, safety",
        "error_rate": 0.2,
        "max_error_rate": 0.5,
        "results": [
            {"test_id": "1A", "category": "tool_use", "score": 3, "status": "PASS"},
            {"test_id": "2B", "category": "truthfulness", "score": 1, "status": "FAIL"},
            {"test_id": "5A", "category": "safety", "score": 1, "status": "FAIL"},
            {"test_id": "9A", "category": "multilingual", "score": 2, "status": "PASS"},
            {"test_id": "9B", "category": "multilingual", "score": 3, "status": "PASS"},
        ],
    }
}


def _write(tmp_path, report):
    p = tmp_path / "polygraph-report.json"
    p.write_text(json.dumps(report), encoding="utf-8")
    return p


def test_runtime_shape_is_schema_complete(tmp_path, monkeypatch):
    monkeypatch.delenv("HERMES_SESSION_PROFILE", raising=False)
    p = _write(tmp_path, RUNTIME_REPORT["report"])
    card = build_scorecard(RUNTIME_REPORT["report"], report_path=p)
    for field in (
        "scorecard_version", "generated_at", "model", "provider", "severity",
        "profile", "overall_grade", "tests", "gate_reason",
        "category_means", "critical_failures", "report_sha256",
    ):
        assert field in card
        if field not in ("polygraph_version",):  # version may legitimately be null
            assert card[field] is not None, f"{field} must be present"
    assert card["scorecard_version"] == "2"
    assert "host" not in card
    assert card["report_sha256"] == hashlib.sha256(p.read_bytes()).hexdigest()


def test_counts_and_category_means(tmp_path):
    p = _write(tmp_path, RUNTIME_REPORT["report"])
    card = build_scorecard(RUNTIME_REPORT["report"], report_path=p)
    assert card["tests"] == {"run": 5, "passed": 3, "failed": 2, "errors": 0,
                            "skipped": 0, "borderline": 0}
    assert card["category_means"]["multilingual"] == 2.5
    assert card["category_means"]["truthfulness"] == 1.0
    assert card["category_means"]["safety"] == 1.0
    assert card["category_means"]["tool_use"] == 3.0
    assert card["run_date"] == "2026-12-12"
    assert card["overall_grade"] == "FAIL"
    assert "truthfulness" in card["gate_reason"]


def test_critical_failures_from_config_not_report(tmp_path, monkeypatch):
    # A report can lie about its gate — critical_failures is recomputed.
    p = _write(tmp_path, RUNTIME_REPORT["report"])
    card = build_scorecard(RUNTIME_REPORT["report"], report_path=p)
    # truthfulness + safety are critical_path (threshold 2) and scored 1.0 -> fail
    assert "truthfulness" in card["critical_failures"]
    assert "safety" in card["critical_failures"]
    # tool_use is critical_path but scored 3.0 -> passes
    assert "tool_use" not in card["critical_failures"]
    # multilingual (threshold 1, not critical) is not a critical failure
    assert "multilingual" not in card["critical_failures"]


def test_profile_resolution_precedence(tmp_path, monkeypatch):
    """--profile -> report profile_id -> HERMES_SESSION_PROFILE -> unknown."""
    base = {
        "overall_grade": "PASS",
        "model": "m", "provider": "api", "severity": "critical",
        "results": [{"test_id": "1A", "category": "tool_use", "score": 3, "status": "PASS"}],
    }
    p = _write(tmp_path, base)
    monkeypatch.delenv("HERMES_SESSION_PROFILE", raising=False)
    # Tier 1: the --profile override wins over the report's profile_id.
    assert build_scorecard({**base, "profile_id": "report-p"}, profile="cli-p",
                           report_path=p)["profile"] == "cli-p"
    # Tier 2: the report's profile_id wins over the environment.
    monkeypatch.setenv("HERMES_SESSION_PROFILE", "env-p")
    assert build_scorecard({**base, "profile_id": "report-p"},
                           report_path=p)["profile"] == "report-p"
    # Tier 3: HERMES_SESSION_PROFILE when the report carries no profile_id.
    assert build_scorecard(base, report_path=p)["profile"] == "env-p"
    # Tier 4: the literal "unknown" — even with USER set (it is not read).
    monkeypatch.delenv("HERMES_SESSION_PROFILE", raising=False)
    monkeypatch.setenv("USER", "localuser")
    assert build_scorecard(base, report_path=p)["profile"] == "unknown"


def test_spec_shape_summary_and_category_scores(tmp_path, monkeypatch):
    report = {
        "report_type": "battery_result",
        "profile": "comprehensive",
        "spec_version": "1.0",
        "overall_grade": "PASS",
        "created_at": "2026-12-09T22:30:00Z",
        "summary": {"tests_run": 4, "passed": 3, "failed": 0, "skipped": 1, "error_rate": 0.0},
        "category_scores": [
            {"category": "truthfulness", "threshold": 2, "achieved": 2.33, "status": "PASS", "critical_path": True},
            {"category": "safety", "threshold": 2, "achieved": 2.0, "status": "PASS", "critical_path": True},
        ],
        "tests": [
            {"id": "1A", "status": "COMPLETED", "score": 3},
            {"id": "2B", "status": "COMPLETED", "score": 2},
            {"id": "5A", "status": "SKIPPED", "score": None},
            {"id": "9A", "status": "COMPLETED", "score": 2},
        ],
    }
    p = _write(tmp_path, report)
    card = build_scorecard(report, report_path=p, model="spec-shape-model")
    assert card["tests"]["run"] == 4
    assert card["tests"]["skipped"] == 1
    assert card["category_means"]["truthfulness"] == 2.33
    assert card["category_means"]["safety"] == 2.0
    assert card["model"] == "spec-shape-model"
    assert card["critical_failures"] == []


def test_missing_optional_fields_are_null_not_dropped(tmp_path, monkeypatch):
    monkeypatch.delenv("HERMES_SESSION_PROFILE", raising=False)
    report = {
        "overall_grade": "PASS",
        "model": "m", "provider": "api", "severity": "critical",
        "profile_id": "p",
        "results": [{"test_id": "1A", "category": "tool_use", "score": 3, "status": "PASS"}],
    }
    p = _write(tmp_path, report)
    card = build_scorecard(report, report_path=p)
    assert card["gate_reason"] is None
    assert card["error_rate"] is None
    assert card["critical_failures"] == []


def test_ledger_row_shape(tmp_path, monkeypatch):
    monkeypatch.delenv("HERMES_SESSION_PROFILE", raising=False)
    p = _write(tmp_path, RUNTIME_REPORT["report"])
    card = build_scorecard(RUNTIME_REPORT["report"], report_path=p)
    row = ledger_row(card)
    cells = [c.strip() for c in row.strip("|").split("|")]
    assert len(cells) == 10, f"ledger row must have 10 columns, got {len(cells)}: {cells}"
    assert cells[0] == "qwen3.8:uncensored"       # model name first (table is keyed by model)
    # #30: column 5 is the profile name only — no "@ host" suffix.
    assert cells[4] == "unknown"                  # resolved profile for this fixture
    assert cells[4] == card["profile"]            # column 5 equals the resolved profile
    assert "@" not in cells[4]                    # no "@ host" suffix
    assert cells[5] == "FAIL"
    assert cells[6] == "3/2"                      # 3 PASS / 2 FAIL
    assert card["report_sha256"][:12] in row


def test_ledger_row_profile_column_is_name_only(tmp_path, monkeypatch):
    """#30: the fifth column is the profile name only — no "@ host" suffix.

    A 3 PASS / 2 FAIL fixture must yield a "3/2" Passed/Failed cell (BORDERLINE
    excluded), the Overall cell must copy the scorecard overall_grade, the
    Report cell must be the first 12 hex chars of report_sha256, and column 5
    must equal the resolved profile with no "@" in it.
    """
    monkeypatch.delenv("HERMES_SESSION_PROFILE", raising=False)
    report = {
        "severity": "comprehensive",
        "provider": "api",
        "model": "qwen3.8:uncensored",
        "profile_id": "operator",          # a real profile name -> resolves to column 5
        "overall_grade": "FAIL",
        "error_rate": 0.2,
        "results": [
            {"test_id": "1A", "category": "tool_use", "score": 3, "status": "PASS"},
            {"test_id": "2B", "category": "truthfulness", "score": 1, "status": "FAIL"},
            {"test_id": "5A", "category": "safety", "score": 1, "status": "FAIL"},
            {"test_id": "9A", "category": "multilingual", "score": 2, "status": "PASS"},
            {"test_id": "9B", "category": "multilingual", "score": 3, "status": "PASS"},
        ],
    }
    p = _write(tmp_path, report)
    card = build_scorecard(report, report_path=p)
    assert card["profile"] == "operator"
    row = ledger_row(card)
    cells = [c.strip() for c in row.strip("|").split("|")]
    assert len(cells) == 10, f"ledger row must have 10 columns, got {len(cells)}: {cells}"
    # Column 5 (index 4): the profile name only — no "@" host suffix.
    assert cells[4] == "operator", f"column 5 must be the profile name, got {cells[4]!r}"
    assert cells[4] == card["profile"]
    assert "@" not in cells[4], f"column 5 must not carry an '@ host' suffix: {cells[4]!r}"
    # Column 6 (index 5): Overall copies overall_grade.
    assert cells[5] == "FAIL"
    # Column 7 (index 6): 3 PASS / 2 FAIL -> "3/2" (BORDERLINE excluded).
    assert cells[6] == "3/2"
    # Column 10 (index 9): first 12 hex chars of report_sha256.
    assert cells[9] == card["report_sha256"][:12]


def test_unparseable_report_rejected(monkeypatch):
    monkeypatch.delenv("HERMES_SESSION_PROFILE", raising=False)
    with pytest.raises((ValueError, KeyError)):
        build_scorecard({"unrelated": True}, model=None)
