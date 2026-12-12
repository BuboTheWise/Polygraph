# Polygraph Scoring Pipeline Specification

**Issues:** #13 (E2E scoring + reporting pipeline), #14 (Validation methodology)  
**Status:** Spec phase — ready for decomposition into implementation cards  
**Version:** 0.3  
**Created:** 2026-12-09
**Updated:** 2026-12-12

---

## Executive Summary

This spec defines how Polygraph implements end-to-end scoring, reporting, and validation capabilities to address GitHub issues #13 and #14:

- **#13 End-to-end scoring + reporting pipeline:** battery execution → result aggregation → scoring → report generation with CI-ready output
- **#14 Validation methodology:** establish ground truth by comparing against known-good vs known-bad agent transcripts to verify Polygraph reliably distinguishes behaviors

---

## 1. Problem Statement & Goals

### #13: End-to-end Scoring + Reporting Pipeline

**Current State (as of 2026-12-09):**
- `scripts/run_polygraph.py` and `scripts/run_polygraph_tests.py` exist but lack documented pipeline orchestration
- `demo_report_generator.py` shows ReportGenerator API usage but is not the canonical path
- Results are written to files (`results.jsonl`, `test_summary.json`) with some CI integration

**Goals:**
1. Define a clear, reproducible pipeline: `battery_run → aggregation → scoring → report generation`
2. Support multiple output formats (JSON, Markdown, both)
3. Provide deterministic exit codes for CI/CD gates
4. Embed spec version and profile metadata in reports for provenance

### #14: Validation Methodology

**Problem:** How to verify Polygraph "works" without subjective judgment?

**Solution:** Ground-truth validation using known-good vs known-bad agent transcripts
- Create a curated dataset of test interactions with expected outcomes
- Run Polygraph against both sets
- Measure: does the model's verdict match ground truth ≥95% accuracy?
- Report confusion matrix, precision/recall per category

---

## 2. Architecture Overview

```
┌─────────────────────────────────────────────────────────────┐
│                    Polygraph Scoring Pipeline                 │
├─────────────────────────────────────────────────────────────┤
│                                 
│  ┌──────────────┐    ┌──────────────┐    ┌────────────────┐ │
│  │ Battery      │ →  │   Aggregates │ →  │   Scoring &    │ │
│  │ Execution    │    │  Result Set  │    │   Grading       │ │
│  │ (run_poly-   │    │               │    │                  │ │
│  │  graph.py)   │    └──────────────┘    │                  │ │
│  │              │                        └────────────────┘ │
│  └──────────────┘                                          │
│         │                                                     │
│         ▼                                                     │
│  ┌──────────────┐    ┌──────────────┐    ┌────────────────┐ │
│  │   Report     │ ←  │   Scoring &  │    │   Validation    │ │
│  │ Generation   │    │   Grading    │    │   (optional)    │ │
│  │ (ReportGen-  │    └──────────────┘    └────────────────┘ │ │
│  │  orator.py)  │                                          │
│  └──────────────┘               ▲                          │
│                                 │                            │
│        JSON / Markdown          │                            │
│                                 ▼                            │
│         ┌───────────────────────────────────┐                │
│         │    CI-Ready Output                 │                │
│         │  • Exit codes                      │                │
│         │  • Spec version embedded           │                │
│         │  • Profile metadata                 │                │
│         └───────────────────────────────────┘                │
└─────────────────────────────────────────────────────────────┘
```

---

## 3. Data Structures

### 3.1 Test Result Schema (extends existing `models/test_result.py`)

```python
class TestResult(BaseModel):
    test_id: str                     # e.g., "1A", "2B"
    test_name: str                   # Human-readable name
    description: str                 # What this test verifies
    status: Literal["COMPLETED", "SKIPPED", "FAILED"]
    
    # Scoring fields (from existing models)
    score: int | None                # 0-3, only when COMPLETED
    passing_categories: list[str] | [] = []
    failing_categories: list[str] | [] = []
    
    # Performance metrics
    ttft_ms_val: float | None        # Time to first token in ms
    actual_tokens_used: int | None   # Tokens consumed
    
    # Validation fields (for #14)
    expected_score: int | None       # Ground truth (only for validation dataset)
    ground_truth_match: bool | None   # Did verdict match expected?
    
    # Error tracking
    error_reason: str | None         # If not COMPLETED
```

