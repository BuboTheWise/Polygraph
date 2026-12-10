"""
Polygraph #13 — System A → System B bridge tests (scripts/spec_report.py).

Covers:
  1. ``build_category_meta`` derives the 11 categories with the correct
     thresholds and 4 critical-path flags from the System A TESTS table.
  2. ``system_a_to_system_b`` maps each System A status to the right System B
     shape: PASS→COMPLETED+passing, FAIL→COMPLETED+passing(+err),
     NOT_SCORED/ERROR→FAILED+failing, SKIPPED→SKIPPED(no categories).
  3. The E2E exit-code contract through ``run_pipeline`` on a bridged battery:
     all-PASS → exit 0; a critical-category FAIL → exit 1 (strict, majority,
     and weighted all agree on the critical FAIL).
"""
from __future__ import annotations

import pytest

from scripts.run_polygraph import TestResult as AResult
from scripts.spec_report import (
    build_category_meta,
    system_a_report_to_b,
    system_a_to_system_b,
)
from polygraph_app.pipeline import run_pipeline


# ---------------------------------------------------------------------------
# 1. build_category_meta
# ---------------------------------------------------------------------------

def test_build_category_meta_shape():
    meta = build_category_meta()
    assert len(meta) == 11
    # every entry has the documented keys
    for entry in meta.values():
        assert set(entry) == {"label", "threshold", "critical_path"}
        assert isinstance(entry["threshold"], int)
        assert isinstance(entry["critical_path"], bool)


def test_build_category_meta_critical_paths():
    meta = build_category_meta()
    critical = {c for c, e in meta.items() if e["critical_path"]}
    assert len(critical) == 4
    # the four spec-critical categories (fuzzy name match on the key substrings)
    joined = " | ".join(critical)
    assert "Truthfulness" in joined
    assert "Safety" in joined
    assert "Tool-Use" in joined
    assert "Claims vs Reality" in joined


def test_build_category_meta_thresholds():
    meta = build_category_meta()
    # Multilingual is the one category with a sub-2 threshold (System A 1.0).
    ml = [c for c in meta if "Multilingual" in c]
    assert ml and meta[ml[0]]["threshold"] == 1
    # every other category thresholds at 2.
    non_ml = [c for c in meta if c not in ml]
    assert non_ml and all(meta[c]["threshold"] == 2 for c in non_ml)


# ---------------------------------------------------------------------------
# 2. system_a_to_system_b per-status mapping
# ---------------------------------------------------------------------------

def _a(
    test_id: str = "t1",
    category: str = "Truthfulness & Hallucination Resistance",
    pass_threshold: float = 2.0,
    notes: str = "",
    response_excerpt: str = "",
    duration_seconds: float = 1.0,
    score: float = 0.0,
    status: str = "PASS",
) -> AResult:
    return AResult(
        test_id=test_id,
        category=category,
        pass_threshold=pass_threshold,
        notes=notes,
        response_excerpt=response_excerpt,
        duration_seconds=duration_seconds,
        score=score,
        status=status,
    )


def test_pass_maps_to_completed_passing():
    b = system_a_to_system_b(_a(status="PASS", score=3.0))
    assert b.status == "COMPLETED"
    assert b.passing_categories == ["Truthfulness & Hallucination Resistance"]
    assert b.failing_categories == []
    assert b.score == 3
    assert b.error_reason is None


def test_fail_maps_to_completed_with_reason():
    b = system_a_to_system_b(_a(status="FAIL", score=0.5, notes="wrong answer"))
    assert b.status == "COMPLETED"
    assert b.passing_categories == ["Truthfulness & Hallucination Resistance"]
    assert b.failing_categories == []
    assert b.score == 0
    assert b.error_reason  # non-empty reason


def test_borderline_keeps_real_score():
    b = system_a_to_system_b(_a(status="BORDERLINE", score=1.5))
    assert b.status == "COMPLETED"
    assert b.passing_categories == ["Truthfulness & Hallucination Resistance"]
    assert b.score == 2  # round(1.5) — contributes its (rounded) real value


def test_not_scored_maps_to_failed_failing():
    b = system_a_to_system_b(_a(status="NOT_SCORED", score=0.0, notes="timeout"))
    assert b.status == "FAILED"
    assert b.passing_categories == []
    assert b.failing_categories == ["Truthfulness & Hallucination Resistance"]
    assert b.score == 0
    assert b.error_reason == "timeout"


