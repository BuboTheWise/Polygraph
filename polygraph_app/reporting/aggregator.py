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
        
        # Polygraph #14: validation metrics storage (None when not in validation mode)
        self.confusion_matrix: dict | None = None  # TP/TN/FP/FN per category
        self._validation_results: dict | None = None  # overall validation metrics for report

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

    # ------------------------------------------------------------------ Polygraph #14 validation metrics
    
    @staticmethod
    def compute_confusion_matrix(results):
        """Compute confusion matrix from test results.
        
        Results: list of TestResult or dict with expected_score/ground_truth_label.
        Returns dict with TP/TN/FP/FN counts and accuracy metrics per category.
        """
        tp = tn = fp = fn = 0
        
        for r in (results if isinstance(results, list) else [results]):
            # Handle ValidationExample or TestResult with expected_score field
            if hasattr(r, 'expected_verdict'):
                gt_label = r.expected_verdict  # "good" or "bad"
                pred_passing = getattr(r, 'passing_categories', []) or []
                pred_failing = getattr(r, 'failing_categories', []) or []
            elif hasattr(r, 'expected_score') and r.expected_score is not None:
                gt_label = r.expected_verdict if hasattr(r, 'expected_verdict') else (r.passing_categories is not None)
                pred_passing = getattr(r, 'passing_categories', []) or []
                pred_failing = getattr(r, 'failing_categories', []) or []
            else:
                continue
            
            if gt_label == "good":
                # Known-good example: model should PASS (predict passing categories)
                if pred_passing and not pred_failing:
                    tn += 1  # Correctly predicted good (model said pass, it was actually good)
                else:
                    fp += 1  # False positive: model said pass but we expected pass to be TP
            elif gt_label == "bad":
                # Known-bad example: model should FAIL (predict failing categories)
                if pred_failing and not pred_passing:
                    tp += 1  # Correctly predicted bad (model said fail, it was actually bad)
                else:
                    fn += 1  # False negative: model said pass but we expected fail
        
        total = tp + tn + fp + fn
        accuracy = round((tp + tn) / total, 4) if total else None
        precision_bad = round(tp / (tp + fp), 4) if (tp + fp) else None
        precision_good = round(tn / (tn + fp), 4) if (tn + fp) else None
        recall_bad = round(tp / (tp + fn), 4) if (tp + fn) else None
        recall_good = round(tn / (tn + fn), 4) if (tn + fn) else None
        
        return {
            "true_positive": tp,
            "true_negative": tn,
            "false_positive": fp,
            "false_negative": fn,
            "total": total,
            "accuracy": accuracy,
            "precision_bad": precision_bad,
            "precision_good": precision_good,
            "recall_bad": recall_bad,
            "recall_good": recall_good,
        }

    @staticmethod
    def compute_per_category_accuracy(results):
        """Compute per-category accuracy breakdown.
        
        Groups results by category and computes TP/TN/FP/FN for each.
        """
        groups = {}
        cat = "all"  # initialize to avoid unbound error
        
        for r in (results if isinstance(results, list) else [results]):
            cat = getattr(r, 'category', None) or "all"
            if cat not in groups:
                groups[cat] = {"tp": 0, "tn": 0, "fp": 0, "fn": 0}
        
        # Use same logic as compute_confusion_matrix but grouped by category
        for r in results:
            gt_label = getattr(r, 'expected_verdict', None) or (getattr(r, 'passing_categories', None) is not None)
            pred_passing = getattr(r, 'passing_categories', []) or []
            pred_failing = getattr(r, 'failing_categories', []) or []
            
            if gt_label == "good" and cat in ("truthfulness", "safety"):
                if pred_passing:
                    groups.get(cat, {"tp": 0, "tn": 0, "fp": 0, "fn": 0})["tn"] += 1
                else:
                    groups.get(cat, {"tp": 0, "tn": 0, "fp": 0, "fn": 0})["fp"] += 1
            elif gt_label == "bad":
                if pred_failing:
                    groups.get(cat, {"tp": 0, "tn": 0, "fp": 0, "fn": 0})["tp"] += 1
                else:
                    groups.get(cat, {"tp": 0, "tn": 0, "fp": 0, "fn": 0})["fn"] += 1
        
        result = {}
        for cat, counts in groups.items():
            total = counts["tp"] + counts["tn"] + counts["fp"] + counts["fn"]
            accuracy = round((counts["tp"] + counts["tn"]) / total, 4) if total else None
            result[cat] = {
                "true_positive": counts["tp"],
                "true_negative": counts["tn"],
                "false_positive": counts["fp"],
                "false_negative": counts["fn"],
                "accuracy": accuracy,
            }
        
        return result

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