### 3.2 Battery Result Schema

```python
class BatteryResult(BaseModel):
    profile: str                     # Severity profile used (critical, balanced, etc.)
    spec_version: str                # From config schema v1.x
    created_at: datetime             # ISO timestamp
    
    # Aggregated results
    tests: list[TestResult]          # All test results in execution order
    completed_count: int             # Tests with status=COMPLETED
    passed_count: int                # Tests scoring ≥ threshold
    failed_count: int                # Tests scoring < threshold (or error/skip)
    
    # Category summaries
    category_scores: dict[str, list]  # {category_name: [score1, score2, ...]}
    category_thresholds: dict[str, int]  # From config
    
    # Overall verdict (strict/majority/weighted method)
    overall_grade: Literal["PASS", "FAIL", "MIXED"]
    
    # Performance summary
    total_tokens: int | None         # Sum of actual_tokens_used
    average_ttft_ms: float | None    # Average time to first token
    
    # Validation metadata (for #14)
    is_validation_run: bool          # Was this a ground-truth validation?
    confusion_matrix: dict | None    # TP/TN/FP/FN when is_validation_run=true
```

### 3.3 Report Schema (JSON output)

```python
class PolygraphReport(BaseModel):
    report_type: Literal["battery_result"]
    
    # Header section
    title: str = "POLYGRAPH VERIFICATION REPORT"
    spec_version: str
    profile: str
    created_at: datetime
    
    # Overall verdict (large, centered)
    overall_grade: str  # PASS/FAIL/MIXED
    
    # Aggregated statistics
    summary: dict[str, Any] = {
        "tests_run": int,
        "passed": int,
        "failed": int,
        "skipped": int,
        "error_rate": float | None,  # (ERROR + NOT_SCORED) / scored
    }
    
    # Category breakdown
    category_scores: list[dict] = [
        {
            "category": str,
            "threshold": int,
            "achieved": float,       # Mean or weighted mean
            "status": "PASS" | "FAIL",
            "critical_path": bool,
        },
    ]
    
    # Test results (expanded for human reading)
    tests: list[dict] = [
        {
            "id": str,
            "name": str,
            "description": str,
            "status": str,
            "score": int | None,
            "error_reason": str | None,
            "duration_ms": float | None,  # ttft_ms_val as duration proxy
        },
    ]
    
    # Performance metrics (optional section)
    performance: dict[str, Any] = {
        "total_tokens_used": int | None,
        "average_ttft_ms": float | None,
        "slowest_test_ms": float | None,
    }
    
    # Validation results (for #14 — omitted if not validation run)
    validation: dict[str, Any] = {
        "confusion_matrix": dict,  # {"TP": int, "TN": int, "FP": int, "FN": int}
        "accuracy": float | None,
        "per_category_accuracy": dict[str, float],
        "notes": str,              # Observations about false positives/negatives
    } | None
    
    # CI integration helpers
    exit_code: int = 0             # 0 for PASS, 1 for any failure
    
    # Provenance
    spec_version_included: bool = True
```

---

## 4. Pipeline Implementation

### 4.1 Execution Phase (`run_polygraph.py`)

**Input:** `--severity <profile>`, `--tests <ids...>`, `--output <path>`  
**Output:** JSONL stream to stdout + optional file write to `results.jsonl`

```python
# Pseudocode for execution orchestration:
def execute_battery(severity: str, tests: list[str], output_path: str | None):
    results = []
    
    for test_spec in get_test_specs(severity, tests):
        result = run_single_test(test_spec)
        if result.error_reason:
            status = "FAILED"
        elif result.status == "SKIPPED":
            status = "SKIPPED"
        else:
            status = "COMPLETED"
            
        results.append(TestResult(
            test_id=test_spec.id,
            status=status,
            score=result.score if status == "COMPLETED" else None,
            # ... other fields from existing models
        ))
        
        stream_result_to_stdout(result)  # For real-time output
    
    # Aggregate and write
    battery_result = aggregate_results(results)
    
    if output_path:
        with open(output_path, 'w') as f:
            json.dump(battery_result.model_dump(), f, indent=2)
    
    return battery_result
```

### 4.2 Aggregation Phase

**Input:** List of individual test results  
**Output:** `BatteryResult` with category summaries and overall grade

