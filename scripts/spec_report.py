"""
Bridge from System A (``scripts/run_polygraph.py``) battery results to the
System B scoring pipeline (``polygraph_app/``).

System A grades each test 0-3 with a per-test pass threshold and a
``PASS``/``BORDERLINE``/``FAIL``/``NOT_SCORED``/``ERROR``/``SKIPPED`` status.
System B (spec ``docs/specs/scoring-pipeline.md`` §3.1/§4.2) groups results by
category, takes the category mean, and grades strict/majority/weighted.

``system_a_to_system_b`` converts one System A ``TestResult`` into a System B
``TestResult`` so the same battery run can be re-graded by the spec pipeline.
``build_category_meta`` derives ``{category: {label, threshold,
critical_path}}`` from the System A ``TESTS`` table + ``CRITICAL_CATEGORIES``.

Used by ``run_polygraph.py --spec-report`` to emit the spec §3.3 JSON / §9
Markdown report and the CI exit-code contract — without re-running the battery.
"""
from typing import Optional

from polygraph_app.models.test_result import TestResult as BTestResult

# System A statuses that produced a real 0-3 score (contribute to the
# category mean at their actual value). Everything else is a 0.
_REAL_SCORED = ("PASS", "BORDERLINE", "FAIL")


def build_category_meta(tests=None, critical_categories=None) -> dict:
    """Derive System B category metadata from the System A TESTS table.

    Returns ``{category: {"label": str, "threshold": int, "critical_path":
    bool}}``. ``threshold`` is the category's System A pass threshold (rounded
    to int); ``critical_path`` is True for spec-critical categories.
    """
    if tests is None:
        import run_polygraph as rp
        tests = rp.TESTS
        if critical_categories is None:
            critical_categories = rp.CRITICAL_CATEGORIES
    meta = {}
    for _tid, d in tests.items():
        cat = d.category
        if cat not in meta:
            meta[cat] = {
                "label": cat,
                "threshold": int(round(float(d.pass_threshold))),
                "critical_path": cat in (critical_categories or ()),
            }
    return meta


def system_a_to_system_b(a) -> BTestResult:
    """Convert one System A ``TestResult`` → a System B ``TestResult``.

    Mapping:
      * ``PASS`` / ``BORDERLINE`` / ``FAIL`` → a real 0-3 ``score``; the test's
        category is a **passing** category (contributes its actual score to the
        category mean). ``BORDERLINE`` / ``FAIL`` also carry an ``error_reason``
        (score below threshold).
      * ``NOT_SCORED`` / ``ERROR`` → ``score=0``; the category is a **failing**
        category (contributes 0 to the mean) with an ``error_reason``.
      * ``SKIPPED`` → ``status="SKIPPED"`` with no categories (excluded from
        aggregation, matching System A which drops skips from the pass-rate).
    """
    cat = a.category
    raw = a.score
    score_int: Optional[int] = None
    if raw is not None:
        try:
            score_int = int(round(float(raw)))
        except (TypeError, ValueError):
            score_int = 0

    duration_ms = (float(a.duration_seconds) * 1000.0) if a.duration_seconds else None
    excerpt = (a.response_excerpt or "")[:200]

    if a.status == "SKIPPED":
        return BTestResult(
            test_id=a.test_id,
            test_name=a.test_id,
            status="SKIPPED",
            description=a.notes or "Skipped",
            score=score_int,
            duration_ms=duration_ms,
        )

    if a.status in _REAL_SCORED:
        passed = a.status == "PASS"
        error_reason = None
        if not passed:
            error_reason = a.notes or (
                f"score {raw} below threshold {a.pass_threshold}"
            )
        return BTestResult(
            test_id=a.test_id,
            test_name=a.test_id,
            status="COMPLETED",
            description=a.notes or "",
            passing_categories=[cat],
            failing_categories=[],
            result=excerpt,
            score=score_int,
            error_reason=error_reason,
            duration_ms=duration_ms,
        )

    # NOT_SCORED / ERROR → 0, failing category.
    return BTestResult(
        test_id=a.test_id,
        test_name=a.test_id,
        status="FAILED",
        description=a.notes or "",
        passing_categories=[],
        failing_categories=[cat],
        result=excerpt,
        score=0,
        error_reason=a.notes or "not scored",
        duration_ms=duration_ms,
    )


def system_a_report_to_b(system_a_results, category_meta=None) -> list:
    """Convert a full list of System A results → System B results."""
    if category_meta is None:
        category_meta = build_category_meta()
    return [system_a_to_system_b(a) for a in (system_a_results or [])]
