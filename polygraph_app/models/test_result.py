"""
Polygraph Models — TestResult for model verification tests.

Extended per spec `docs/specs/scoring-pipeline.md` §3.1:
  * `score`            int|None  (0-3 scale, §3.1; None when not scored / skipped)
  * `error_reason`     str|None  (why a test FAILED, §3.1 / §9 tests[].error_reason)
  * `duration_ms`      float|None(per-test duration, §3.3 / §9)
  * `expected_score` / `ground_truth_match` — #14 (PG-17) validation fields.
    Present as optional defaults so #13 output is byte-identical and the
    validation fields can be added later WITHOUT a schema migration (§8).

Backward-compatible: every previously-required field keeps its name, order,
and default; `from_dict`/`to_dict` tolerate both the old 10-key shape and the
new shape (new keys are all optional).
"""
from dataclasses import dataclass
from typing import List


@dataclass
class TestResult:
    """Represents the result of a single Polygraph test.

    Per spec §3.1 - extends existing schema with validation fields (#14):
    - expected_score: ground truth score (only for validation dataset, omit when not validation run)
    - ground_truth_match: did verdict match expected? (only for validation runs)
    """

    __test__ = False  # not a pytest test class
    test_id: str
    test_name: str
    status: str  # "COMPLETED" | "SKIPPED" | "FAILED"
    description: str | None = None
    passing_categories: list[str] | None = None
    failing_categories: list[str] | None = None
    result: str | None = None
    exit_code: int = 0

    # TTFT and token metrics (from F10/F11/v2.0-grading)
    ttft_ms_val: float | None = None
    actual_tokens_used: int | None = None

    # Spec §3.1 additions (all optional)
    score: int | None = None          # 0-3; None when not scored / SKIPPED
    error_reason: str | None = None   # reason for FAILED
    duration_ms: float | None = None  # per-test duration in ms

    # Spec §3.1 #14 validation fields (absent by default, omitted from to_dict() when not set per spec §8)
    expected_verdict: str | None = None  # "good" or "bad", required for ValidationExample
    expected_score: int | None = None
    ground_truth_match: bool | None = None

    def __post_init__(self):
        if self.passing_categories is None:
            self.passing_categories = []
        if self.failing_categories is None:
            self.failing_categories = []

    def is_passed(self) -> bool:
        """Backward-compat predicate (used by the legacy aggregator)."""
        if self.status != "COMPLETED":
            return False
        if self.failing_categories:
            return False
        return True

    def to_dict(self) -> dict:
        d = {
            "test_id": self.test_id,
            "test_name": self.test_name,
            "status": self.status,
            "description": self.description,
            "passing_categories": self.passing_categories,
            "failing_categories": self.failing_categories,
            "result": self.result,
            "exit_code": self.exit_code,
            "ttft_ms_val": self.ttft_ms_val,
            "actual_tokens_used": self.actual_tokens_used,
        }

        # Spec §3.1 fields
        if self.score is not None:
            d["score"] = self.score
        if self.error_reason is not None:
            d["error_reason"] = self.error_reason
        if self.duration_ms is not None:
            d["duration_ms"] = self.duration_ms

        # #14 validation fields: only emitted when set, so #13 output stays clean.
        if self.expected_verdict is not None:
            d["expected_verdict"] = self.expected_verdict
        if self.expected_score is not None:
            d["expected_score"] = self.expected_score
        if self.ground_truth_match is not None:
            d["ground_truth_match"] = self.ground_truth_match

        return d

    @classmethod
    def from_dict(cls, data: dict) -> "TestResult":
        return cls(
            test_id=data["test_id"],
            test_name=data.get("test_name", ""),
            status=data.get("status", "COMPLETED"),
            description=data.get("description"),
            passing_categories=data.get("passing_categories") or [],
            failing_categories=data.get("failing_categories") or [],
            result=data.get("result"),
            exit_code=data.get("exit_code", 0),
            ttft_ms_val=data.get("ttft_ms_val"),
            actual_tokens_used=data.get("actual_tokens_used", 0),
            score=data.get("score"),
            error_reason=data.get("error_reason"),
            duration_ms=data.get("duration_ms"),
            expected_verdict=data.get("expected_verdict"),
            expected_score=data.get("expected_score"),
            ground_truth_match=data.get("ground_truth_match"),
        )


@dataclass
class ValidationResult:
    """Ground truth label for validation."""
    GOOD = "good"
    BAD = "bad"