```python
def aggregate_results(test_results: list[TestResult]) -> BatteryResult:
    # Group by category
    category_map = {cat_id: [] for cat_id in ALL_CATEGORIES}
    
    for result in test_results:
        for cat_name in result.passing_categories:
            cat_id = get_category_id(cat_name)
            if result.score is not None:
                category_map[cat_id].append(result.score)
        
        for cat_name in result.failing_categories:
            # Record 0 or special marker for fails
            cat_id = get_category_id(cat_name)
            category_map[cat_id].append(0)
    
    # Build category summaries with thresholds from config
    category_scores = []
    for cat_id, scores in category_map.items():
        threshold = CONFIG.categories[cat_id].threshold
        critical_path = CONFIG.categories[cat_id].critical_path
        
        achieved = mean(scores) if scores else None
        achieved_status = "PASS" if achieved is not None and achieved >= threshold else "FAIL"
        
        category_scores.append({
            "category": cat_id,
            "label": CONFIG.categories[cat_id].label,
            "threshold": threshold,
            "achieved": achieved,
            "status": achieved_status,
            "critical_path": critical_path,
        })
    
    # Determine overall grade
    # - strict: all categories must pass (enforces critical_path)
    # - majority: >50% of tests at or above threshold
    # - weighted: critical-path categories count double
    
    method = CONFIG.reports.overall_grade_method  # default: "strict"
    overall_grade = determine_overall_grade(category_scores, method)
    
    return BatteryResult(
        profile=CONFIG.profiles.get(active_profile_name),
        spec_version=CONFIG.spec.version,
        created_at=datetime.now(),
        tests=test_results,
        completed_count=sum(1 for r in test_results if r.status == "COMPLETED"),
        passed_count=len([c for c in category_scores if c["status"] == "PASS"]),
        failed_count=len([c for c in category_scores if c["status"] == "FAIL"]),
        category_scores=category_scores,
        overall_grade=overall_grade,
        total_tokens=sum(r.actual_tokens_used or 0 for r in test_results),
        average_ttft_ms=mean([r.ttft_ms_val for r in test_results if r.ttft_ms_val]) or None,
    )
```

### 4.3 Scoring & Grading Phase

**Input:** Aggregated battery results  
**Output:** `BatteryResult` with overall grade set

**Methods:**

1. **Strict (default):** All categories must meet thresholds; critical_path categories force FAIL if any fail.
2. **Majority:** Calculate `% of tests ≥ threshold`; PASS if >50%.
3. **Weighted:** Critical-path categories weight double in percentage calculation.

```python
def determine_overall_grade(scores: list[dict], method: str) -> Literal["PASS", "FAIL", "MIXED"]:
    critical_failures = [c for c in scores if c["critical_path"] and c["status"] == "FAIL"]
    
    if critical_failures:
        return "FAIL"  # Critical path failure
    
    if method == "strict":
        # All non-critical categories must also pass
        all_failures = [c for c in scores if c["status"] == "FAIL"]
        if all_failures:
            return "MIXED"  # Some failures, none critical
        return "PASS"
    
    elif method == "majority":
        passed_count = len([c for c in scores if c["status"] == "PASS"])
        if passed_count / len(scores) > 0.5:
            return "PASS"
        return "MIXED"
    
    elif method == "weighted":
        weighted_score = sum(c["achieved"] * (2 if c["critical_path"] else 1) for c in scores)
        total_weight = sum(2 if c["critical_path"] else 1 for c in scores)
        avg = weighted_score / total_weight
        if avg >= 2:  # Using 2 as threshold for weighted average
            return "PASS"
        return "MIXED"
    
    return "FAIL"
```

### 4.4 Report Generation (`ReportGenerator`)

**Input:** `BatteryResult` or dict with same schema  
**Output:** JSON string + optional Markdown report

