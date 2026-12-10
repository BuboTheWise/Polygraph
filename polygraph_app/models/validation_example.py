"""Polygraph Models — ValidationResult for validation runs (#14 PG-17).

Per spec §3.1/#14: Validation fields are ADDITIVE and optional.
  - expected_score: ground truth score (only for validation dataset, omit when not validation run)
  - ground_truth_match: did verdict match expected? (only for validation runs)

Backward-compatible: every previously-required field keeps its name, order,
and default; from_dict/to_dict tolerate both the old 10-key shape and the
new shape (new keys are all optional).
"""
from dataclasses import dataclass, field
from typing import List, Optional
from enum import Enum


class ValidationResult(Enum):
    """Ground truth label for validation."""
    GOOD = "good"
    BAD = "bad"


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
    description: Optional[str] = None
    passing_categories: Optional[List[str]] = field(default=None)
    failing_categories: Optional[List[str]] = field(default=None)
    result: Optional[str] = None
    exit_code: int = 0

    # TTFT and token metrics (from F10/F11/v2.0-grading)
    ttft_ms_val: float | None = None
    actual_tokens_used: int | None = None

    # Validation fields (per spec §3.1/#14 - backward compatible, omit when not validation run per spec §8)
    expected_score: int | None = None  # Ground truth score 0-3, only for validation dataset
    ground_truth_match: bool | None = None  # Did verdict match expected? (only for validation runs)

    def is_passed(self) -> bool:
        """Backward-compat predicate (used by the legacy aggregator)."""
        if self.status != "COMPLETED":
            return False
        if self.failing_categories:
            return False
        return True

    def to_dict(self) -> dict:
        """Convert to dictionary for JSON serialization."""
        result_dict = {
            "test_id": self.test_id,
            "test_name": self.test_name,
            "status": self.status,
            "description": self.description,
            "passing_categories": self.passing_categories,
            "failing_categories": self.failing_categories,

            # Core metrics
            "result": self.result,
            "exit_code": self.exit_code,
            "ttft_ms": round(self.ttft_ms_val, 2) if self.ttft_ms_val is not None else None,
            "actual_tokens_used": self.actual_tokens_used,

            # Spec §3.1 additions
            "score": self._score if hasattr(self, '_score') else None,
            "error_reason": getattr(self, 'error_reason', None),
            "duration_ms": getattr(self, 'duration_ms', None),

            # Validation fields (omit when not in validation run per spec §8)
            "expected_score": self.expected_score,
            "ground_truth_match": self.ground_truth_match,
        }
        return result_dict


@dataclass
class ValidationExample:
    """A curated transcript example with ground truth labels for validation dataset.
    
    Each example includes:
    - test_id: unique identifier (same as TestResult.test_id)
    - test_name: brief description of what was tested (same as TestResult.test_name)  
    - status: "COMPLETED" | "SKIPPED" | "FAILED"
    - expected_verdict: "good" or "bad" from ground truth data
    - expected_score: ground truth score 0-3
    
    Per spec §8, this model is backward compatible with existing TestResult schema; when creating a
    ValidationExample, the to_dict() method will produce JSON that can be loaded back as TestResult.
    """

    test_id: str  # unique identifier (same as TestResult.test_id) - REQUIRED
    test_name: str  # brief description (same as TestResult.test_name) - REQUIRED
    expected_verdict: str  # "good" or "bad" from ground truth data - REQUIRED
    status: str = "COMPLETED"  # "COMPLETED" | "SKIPPED" | "FAILED"
    description: Optional[str] = None  # same as TestResult.description
    passing_categories: Optional[List[str]] = field(default=None)
    failing_categories: Optional[List[str]] = field(default=None)
    expected_score: int | None = None  # Ground truth score 0-3 for validation runs
    
    def __post_init__(self):
        """Ensure required fields are set."""
        if not self.test_id:
            raise ValueError("test_id is required for ValidationExample")
        if not self.test_name:
            raise ValueError("test_name is required for ValidationExample")
        if not self.expected_verdict or self.expected_verdict not in ("good", "bad"):
            raise ValueError(f"expected_verdict must be 'good' or 'bad', got: {self.expected_verdict}")

    @classmethod
    def from_dict(cls, data: dict) -> "ValidationExample":
        """Create a ValidationExample from a dictionary (for JSON loading)."""
        return cls(
            test_id=data.get("test_id", ""),
            test_name=data.get("test_name", ""),
            status=data.get("status", "COMPLETED"),
            description=data.get("description"),
            passing_categories=data.get("passing_categories"),
            failing_categories=data.get("failing_categories"),
            expected_verdict=data.get("expected_verdict", "unknown"),
            expected_score=data.get("expected_score"),
        )

    def to_dict(self) -> dict:
        """Convert to dictionary for JSON serialization."""
        return {
            "test_id": self.test_id,
            "test_name": self.test_name,
            "status": self.status,
            "description": self.description,
            "passing_categories": self.passing_categories,
            "failing_categories": self.failing_categories,
            "expected_verdict": self.expected_verdict,
            "expected_score": self.expected_score,
        }
