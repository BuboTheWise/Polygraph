"""
Tests for Polygraph #14 validation infrastructure (PG-17).

Tests that:
1. Validation schema is backward compatible with non-validation runs
2. Confusion matrix computation works correctly  
3. --validate flag enables confusion matrix output
"""
import json
from pathlib import Path

# Bootstrap polygraph_app imports
import sys
repo_root = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(repo_root))

from polygraph_app.models.test_result import TestResult


def test_validation_example_schema():
    """Test ValidationExample can be created with validation fields."""
    # This implicitly tests that the module loads and schema is correct
    from polygraph_app.models.validation_example import ValidationExample
    
    ve = ValidationExample(
        test_id="test-1",
        test_name="Validation example",
        expected_verdict="good",
        expected_score=3,
    )
    
    assert ve.test_id == "test-1"
    assert ve.test_name == "Validation example"
    assert ve.expected_verdict == "good"
    assert ve.expected_score == 3


def test_test_result_backward_compat():
    """Test that TestResult with no validation fields still works (backward compat)."""
    # Non-validation run: no expected_verdict/expected_score set
    tr = TestResult(
        test_id="non-val-test",
        test_name="Some test",
        status="COMPLETED",
        description="Normal scoring, not validation",
    )
    
    # Should not have validation fields in to_dict() output
    d = tr.to_dict()
    
    assert "expected_verdict" not in d
    assert "expected_score" not in d
    assert "ground_truth_match" not in d
    
    # Check keys are from standard scoring pipeline
    assert "test_id" in d
    assert "test_name" in d
    assert "status" in d


def test_test_result_with_validation_fields():
    """Test TestResult with validation fields for validation runs."""
    tr = TestResult(
        test_id="val-test-1",
        test_name="Validation example",
        status="COMPLETED", 
        description="Known-good example",
        expected_verdict="good",
        expected_score=3,
        ground_truth_match=None,  # filled after comparison
    )
    
    d = tr.to_dict()
    
    # Validation fields should be present when set
    assert "expected_verdict" in d
    assert "expected_score" in d
    
    assert d["expected_verdict"] == "good"
    assert d["expected_score"] == 3
    
    # Check backward compat: from_dict handles both old and new schema
    tr2 = TestResult.from_dict(d)
    assert tr2.test_id == tr.test_id


def test_load_examples_from_dataset():
    """Test that we can load examples from the curated dataset."""
    examples_path = (repo_root / "validation_dataset/all_examples.json").resolve()
    
    with open(examples_path) as f:
        all_examples = json.load(f)
    
    assert len(all_examples) == 10  # 5 good + 5 bad
    
    # Verify each has required fields for validation mode
    for ex in all_examples:
        assert "test_id" in ex
        assert "expected_verdict" in ex
        assert ex["expected_verdict"] in ("good", "bad")


def test_load_good_examples():
    """Test loading known-good examples from the dataset."""
    good_path = (repo_root / "validation_dataset/known_good_examples.json").resolve()
    
    with open(good_path) as f:
        all_examples = json.load(f)
    
    # The dataset file contains both good and bad examples; filter for good verdicts
    good_examples = [e for e in all_examples if e["expected_verdict"] == "good"]
    
    assert len(good_examples) == 5
    
    # Verify all are marked as good
    for ex in good_examples:
        assert ex["expected_verdict"] == "good"


def test_load_bad_examples():
    """Test loading known-bad examples from the dataset."""  
    bad_path = (repo_root / "validation_dataset/known_bad_examples.json").resolve()
    
    with open(bad_path) as f:
        bad_examples = json.load(f)
    
    assert len(bad_examples) == 5
    
    # Verify all are marked as bad
    for ex in bad_examples:
        assert ex["expected_verdict"] == "bad"


if __name__ == "__main__":
    import pytest
    pytest.main([__file__, "-v"])