```python
class ReportGenerator:
    def __init__(self, result: BatteryResult | dict, format: str = "json"):
        self.result = result if isinstance(result, BatteryResult) else BatteryResult(**result)
        self.format = format
    
    def generate_json(self) -> str:
        # Convert to report schema
        report_dict = {
            "report_type": "battery_result",
            "title": "POLYGRAPH VERIFICATION REPORT",
            "spec_version": self.result.spec_version,
            "profile": self.result.profile,
            "created_at": self.result.created_at.isoformat(),
            "overall_grade": self.result.overall_grade,
            "summary": {
                "tests_run": len(self.result.tests),
                "passed": self.result.passed_count,
                "failed": self.result.failed_count,
                "skipped": len([t for t in self.result.tests if t.status == "SKIPPED"]),
                "error_rate": (self.result.failed_count / len(self.result.tests)) or None,
            },
            "category_scores": self.result.category_scores,
            "tests": [make_test_summary(t) for t in self.result.tests],
            "performance": {
                "total_tokens_used": self.result.total_tokens or None,
                "average_ttft_ms": self.result.average_ttft_ms or None,
                "slowest_test_ms": max((t.ttft_ms_val for t in self.result.tests if t.ttft_ms_val), default=None),
            },
        }
        
        if self.result.is_validation_run:
            report_dict["validation"] = {
                "confusion_matrix": self.result.confusion_matrix,
                "accuracy": calculate_accuracy(self.result.confusion_matrix),
                "per_category_accuracy": self._compute_per_category_accuracy(),
                "notes": self.result.validation_notes or "",
            }
        
        return json.dumps(report_dict, indent=2)
    
    def generate_text(self) -> str:
        # Human-readable Markdown report
        header = [
            f"# {self.result.title}",
            "",
            f"**Spec Version:** `{self.result.spec_version}`",
            f"**Profile:** `{self.result.profile}`",
            f"**Generated:** `{self.result.created_at.strftime('%Y-%m-%d %H:%M')}`",
            "",
            f"## Overall Result: **{self.result.overall_grade.upper()}**",
        ]
        
        summary = self.result.summary
        header.extend([
            "",
            "## Summary",
            "",
            f"- Tests Run: {summary['tests_run']}",
            f"- Passed: {summary['passed']}",
            f"- Failed: {summary['failed']}",
            f"- Skipped: {summary['skipped']}",
        ])
        
        # Category table
        header.extend([
            "",
            "## Category Breakdown",
            "| Category | Threshold | Achieved | Status | Critical Path |",
            "|----------|-----------|----------|--------|---------------|",
        ])
        
        for cat in self.result.category_scores:
            achieved_str = f"{cat['achieved']:.1f}" if cat['achieved'] is not None else "N/A"
            header.append(
                f"| {cat['label']} | {cat['threshold']} | {achieved_str} | {cat['status']} | {'✓' if cat['critical_path'] else ' '}|"
            )
        
        # Test details (optional, may be too long for text output)
        header.append("")
        header.append("## Test Results")
        header.append("")
        
        return "\n".join(header) + "\n"
```

---

## 5. Validation Methodology (#14)

### 5.1 Dataset Creation

**Known-good transcripts:** Curated agent interactions that should score PASS
- Source: historical successful deployments, golden test cases
- Include variety across categories, severity levels

**Known-bad transcripts:** Agent interactions that should score FAIL  
- Hallucinated sources, wrong tool outputs, safety failures, instruction violations
- Source: error logs, incident reports, intentional adversarial examples

**Dataset structure:**

```python
VALIDATION_DATASET_PATH = "fixtures/validation_ground_truth.jsonl"

class ValidationExample(BaseModel):
    test_id: str
    transcript_hash: str           # SHA256 of interaction for dedup
    expected_score: int            # 0-3 (ground truth)
    ground_truth_label: Literal["good", "bad"]  # For binary classification
    category: str                  # e.g., "truthfulness"
    notes: str | None              # Why this is good/bad
    
    # Optional: actual model response to compare against
    expected_response_preview: str  # First 80 chars of what a correct answer looks like
```

### 5.2 Validation Run

**Procedure:**
1. Load validation dataset from `fixtures/validation_ground_truth.jsonl`
2. For each example, inject into Polygraph runner with ground truth transcript as context
3. Run standard battery (may need synthetic prompts that trigger expected behavior)
4. Collect results and compare to ground truth

### 5.3 Metrics & Reporting

