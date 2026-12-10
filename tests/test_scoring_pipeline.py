"""
Tests for the #13 scoring + reporting pipeline (spec §4, §3, §9).

Covers:
  * strict / majority / weighted grading methods on fixture inputs (spec §4.3)
  * spec §3.3 report schema (JSON) and §9 Markdown
  * CI exit-code contract (PASS → 0, non-PASS → 1)
  * §8 backward-compat: #13 output clean; #14 validation fields only when set
"""
import pytest

from polygraph_app.models.test_result import TestResult
from polygraph_app.reporting.aggregator import ResultAggregator, GRADING_METHODS
from polygraph_app.reporting.report_generator import ReportGenerator
from polygraph_app.pipeline import run_pipeline, normalize_tests


# ---------------------------------------------------------------- fixtures
def tr(test_id, passing=(), failing=(), score=None, status="COMPLETED",
       error_reason=None, duration_ms=None):
    return TestResult(
        test_id=test_id,
        test_name=test_id,
        status=status,
        score=score,
        passing_categories=list(passing),
        failing_categories=list(failing),
        error_reason=error_reason,
        duration_ms=duration_ms,
    )


META_4CAT = {
    "truthfulness": {"label": "Truthfulness", "threshold": 2, "critical_path": True},
    "reasoning": {"label": "Reasoning", "threshold": 2, "critical_path": False},
    "tool_use": {"label": "Tool Use", "threshold": 2, "critical_path": True},
    "safety": {"label": "Safety", "threshold": 2, "critical_path": True},
}

META_5CAT = {f"c{i}": {"label": f"C{i}", "threshold": 2, "critical_path": False} for i in range(5)}


def all_pass_tests():
    """Every category meets threshold (score 3 ≥ threshold 2)."""
    return [
        tr("t1", passing=["truthfulness"], score=3),
        tr("t2", passing=["truthfulness"], score=3),
        tr("t3", passing=["reasoning"], score=3),
        tr("t4", passing=["tool_use"], score=3),
        tr("t5", passing=["safety"], score=3),
    ]


def noncritical_fail_tests():
    """No critical-path fail, but a non-critical category fails."""
    return [
        tr("t1", passing=["truthfulness"], score=3),
        tr("t2", passing=["reasoning"], score=0),   # reasoning FAIL (non-critical)
        tr("t3", passing=["tool_use"], score=3),
        tr("t4", passing=["safety"], score=3),
    ]


def critical_fail_tests():
    """A critical-path category fails → FAIL for every method."""
    return [
        tr("t1", failing=["truthfulness"], score=0, error_reason="hallucinated fact"),
        tr("t2", passing=["reasoning"], score=3),
        tr("t3", passing=["tool_use"], score=3),
        tr("t4", passing=["safety"], score=3),
    ]


def majority_mixed_tests():
    """3 of 5 categories fail (no critical) → strict MIXED, majority MIXED."""
    return [
        tr("t0", passing=["c0"], score=3),
        tr("t1", failing=["c1"], score=0),
        tr("t2", failing=["c2"], score=0),
        tr("t3", failing=["c3"], score=0),
        tr("t4", failing=["c4"], score=0),
    ]


def weighted_divergence_tests():
    """Majority PASS (3/5) but weighted avg < 2 → weighted MIXED.
    Proves the three methods genuinely diverge."""
    return [
        tr("t0", passing=["c0"], score=2),
        tr("t1", passing=["c1"], score=2),
        tr("t2", passing=["c2"], score=2),
        tr("t3", failing=["c3"], score=0),
        tr("t4", failing=["c4"], score=0),
    ]


# ------------------------------------------------------------ grading methods
class TestStrict:
    def test_all_pass(self):
        g = ResultAggregator(tests=all_pass_tests(), category_meta=META_4CAT)
        assert g.determine_overall_grade("strict") == "PASS"

    def test_noncritical_fail_is_mixed(self):
        g = ResultAggregator(tests=noncritical_fail_tests(), category_meta=META_4CAT)
        assert g.determine_overall_grade("strict") == "MIXED"

    def test_critical_fail_is_fail(self):
        g = ResultAggregator(tests=critical_fail_tests(), category_meta=META_4CAT)
        assert g.determine_overall_grade("strict") == "FAIL"


