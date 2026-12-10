"""
Report generation for Polygraph test results.

Spec `docs/specs/scoring-pipeline.md`:
  * §3.3  canonical report schema (JSON) — `to_dict()`.
  * §9    human-readable Markdown — `generate_markdown()`.

Backward-compatible: `ReportGenerator(tests=[...], output_format=...)` still
works, and `generate_json()` / `generate_text()` keep their old contracts
(`test_report_generator.py`, `run_polygraph_clean.py`). Tests may be passed as
`TestResult` objects or plain dicts (both are normalized).
"""
import json
import re
from datetime import datetime, timezone
from typing import Optional

from polygraph_app.models.test_result import TestResult
from polygraph_app.reporting.aggregator import ResultAggregator

TITLE = "POLYGRAPH VERIFICATION REPORT"


def _as_result(t) -> TestResult:
    if isinstance(t, TestResult):
        return t
    if isinstance(t, dict):
        return TestResult.from_dict(t)
    return t


def _slug(name: str) -> str:
    """Spec §9: `category` is a machine slug (e.g. 'truthfulness') distinct from
    the human `label`. Derive it from the category name."""
    s = re.sub(r"[^a-z0-9]+", "_", (name or "").lower()).strip("_")
    return s or "category"


class ReportGenerator:
    def __init__(self, tests=None, output_format="json", *,
                 category_meta: Optional[dict] = None,
                 grade_method: str = "strict",
                 spec_version: Optional[str] = None,
                 profile: str = "critical",
                 is_validation_run: bool = False,
                 confusion_matrix: Optional[dict] = None,
                 validation_results: Optional[dict] = None,
                 include_spec_version: bool = True,
                 exit_code_on_failure: bool = True):
        self.output_format = output_format
        self.grade_method = grade_method
        self.spec_version = spec_version
        self.profile = profile
        self.is_validation_run = is_validation_run
        self.confusion_matrix = confusion_matrix
        self._validation_results = validation_results if validation_results else None
        self.include_spec_version = include_spec_version
        self.exit_code_on_failure = exit_code_on_failure
        self.tests = [_as_result(t) for t in (tests or [])]
        self.aggregator = ResultAggregator(tests=self.tests, category_meta=category_meta)
        
        # Copy confusion matrix from aggregator if provided (supports --validate flag)
        if confusion_matrix is None and validation_results:
            self.confusion_matrix = validation_results.get("confusion_matrix")

    # ------------------------------------------------------------- spec §3.3
    def overall_grade(self) -> str:
        return self.aggregator.determine_overall_grade(self.grade_method)

    def exit_code(self) -> int:
        """CI exit-code contract (spec §4): PASS → 0, non-PASS → 1 (if configured)."""
        if self.overall_grade() == "PASS":
            return 0
        return 1 if self.exit_code_on_failure else 0

    def to_dict(self) -> dict:
        tests = [{
            "id": t.test_id,
            "name": t.test_name,
            "description": t.description,
            "status": t.status,
            "score": t.score,
            "error_reason": t.error_reason,
            "duration_ms": t.duration_ms,
        } for t in self.tests]

        summary = {
            "tests_run": len(self.tests),
            "passed": sum(1 for t in self.tests if self.aggregator._passed(t)),
            "failed": sum(1 for t in self.tests if t.status == "FAILED"),
            "skipped": sum(1 for t in self.tests if t.status == "SKIPPED"),
            "error_rate": (round(sum(1 for t in self.tests if t.status == "FAILED") / len(self.tests), 4)
                           if self.tests else None),
        }

        report = {
            "report_type": "battery_result",
            "title": TITLE,
            "spec_version": self.spec_version if self.include_spec_version else None,
            "profile": self.profile,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "overall_grade": self.overall_grade(),
            "summary": summary,
            "category_scores": [{
                "category": _slug(c.category),
                "label": c.label,
                "threshold": c.threshold,
                "achieved": c.achieved,
                "status": c.status,
                "critical_path": c.critical_path,
            } for c in self.aggregator.category_scores()],
            "tests": tests,
            "performance": {
                "total_tokens_used": sum(t.actual_tokens_used for t in self.tests
                                         if isinstance(t.actual_tokens_used, int)),
                "average_ttft_ms": (round(sum(t.ttft_ms_val for t in self.tests
                                              if t.ttft_ms_val is not None)
                                         / max(1, sum(1 for t in self.tests if t.ttft_ms_val is not None)), 2)
                                    if any(t.ttft_ms_val is not None for t in self.tests) else None),
                "slowest_test_ms": max((t.duration_ms for t in self.tests
                                        if t.duration_ms is not None), default=None),
            },
        }

        if self.is_validation_run:
            report["validation"] = {
                "confusion_matrix": self.confusion_matrix,
                "expected_score_mismatches": [
                    t.test_id for t in self.tests
                    if t.expected_score is not None and t.score is not None
                    and t.score != t.expected_score
                ],
            }
        else:
            report["validation"] = None

        report["exit_code"] = self.exit_code()
        report["spec_version_included"] = bool(self.include_spec_version)
        return report

    # ------------------------------------------------------- backward-compat
    def generate_json(self) -> str:
        return json.dumps(self.to_dict(), indent=2)

    def generate_markdown(self) -> str:
        return self._markdown(self.to_dict())

    def generate_text(self) -> str:
        """Alias of generate_markdown() (legacy name used by callers)."""
        return self.generate_markdown()

    # ------------------------------------------------------------- spec §9
    def _markdown(self, report: dict) -> str:
        s = report["summary"]
        error_rate = "n/a" if s["error_rate"] is None else s["error_rate"]
        lines = [
            f"# {TITLE}",
            "",
            f"- **Spec Version:** {report['spec_version'] or 'n/a'}",
            f"- **Profile:** {report['profile']}",
            f"- **Generated:** {report['created_at']}",
            "",
            f"## Overall Result: **{report['overall_grade']}**",
            "",
            "## Summary",
            f"- Tests Run: {s['tests_run']}",
            f"- Passed: {s['passed']}",
            f"- Failed: {s['failed']}",
            f"- Skipped: {s['skipped']}",
            f"- Error Rate: {error_rate}",
            "",
            "## Category Breakdown",
            "",
            "| Category | Threshold | Achieved | Status | Critical |",
            "|----------|-----------|----------|--------|----------|",
        ]
        for c in report["category_scores"]:
            achieved = "n/a" if c["achieved"] is None else c["achieved"]
            lines.append(f"| {c['label']} | {c['threshold']} | {achieved} | {c['status']} | {'yes' if c['critical_path'] else 'no'} |")
        lines.append("")
        return "\n".join(lines)