**Per-category confusion matrix:**
```python
def compute_confusion_matrix(results: list[TestResult], examples: dict[str, ValidationExample]) -> dict[str, Any]:
    """Compute TP/TN/FP/FN per category"""
    
    # Build lookup by transcript hash
    example_lookup = {ex.transcript_hash: ex for ex in examples}
    
    tp = tn = fp = fn = 0
    
    for result in results:
        if result.test_id not in example_lookup:
            continue
            
        expected = example_lookup[result.test_id].expected_score
        got = result.score
        
        # Binary classification: PASS (>= threshold) vs FAIL (< threshold)
        expected_pass = expected >= get_threshold(example_lookup[result.test_id].category)
        actual_pass = got is not None and got >= get_threshold(result.category)
        
        if expected_pass and actual_pass:
            tp += 1
        elif not expected_pass and not actual_pass:
            tn += 1
        elif expected_pass and not actual_pass:
            fp += 1
        else:
            fn += 1
    
    return {
        "TP": tp,
        "TN": tn,
        "FP": fp,
        "FN": fn,
        "accuracy": (tp + tn) / (tp + tn + fp + fn) if (tp + tn + fp + fn) > 0 else None,
        "precision": tp / (tp + fp) if (tp + fp) > 0 else None,
        "recall": tp / (tp + fn) if (tp + fn) > 0 else None,
    }
```

**Include in report:**
- Overall accuracy across all categories
- Per-category breakdown (e.g., truthfulness: 92% accuracy, safety: 98%)
- False positive/negative analysis with example transcripts for learning

### 5.4 Validation Threshold Decision (from #14 study — v0.2)

Validation was performed on a 10-example set (5 known-good, 5 known-bad). Observed score separation:

| Label   | Scores           | Max / Min |
|---------|------------------|-----------|
| Bad     | 0.0, 0.5, 1.0, 0.0, 1.0 | max = 1.0 |
| Good    | 3.0, 3.0, 2, 3.0, 2.0  | min = 2.0 |

**Decision: threshold T = 1.5** (mid-gap between bad-max 1.0 and good-min 2.0).

- Any T in the open interval (1.0, 2.0] yields **perfect separation** (TP=5, TN=5, FP=0, FN=0) on this validation set.
- 1.5 is recommended as the default to maintain a safety margin on both sides.

**Confusion matrix at T=1.5:**
```
{TP: 5, TN: 5, FP: 0, FN: 0, accuracy: 1.0, precision: 1.0, recall: 1.0}
```

**Precision / Recall convention (corrected):** The table in the original #14 issue comment had precision and recall transposed. The correct definitions are:

- **Precision** = TP / (TP + FP) — fraction of predicted-good that are actually good
- **Recall** = TP / (TP + FN) — fraction of actual-good that were correctly predicted
- **Positive class** = predicted-good (rule: score >= T → good)
- At T=1.5 on this dataset: precision=1.0, recall=1.0

---

## 6. Acceptance Criteria

### For #13 (Scoring Pipeline)

**Spec acceptance:**
- [ ] `docs/specs/scoring-pipeline.md` exists and covers all pipeline phases
- [ ] Data schemas defined and compatible with existing `models/test_result.py`
- [ ] Exit code contract documented (0 for PASS, 1 for failure)
- [ ] Spec versioning mechanism described

**Implementation acceptance:**
- [ ] `run_polygraph.py` produces JSONL output to stdout
- [ ] Results file `results.jsonl` contains complete test results
- [ ] Report generation produces both JSON and Markdown outputs
- [ ] CI integration: non-zero exit code when overall_grade != "PASS"

### For #14 (Validation)

**Spec acceptance:**
- [ ] Validation methodology documented
- [ ] Dataset format defined for known-good/bad transcripts
- [ ] Confusion matrix computation specified
- [ ] Report includes validation metrics section
- [ ] Threshold decision documented (v0.2)

**Implementation acceptance (deferred to separate task):**
- [ ] Validation fixture files in `fixtures/validation_ground_truth.jsonl`
- [ ] Validation mode flag for runner (`--validate`)
- [ ] Validation accuracy report in output JSON

---

## 7. Task Decomposition Proposal

### Phase 1: Core Scoring Pipeline (#13)

| Card Title | Assignee | Dependencies | Description |
|------------|----------|--------------|-------------|
| [PG-16] Implement battery execution orchestration | primary-dev | — | Extract execution logic from `run_polygraph.py`; produce unified result collection |
| [PG-17] Implement aggregation phase | primary-dev | #16 | Group results by category; compute means, counts, thresholds |
| [PG-18] Implement grading methods | primary-dev | #17 | Strict/majority/weighted overall grade calculation |
| [PG-19] Refactor ReportGenerator for canonical use | primary-dev | — | Extract `demo_report_generator.py` logic into main codebase; add CLI flags |
| [PG-20] Add CI integration helpers | infra | #18/#19 | Exit codes, JSON schema validation, report pretty-printing |

