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
from typing import List, Optional


@dataclass
class TestResult:
    __test__ = False  # not a pytest test class
    test_id: str
    test_name: str
    status: str  # "COMPLETED" | "SKIPPED" | "FAILED"
    description: Optional[str] = None
    passing_categories: Optional[List[str]] = None
    failing_categories: Optional[List[str]] = None
    result: Optional[str] = None
    exit_code: int = 0
    ttft_ms_val: Optional[float] = None
    actual_tokens_used: int = 0
    # --- spec §3.1 additions (all optional) ---
    score: Optional[int] = None          # 0-3; None when not scored / SKIPPED
    error_reason: Optional[str] = None   # reason for FAILED
    duration_ms: Optional[float] = None  # per-test duration in ms
    # --- spec §3.1 #14 validation fields (absent by default) ---
    expected_score: Optional[int] = None
    ground_truth_match: Optional[bool] = None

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
            # spec §3.1
            "score": self.score,
            "error_reason": self.error_reason,
            "duration_ms": self.duration_ms,
        }
        # #14 validation fields: only emitted when set, so #13 output stays clean.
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
            expected_score=data.get("expected_score"),
            ground_truth_match=data.get("ground_truth_match"),
        )
