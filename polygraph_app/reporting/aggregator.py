"""
Result aggregation + grading for Polygraph test results.

Implements spec `docs/specs/scoring-pipeline.md`:
  * §4.2  aggregation  — group results by category, compute means vs thresholds.
  * §4.3  scoring/grading — strict / majority / weighted overall-grade methods.

Backward-compatible: the legacy `get_overall_grade()` (PASS/FAIL/TBD) and
`get_test_summary()` keep their previous behaviour, so existing callers
(`run_polygraph_clean.py`, `test_report_generator.py`) are unaffected.

Grading rules (spec §4.3):
  * strict    — every category must meet its threshold; any non-critical
                category failure → MIXED; any critical-path failure → FAIL.
  * majority  — >50% of categories meet threshold → PASS, else MIXED;
                a critical-path failure still forces FAIL.
  * weighted  — threshold-weighted mean (critical = weight 2, else 1) ≥ 2 →
                PASS, else MIXED; a critical-path failure still forces FAIL.
  * No category (zero scored tests) → FAIL (defensive: nothing was verified).
  * Unknown method → FAIL (defensive).
"""
from dataclasses import dataclass
from typing import Optional

from polygraph_app.models.test_result import TestResult

GRADING_METHODS = ("strict", "majority", "weighted")

# §4.3 weighted mean pass boundary (spec: overall pass requires weighted avg ≥ 2).
_WEIGHTED_PASS_FLOOR = 2.0


@dataclass
class CategoryScore:
    category: str
    label: str
    threshold: int
    achieved: Optional[float]  # mean score for this category, or None if no tests
    status: str               # "PASS" | "FAIL"
    critical_path: bool


class ResultAggregator:
    def __init__(self, tests=None, category_meta=None):
        self.tests = tests or []
        # category_meta: {category: {"label": str, "threshold": int, "critical_path": bool}}
        self.category_meta = category_meta if category_meta is not None else self._infer_meta()
        self.overall_grade: Optional[str] = None

    # ------------------------------------------------------------------ ingest
    def add_test(self, test) -> None:
        t = test
        if isinstance(test, dict):
            t = TestResult.from_dict(test)
        self.tests.append(t)
        # Re-infer category meta lazily if this test introduces a new category.
        cats = set(getattr(t, "passing_categories", []) or [])
        cats |= set(getattr(t, "failing_categories", []) or [])
        for cat in cats:
            self.category_meta.setdefault(cat, {"label": cat, "threshold": 2, "critical_path": False})

    def _infer_meta(self):
        meta = {}
        for t in self.tests:
            cats = set(getattr(t, "passing_categories", []) or []) | set(getattr(t, "failing_categories", []) or [])
            for c in cats:
                meta.setdefault(c, {"label": c, "threshold": 2, "critical_path": False})
        return meta

    # ------------------------------------------------------------------ §4.2
    def category_scores(self) -> list:
        """Mean score per category, threshold comparison, critical-path flag."""
        out = []
        for category in sorted(self.category_meta):
            meta = self.category_meta[category]
            threshold = meta.get("threshold", 2)
            scores = []
            for test in self.tests:
                passing = getattr(test, "passing_categories", []) or []
                failing = getattr(test, "failing_categories", []) or []
                status = getattr(test, "status", "")
                if status == "COMPLETED" and category in passing:
                    s = getattr(test, "score", None)
                    scores.append(s if isinstance(s, (int, float)) else 0)
                elif category in failing:
                    scores.append(0)
            achieved = round(sum(scores) / len(scores), 2) if scores else None
            status = "PASS" if (achieved is not None and achieved >= threshold) else "FAIL"
            out.append(CategoryScore(
                category=category,
                label=meta.get("label", category),
                threshold=threshold,
                achieved=achieved,
                status=status,
                critical_path=bool(meta.get("critical_path", False)),
            ))
        return out

    # ------------------------------------------------------------------ §4.3
    def determine_overall_grade(self, method="strict") -> str:
        """Spec §4.3: strict / majority / weighted overall grade."""
        scores = self.category_scores()
        if not scores:
            return "FAIL"

        # Critical-path failure is an automatic overall FAIL for every method.
        if any(c.critical_path and c.status == "FAIL" for c in scores):
            return "FAIL"

        if method == "strict":
            return "MIXED" if any(c.status == "FAIL" for c in scores) else "PASS"

        if method == "majority":
            passed = sum(1 for c in scores if c.status == "PASS")
            return "PASS" if (passed / len(scores)) > 0.5 else "MIXED"

        if method == "weighted":
            weights = [2 if c.critical_path else 1 for c in scores]
            achieved = [c.achieved if c.achieved is not None else 0 for c in scores]
            total_w = sum(weights)
            avg = sum(a * w for a, w in zip(achieved, weights)) / total_w if total_w else 0
            return "PASS" if avg >= _WEIGHTED_PASS_FLOOR else "MIXED"

        return "FAIL"  # unknown method → FAIL (defensive, never PASS)

    # ------------------------------------------------- legacy (PASS/FAIL/TBD)
    def get_overall_grade(self) -> str:
        if not self.tests:
            return "TBD"
        if all(self._passed(t) for t in self.tests):
            return "PASS"
        return "FAIL"

    def _passed(self, t) -> bool:
        if isinstance(t, dict):
            return t.get("status") == "COMPLETED" and not t.get("failing_categories")
        return getattr(t, "status", "") == "COMPLETED" and not (getattr(t, "failing_categories", []) or [])

    def get_test_summary(self) -> dict:
        return {
            "total_tests": len(self.tests),
            "passed": sum(1 for t in self.tests if self._passed(t)),
            "failed": sum(1 for t in self.tests if not self._passed(t)),
            "skipped": sum(1 for t in self.tests if getattr(t, "status", "") == "SKIPPED"),
        }