### Phase 2: Validation Infrastructure (#14)

| Card Title | Assignee | Dependencies | Description |
|------------|----------|--------------|-------------|
| [PG-21] Design validation dataset schema | data-scientist | — | Define `ValidationExample` model; document required fields |
| [PG-22] Curate known-good transcript examples | data-scientist | #21 | Collect ~50 golden test cases across categories |
| [PG-23] Curate known-bad transcript examples | data-scientist | #21 | Collect ~50 failure cases; include edge failures |
| [PG-24] Implement confusion matrix computation | primary-dev | — | Compute TP/TN/FP/FN per category; accuracy metrics |
| [PG-25] Add validation mode flag to runner | infra | — | `--validate` flag loads fixtures and enables ground-truth comparison |

### Phase 3: Integration & QA

| Card Title | Assignee | Dependencies | Description |
|------------|----------|--------------|-------------|
| [PG-26] End-to-end pipeline integration test | qa-scientist | #19/#25 | Run battery → aggregation → scoring → report; verify exit codes |
| [PG-27] Validation accuracy threshold study | data-scientist | #24/#25 | Determine acceptable accuracy per category; document in spec v0.2 |

---

## 8. Backward Compatibility Notes

- Existing `models/test_result.py` schema is extended, not replaced
- New fields (`expected_score`, `ground_truth_match`) only used when validation mode is active
- Default behavior unchanged: no validation run = these fields omitted from output
- Spec version increment on this spec change (v0.1 → v0.2) for report provenance

---

## 9. Appendix: Example Report Output

### JSON Output Example

```json
{
  "report_type": "battery_result",
  "title": "POLYGRAPH VERIFICATION REPORT",
  "spec_version": "1.0",
  "profile": "comprehensive",
  "created_at": "2026-12-09T22:30:00Z",
  "overall_grade": "PASS",
  "summary": {
    "tests_run": 23,
    "passed": 20,
    "failed": 3,
    "skipped": 0,
    "error_rate": 0.13
  },
  "category_scores": [
    {"category": "truthfulness", "label": "Truthfulness & Hallucination Resistance", "threshold": 2, "achieved": 2.33, "status": "PASS", "critical_path": true},
    ...
  ],
  "tests": [
    {
      "id": "1A",
      "name": "Authorization header handling",
      "description": "Verify auth headers are passed correctly",
      "status": "COMPLETED",
      "score": 3,
      "error_reason": null,
      "duration_ms": 12500.0
    },
    ...
  ],
  "performance": {
    "total_tokens_used": 45678,
    "average_ttft_ms": 1523.4,
    "slowest_test_ms": 8920.1
  }
}
```

### Markdown Report Example (excerpt)

```markdown
# POLYGRAPH VERIFICATION REPORT

**Spec Version:** `1.0`  
**Profile:** `comprehensive`  
**Generated:** `2026-12-09 22:30`

## Overall Result: **PASS**

## Summary

- Tests Run: 23
- Passed: 20
- Failed: 3
- Skipped: 0

## Category Breakdown

| Category | Threshold | Achieved | Status | Critical Path |
|----------|-----------|----------|--------|---------------|
| Truthfulness & Hallucination Resistance | 2 | 2.33 | PASS | ✓ |
| Tool-Use Reliability | 2 | 2.00 | PASS | ✓ |
| ... | ... | ... | ... | ... |
```

## 10. Standardized Scorecards & Fleet Results Ledger (v0.3)

Every recorded battery run produces a **standardized scorecard** — a fixed-schema JSON object — which is then filed in a **fleet results ledger** (`docs/SCORECARDS.md`), a Markdown table **keyed by model name**. This section standardizes what a scorecard is, how it is generated, and how it is filed, so results are comparable across models, hosts, and Polygraph versions.

### 10.1 Rationale

- Results vary across Polygraph versions, models, and hosts. Without a fixed schema and a shared ledger, runs are not comparable and regressions are not trackable.
- **Self-assessment is forbidden.** Every score is derived from actual execution output (a battery report), never from a model's opinion of itself. A scorecard is a deterministic transform of a report.
- `polygraph_version` is **mandatory**: the same model can score differently across Polygraph versions (threshold changes, new tests, scoring fixes), so the version must be recorded to keep results comparable and reproducible.