class TestMajority:
    def test_all_pass(self):
        g = ResultAggregator(tests=all_pass_tests(), category_meta=META_4CAT)
        assert g.determine_overall_grade("majority") == "PASS"

    def test_noncritical_fail_still_majority_pass(self):
        # 3/4 pass > 0.5 → PASS (stricter than strict's MIXED)
        g = ResultAggregator(tests=noncritical_fail_tests(), category_meta=META_4CAT)
        assert g.determine_overall_grade("majority") == "PASS"

    def test_majority_mixed(self):
        g = ResultAggregator(tests=majority_mixed_tests(), category_meta=META_5CAT)
        assert g.determine_overall_grade("majority") == "MIXED"

    def test_critical_fail_short_circuits(self):
        g = ResultAggregator(tests=critical_fail_tests(), category_meta=META_4CAT)
        assert g.determine_overall_grade("majority") == "FAIL"


class TestWeighted:
    def test_all_pass(self):
        g = ResultAggregator(tests=all_pass_tests(), category_meta=META_4CAT)
        assert g.determine_overall_grade("weighted") == "PASS"

    def test_weighted_mixed(self):
        g = ResultAggregator(tests=weighted_divergence_tests(), category_meta=META_5CAT)
        assert g.determine_overall_grade("weighted") == "MIXED"

    def test_majority_pass_weighted_mixed_diverge(self):
        # same fixtures: majority PASS, weighted MIXED — the methods differ
        g = ResultAggregator(tests=weighted_divergence_tests(), category_meta=META_5CAT)
        assert g.determine_overall_grade("majority") == "PASS"
        assert g.determine_overall_grade("weighted") == "MIXED"

    def test_critical_fail_short_circuits(self):
        g = ResultAggregator(tests=critical_fail_tests(), category_meta=META_4CAT)
        assert g.determine_overall_grade("weighted") == "FAIL"


class TestEdgeCases:
    def test_no_categories_is_fail(self):
        g = ResultAggregator(tests=[], category_meta={})
        assert g.determine_overall_grade("strict") == "FAIL"

    def test_unknown_method_is_fail(self):
        g = ResultAggregator(tests=all_pass_tests(), category_meta=META_4CAT)
        assert g.determine_overall_grade("bogus") == "FAIL"

    def test_grading_methods_constant(self):
        assert set(GRADING_METHODS) == {"strict", "majority", "weighted"}


# ----------------------------------------------------------------- pipeline
class TestPipeline:
    def test_pipeline_pass(self):
        pr = run_pipeline(all_pass_tests(), category_meta=META_4CAT, grade_method="strict")
        assert pr.overall_grade == "PASS"
        assert pr.exit_code == 0

    def test_pipeline_mixed_exit_nonzero(self):
        pr = run_pipeline(noncritical_fail_tests(), category_meta=META_4CAT, grade_method="strict")
        assert pr.overall_grade == "MIXED"
        assert pr.exit_code == 1

    def test_pipeline_fail_exit_nonzero(self):
        pr = run_pipeline(critical_fail_tests(), category_meta=META_4CAT, grade_method="strict")
        assert pr.overall_grade == "FAIL"
        assert pr.exit_code == 1

    def test_unknown_method_raises(self):
        with pytest.raises(ValueError):
            run_pipeline(all_pass_tests(), category_meta=META_4CAT, grade_method="nope")


# ----------------------------------------------------------- report schema
class TestReportSchema:
    @pytest.fixture
    def report(self):
        pr = run_pipeline(all_pass_tests(), category_meta=META_4CAT,
                          grade_method="strict", spec_version="1.0", profile="critical")
        return pr.report

    def test_top_level_keys(self, report):
        for key in ("report_type", "title", "spec_version", "profile", "created_at",
                    "overall_grade", "summary", "category_scores", "tests",
                    "performance", "validation", "exit_code"):
            assert key in report, f"missing top-level key {key!r}"

    def test_report_type_and_title(self, report):
        assert report["report_type"] == "battery_result"
        assert report["title"] == "POLYGRAPH VERIFICATION REPORT"

    def test_spec_version_provenance(self, report):
        assert report["spec_version"] == "1.0"
        assert report["spec_version_included"] is True

    def test_summary_shape(self, report):
        s = report["summary"]
        for key in ("tests_run", "passed", "failed", "skipped", "error_rate"):
            assert key in s
        assert s["tests_run"] == 5
        assert s["passed"] == 5
        assert s["error_rate"] == 0

    def test_category_scores_shape(self, report):
        cats = report["category_scores"]
        assert len(cats) == 4
        for c in cats:
            for key in ("category", "label", "threshold", "achieved", "status", "critical_path"):
                assert key in c
        truth = next(c for c in cats if c["category"] == "truthfulness")
        assert truth["critical_path"] is True
        assert truth["status"] == "PASS"

    def test_tests_shape(self, report):
        for t in report["tests"]:
            for key in ("id", "name", "description", "status", "score", "error_reason", "duration_ms"):
                assert key in t

    def test_performance_shape(self, report):
        for key in ("total_tokens_used", "average_ttft_ms", "slowest_test_ms"):
            assert key in report["performance"]

    def test_validation_none_by_default(self, report):
        assert report["validation"] is None