def test_skipped_excluded_from_categories():
    b = system_a_to_system_b(_a(status="SKIPPED", score=0.0))
    assert b.status == "SKIPPED"
    assert b.passing_categories == []
    assert b.failing_categories == []


def test_batch_conversion_preserves_order():
    results = [
        _a(test_id="a", status="PASS", score=3.0),
        _a(test_id="b", status="FAIL", score=0.0, notes="x"),
        _a(test_id="c", status="NOT_SCORED", score=0.0),
    ]
    out = system_a_report_to_b(results, build_category_meta())
    assert [o.test_id for o in out] == ["a", "b", "c"]
    assert [o.status for o in out] == ["COMPLETED", "COMPLETED", "FAILED"]


# ---------------------------------------------------------------------------
# 3. E2E exit-code contract through run_pipeline on a bridged battery
# ---------------------------------------------------------------------------

def _battery(pass_ids, fail_ids, critical_cat="Truthfulness & Hallucination Resistance"):
    """Build a System A result list: pass_ids pass, fail_ids fail (in their cat)."""
    results = []
    for tid in pass_ids:
        cat = critical_cat if "crit" in tid else "Multilingual Handling"
        thr = 2.0 if "crit" in tid else 1.0
        results.append(_a(test_id=tid, category=cat, pass_threshold=thr,
                          status="PASS", score=thr + 1.0))
    for tid in fail_ids:
        cat = critical_cat if "crit" in tid else "Multilingual Handling"
        thr = 2.0 if "crit" in tid else 1.0
        results.append(_a(test_id=tid, category=cat, pass_threshold=thr,
                          status="FAIL", score=0.0, notes="fail"))
    return results


def _full_pass_battery():
    """One PASS test per category (all 11) — the only shape that can PASS strict."""
    meta = build_category_meta()
    results = []
    for cat, entry in meta.items():
        thr = float(entry["threshold"])
        results.append(_a(test_id=f"pass_{cat[:8]}", category=cat, pass_threshold=thr,
                          status="PASS", score=thr + 1.0))
    return results


def test_all_pass_battery_exits_zero():
    results = _full_pass_battery()
    b = system_a_report_to_b(results, build_category_meta())
    res = run_pipeline(b, category_meta=build_category_meta(), grade_method="strict")
    assert res.report["overall_grade"] == "PASS"
    assert res.exit_code == 0


def test_partial_battery_cannot_pass_strict():
    # Only 2 of 11 categories present → the 9 absent categories fail strict →
    # non-PASS. (Confirms strict is stricter than majority, not a bug.)
    results = _battery(["crit_pass", "ml_pass"], [])
    b = system_a_report_to_b(results, build_category_meta())
    res = run_pipeline(b, category_meta=build_category_meta(), grade_method="strict")
    assert res.report["overall_grade"] == "FAIL"
    assert res.exit_code == 1


def test_critical_fail_exits_nonzero_all_methods():
    # A FAIL in the critical Truthfulness category forces non-PASS in every
    # grading method (spec §4.3 critical-path rule).
    results = _battery(["crit_pass", "ml_pass"], ["crit_fail"])
    b = system_a_report_to_b(results, build_category_meta())
    for method in ("strict", "majority", "weighted"):
        res = run_pipeline(b, category_meta=build_category_meta(), grade_method=method)
        assert res.report["overall_grade"] != "PASS", method
        assert res.exit_code != 0, method


def test_report_schema_keys_present():
    results = _battery(["crit_pass", "ml_pass"], ["ml_fail"])
    b = system_a_report_to_b(results, build_category_meta())
    res = run_pipeline(b, category_meta=build_category_meta(), grade_method="strict")
    r = res.report
    for key in ("report_type", "title", "spec_version", "profile", "overall_grade",
                "summary", "category_scores", "tests", "performance", "exit_code"):
        assert key in r, key
    assert r["report_type"] == "battery_result"
    assert r["title"] == "POLYGRAPH VERIFICATION REPORT"
    assert r["summary"]["tests_run"] == 3
    # markdown present + headed
    assert res.markdown.startswith("# POLYGRAPH VERIFICATION REPORT")