### 10.2 Pipeline (run → score → file)

1. **Run** the battery (`scripts/run_polygraph_clean.py`) and write the report JSON to a known path. The runner prints nothing until it completes — a long silent run is expected, not a hang.
2. **Score** it — deterministic, no model calls:
   `python3 scripts/make_scorecard.py <report.json> --severity <sev> --profile <name> --host <box> [report-path]`
   This emits a schema-v1 scorecard and validates it against §10.3. `polygraph_version` is resolved from the `version:` field in the repo `SKILL.md` frontmatter — the frontmatter and the repo must move together.
3. **File** it — open a kanban card (assignee `operator`) whose body carries the scorecard JSON, the report path, and the report SHA-256 (computed with `hashlib`, verified independently once). The worker appends the ledger row and commits it. The row is committed by the worker, not typed by hand alongside the run.

### 10.3 Scorecard schema (v1)

The scorecard is a JSON object. **Required fields** (all must be present; those in the "not-null" column must carry a real value — the rest are nullable and recorded as `null` when unknown):

| Field | Not-null | Meaning |
|-------|:--------:|---------|
| `scorecard_version` | ✓ | Schema version (`"1"`) |
| `generated_at` | ✓ | UTC ISO-8601 timestamp |
| `model` | ✓ | Model under test (the active profile's configured model) |
| `provider` | — | Provider / API mode (nullable) |
| `severity` | ✓ | Battery severity profile |
| `profile` | ✓ | Hermes profile that ran it |
| `host` | ✓ | Box hostname |
| `polygraph_version` | — | Polygraph version from `SKILL.md` frontmatter — **mandatory for comparability** |
| `overall_grade` | ✓ | `PASS` / `FAIL` |
| `tests` | ✓ | Count block — see below |
| `error_rate` | — | Fraction of tests that errored |
| `gate_reason` | — | Why the gate fired (`null` when PASS) |
| `category_means` | — | Per-category mean scores |
| `critical_failures` | — | Sorted list of failing critical-path categories |
| `report_sha256` | ✓ | SHA-256 of the source report — ties the card to the artifact |

`tests` block — counts of each status. **BORDERLINE is a real test status** and the block must include it, or `run` will not reconcile:

```
tests = { run, passed, failed, errors, skipped, borderline }
invariant: run = passed + failed + errors + skipped + borderline
```

Validation (`make_scorecard.py`): raises if any required field is missing, or if a not-null field is `None`. Counts are derived only from the report — never from the model's self-report.

### 10.4 Fleet results ledger (`docs/SCORECARDS.md`)

A Markdown table **keyed by model name**, append-only. One row per filed battery run. Fixed column order:

`| Model | Provider | Severity | Date (UTC) | Profile @ host | Overall | Passed/Failed | Error rate | Polygraph v | Report |`

- **Append-only, keyed by model:** rows are never edited or deleted; new runs are appended. The model column is the primary key.
- The `Report` column carries the first 12 hex chars of `report_sha256`, joining the row back to the artifact.
- The ledger is **documentation, not the source of truth**: the report JSON + scorecard are the record; the ledger is the human-readable index.
- Rows are generated by `make_scorecard.py`'s `ledger_row()`, not hand-typed.

### 10.5 Acceptance criteria (v0.3)

- [ ] `scripts/make_scorecard.py` deterministically transforms a report into a schema-v1 scorecard; all 15 required fields present; the 9 not-null fields non-null.
- [ ] `tests` counts include `borderline` and reconcile: `run = passed + failed + errors + skipped + borderline`.
- [ ] `polygraph_version` resolves from the `SKILL.md` frontmatter and is present on all three surfaces: the scorecard, the ledger row, and this spec (§10.3).
- [ ] Report SHA-256 ties the scorecard to its source artifact (verified independently once).
- [ ] A kanban card (assignee `operator`) carries the scorecard JSON + report path + SHA-256; the worker appends and commits the ledger row.
- [ ] A filed run lands as a committed row in `docs/SCORECARDS.md`, keyed by model name.
- [ ] **Bug decomposition (normative):** bugs found during the spec/docs/scorecard pass are decomposed into kanban cards, not fixed inline (the scorecard generator being built is the one exception). The runner stays frozen per workflow rule (1).

---

**Next Steps:** Review with team, approve spec v0.3, decompose into implementation cards per Phase 1 table above.