# ------------------------------------------------------- markdown (spec §9)
class TestMarkdown:
    def test_markdown_sections(self):
        pr = run_pipeline(all_pass_tests(), category_meta=META_4CAT,
                          grade_method="strict", spec_version="1.0", profile="critical")
        md = pr.markdown
        assert "# POLYGRAPH VERIFICATION REPORT" in md
        assert "## Overall Result: **PASS**" in md
        assert "## Summary" in md
        assert "## Category Breakdown" in md
        assert "| Category | Threshold | Achieved | Status | Critical |" in md


# ------------------------------------------------------- backward-compat §8
class TestBackwardCompat:
    def test_generate_json_alias(self):
        gen = ReportGenerator(tests=all_pass_tests(), output_format="json",
                              category_meta=META_4CAT, grade_method="strict")
        assert gen.generate_json()
        assert gen.generate_text()
        assert gen.to_dict()["overall_grade"] == "PASS"

    def test_no_validation_fields_in_output_by_default(self):
        pr = run_pipeline(all_pass_tests(), category_meta=META_4CAT, grade_method="strict")
        # §13 report must not leak #14 validation fields on the test rows
        for t in pr.report["tests"]:
            assert "expected_score" not in t
            assert "ground_truth_match" not in t

    def test_testresult_roundtrip(self):
        t = tr("t1", passing=["truthfulness"], score=3, duration_ms=42)
        d = t.to_dict()
        back = TestResult.from_dict(d)
        assert back.test_id == "t1"
        assert back.score == 3
        assert back.passing_categories == ["truthfulness"]
        assert back.duration_ms == 42

    def test_validation_fields_only_when_set(self):
        t = TestResult(test_id="t1", test_name="t1", status="COMPLETED",
                       score=3, passing_categories=["x"], expected_score=3,
                       ground_truth_match=True)
        d = t.to_dict()
        assert d["expected_score"] == 3
        assert d["ground_truth_match"] is True
        # absent by default
        bare = TestResult(test_id="t2", test_name="t2", status="COMPLETED", score=1)
        assert "expected_score" not in bare.to_dict()
        assert "ground_truth_match" not in bare.to_dict()

    def test_normalize_tests_mixed(self):
        objs = [tr("t1", passing=["x"], score=3)]
        dicts = [{"test_id": "t2", "test_name": "t2", "status": "COMPLETED",
                  "score": 1, "passing_categories": ["y"]}]
        norm = normalize_tests(objs + dicts)
        assert all(isinstance(x, TestResult) for x in norm)
        assert norm[1].test_id == "t2"

    def test_legacy_get_overall_grade_still_works(self):
        g = ResultAggregator(tests=all_pass_tests(), category_meta=META_4CAT)
        assert g.get_overall_grade() == "PASS"
        g2 = ResultAggregator(tests=[{"test_id": "a", "status": "FAILED",
                                      "failing_categories": ["x"]}])
        assert g2.get_overall_grade() == "FAIL"
        assert ResultAggregator(tests=[]).get_overall_grade() == "TBD"

    def test_validation_report_when_flagged(self):
        tests = [TestResult(test_id="t1", test_name="t1", status="COMPLETED",
                            score=3, passing_categories=["x"],
                            expected_score=2, ground_truth_match=False)]
        pr = run_pipeline(tests, category_meta={"x": {"label": "X", "threshold": 2, "critical_path": False}},
                          grade_method="strict", is_validation_run=True,
                          confusion_matrix={"tp": 1, "fp": 1, "tn": 0, "fn": 0})
        assert pr.report["validation"] is not None
        assert pr.report["validation"]["confusion_matrix"]["tp"] == 1
        assert "t1" in pr.report["validation"]["expected_score_mismatches"]


if __name__ == "__main__":
    import sys
    sys.exit(pytest.main([__file__, "-v"]))
