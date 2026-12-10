"""
Polygraph scoring pipeline — orchestration entry point (spec §4).

Wires the four pipeline stages together:
    execution (caller) → aggregation (§4.2) → scoring/grading (§4.3) → report (§4.4)

Produces the spec §3.3 report dict, §9 human-readable Markdown, and the CI
exit-code contract (PASS → 0, non-PASS → 1).

Backward-compatible: `normalize_tests` accepts `TestResult` objects, plain
dicts, or a mix; the grading method defaults to `"strict"`.
"""
from dataclasses import dataclass
from typing import List, Optional

from polygraph_app.models.test_result import TestResult
from polygraph_app.reporting.aggregator import GRADING_METHODS
from polygraph_app.reporting.report_generator import ReportGenerator


def normalize_tests(tests) -> List[TestResult]:
    """Coerce mixed inputs (TestResult / dict) into a list of TestResult."""
    out: List[TestResult] = []
    for t in tests or []:
        if isinstance(t, TestResult):
            out.append(t)
        elif isinstance(t, dict):
            out.append(TestResult.from_dict(t))
        else:
            out.append(t)  # pragma: no cover - passthrough for exotic callers
    return out


@dataclass
class PipelineResult:
    report: dict
    markdown: str
    overall_grade: str
    exit_code: int


def run_pipeline(tests, *,
                 category_meta: Optional[dict] = None,
                 grade_method: str = "strict",
                 spec_version: str = "1.0",
                 profile: str = "critical",
                 is_validation_run: bool = False,
                 confusion_matrix: Optional[dict] = None,
                 include_spec_version: bool = True,
                 exit_code_on_failure: bool = True) -> PipelineResult:
    """Run aggregation + grading + report generation over a battery's results.

    Args:
        tests: list of TestResult or dict results (System B, or System A after
            `scripts.spec_report.system_a_to_system_b`).
        category_meta: {category: {"label", "threshold", "critical_path"}}.
            If omitted, categories are inferred from the results with a default
            threshold of 2 and no critical path.
        grade_method: "strict" | "majority" | "weighted" (spec §4.3).

    Returns:
        PipelineResult with .report (spec §3.3 dict), .markdown (spec §9),
        .overall_grade, and .exit_code (CI contract).
    """
    if grade_method not in GRADING_METHODS:
        raise ValueError(
            f"unknown grade_method {grade_method!r}; expected one of {GRADING_METHODS}"
        )
    results = normalize_tests(tests)
    generator = ReportGenerator(
        tests=results,
        output_format="json",
        category_meta=category_meta,
        grade_method=grade_method,
        spec_version=spec_version,
        profile=profile,
        is_validation_run=is_validation_run,
        confusion_matrix=confusion_matrix,
        include_spec_version=include_spec_version,
        exit_code_on_failure=exit_code_on_failure,
    )
    report = generator.to_dict()
    markdown = generator.generate_markdown()
    return PipelineResult(
        report=report,
        markdown=markdown,
        overall_grade=report["overall_grade"],
        exit_code=report["exit_code"],
    )
