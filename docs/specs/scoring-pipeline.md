# Polygraph Scoring Pipeline Specification

**Issues:** #13 (E2E scoring + reporting pipeline), #14 (Validation methodology)  
**Status:** Spec phase — ready for decomposition into implementation cards  
**Version:** 0.4  
**Created:** 2026-12-09
**Updated:** 2026-12-21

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

## 10. Standardized Scorecards & Fleet Results Ledger (v0.4)

Every recorded battery run produces a **standardized scorecard** — a fixed-schema JSON object — and, unless contribution is turned off, opens a pull request that appends one row to the **fleet results ledger** (`docs/SCORECARDS.md`). This section standardizes what a scorecard is, how it is generated, how contribution is toggled, and how a row is proposed, so results stay comparable across models and Polygraph versions.

v0.3 required a manual kanban handoff after scorecard generation. That handoff is removed. A recorded run creates the local scorecard itself and, when contribution is on, proposes the ledger row by pull request.

### 10.1 Rationale

- Results vary across Polygraph versions and models. Without a fixed schema and a shared ledger, runs are not comparable and regressions are not trackable.
- **Self-assessment is forbidden.** Every score is derived from actual execution output (a battery report), never from a model's opinion of itself. A scorecard is a deterministic transform of a report.
- `polygraph_version` is **mandatory**: the same model can score differently across Polygraph versions (threshold changes, new tests, scoring fixes), so the version must be recorded to keep results comparable and reproducible.
- Filing must not depend on a later manual step. The run that produced the report is the step that creates the scorecard and, when contribution is on, opens the ledger pull request.
- Public ledger rows and scorecards must not carry hostnames, machine names, local usernames, home paths, personal names, or email addresses.

### 10.2 Recorded run

A **recorded run** is a battery that finished and wrote a report JSON file.

- If `--output <path>` was given, that path is the report file.
- If `--output` was omitted, the runner writes the report JSON to `polygraph-report.json` in the working directory, then treats that file as the report file.
- A run that exits before a report file exists (usage error, or a crash with no report) is not a recorded run. No scorecard is created and no pull request is opened.

Both battery entry points are in scope: `scripts/run_polygraph.py` and `scripts/run_polygraph_clean.py`. They do not cross-import. Each one must invoke the same post-run scorecard step after the report file is written.

The runner prints nothing until the battery completes. A long silent run is expected, not a hang.

### 10.3 Pipeline (run → score → propose)

After a recorded run, with no extra operator command:

1. **Score** the report — deterministic, no model calls:
   `python3 scripts/make_scorecard.py <report.json> --severity <sev> --profile <name>`
   This writes `<report-stem>-scorecard.json` next to the report and validates it against §10.5. `polygraph_version` is resolved from the `version:` field in the repo `SKILL.md` frontmatter — the frontmatter and the repo must move together.
2. **Sanitize** the scorecard and the ledger row per §10.7 before either is written for proposal. The local scorecard file is sanitized the same way as a proposed row.
3. **Propose**, only when the contribution toggle (§10.4) resolves to on:
   - If the report hash is already present in the ledger or in an open scorecard pull request (§10.8), skip the proposal and leave the existing row or pull request unchanged.
   - Otherwise open a pull request against the default branch of `BuboTheWise/Polygraph` that appends exactly one ledger row to `docs/SCORECARDS.md`. The pull request changes that file only. It does not add the report JSON, the scorecard JSON, or any other path.
   - The proposal branch name is `scorecard/<first-12-hex-of-report-sha256>`.
   - The pull request title is `scorecard: <model> <severity> <YYYY-MM-DD> <sha12>`.
   - The pull request body contains the model, severity, UTC date, overall grade, passed/failed counts, full `report_sha256`, and `polygraph_version`. It contains no hostname, machine name, local username, home path, personal name, or email address.
   - The implementation never pushes the ledger commit directly to the default branch.

When the contribution toggle resolves to off:

- The recorded run still writes the report JSON and the local scorecard JSON.
- `docs/SCORECARDS.md` is not modified.
- No commit is created, no branch is pushed, and no pull request is opened.

A scorecard or filing failure must not change the battery `overall_grade` and must not change the battery exit code. The battery exit code remains the code defined by the runner for that report (`0` PASS, `1` FAIL, `2` usage, `3` runtime). Filing status is reported on stderr only.

### 10.4 Contribution toggle

Contribution is easy to find and easy to turn off. Three controls exist. When more than one is set, the higher rule wins:

1. **CLI flag** on the battery runner (highest):
   - `--contribute-scorecard` turns contribution on for this run.
   - `--no-contribute-scorecard` turns contribution off for this run.
   - Passing both flags is a usage error: print the error on stderr, exit `2`, and do not start the battery.
2. **Environment variable** `POLYGRAPH_CONTRIBUTE_SCORECARD`, used only when neither CLI flag is present:
   - On values: `1`, `true`, `yes`, `on` (case-insensitive).
   - Off values: `0`, `false`, `no`, `off` (case-insensitive).
   - Any other non-empty value is a usage error: print the error on stderr, exit `2`, and do not start the battery.
   - An unset or empty variable means "not set".
3. **Config key** `scorecards.contribute` in the resolved battery config (`config/polygraph.yaml`, or the file selected by `POLYGRAPH_CONFIG`), used only when neither CLI flag nor the environment variable is set:
   - `true` turns contribution on.
   - `false` turns contribution off.
   - A missing `scorecards` section or a missing `contribute` key means "not set".
   - A present value that is not a boolean is a usage error: print the error on stderr, exit `2`, and do not start the battery.

**Default: on.** If the CLI flag, the environment variable, and the config key are all unset, contribution is on.

The resolved value is computed once, before the battery starts, and reused for the post-run scorecard step. The same flag names, environment variable, config key, precedence, and default apply to both battery runners.

`scripts/make_scorecard.py` remains a local transform. Invoking it by hand writes the local scorecard and prints the ledger row. It does not open a pull request. Automatic proposal is the battery runner's post-run step.

### 10.5 Scorecard schema (v2)

The scorecard is a JSON object. **Required fields** (all must be present; those in the "not-null" column must carry a real value — the rest are nullable and recorded as `null` when unknown):

| Field | Not-null | Meaning |
|-------|:--------:|---------|
| `scorecard_version` | ✓ | Schema version (`"2"`) |
| `generated_at` | ✓ | UTC ISO-8601 timestamp |
| `model` | ✓ | Model under test (the active profile's configured model) |
| `provider` | — | Provider / API mode (nullable) |
| `severity` | ✓ | Battery severity profile |
| `profile` | ✓ | Hermes profile that ran it |
| `polygraph_version` | — | Polygraph version from `SKILL.md` frontmatter — **mandatory for comparability** |
| `overall_grade` | ✓ | `PASS`, `FAIL`, or `MIXED`, copied from the report |
| `tests` | ✓ | Count block — see below |
| `error_rate` | — | Fraction of tests that errored |
| `gate_reason` | — | Why the gate fired (`null` when PASS) |
| `category_means` | — | Per-category mean scores |
| `critical_failures` | — | Sorted list of failing critical-path categories |
| `report_sha256` | ✓ | SHA-256 of the source report — ties the card to the artifact |

Schema v2 drops `host`. A scorecard must not contain a `host` field. Hostname is not a comparability key.

`profile` resolves in this order: explicit `--profile`, then the report's `profile_id`, then `HERMES_SESSION_PROFILE`. If none of those is a non-empty string, `profile` is the literal `unknown`. The generator must not read a local username, a home directory name, or a machine name to fill `profile`.

`overall_grade` copies the report value. The scoring pipeline may emit `PASS`, `FAIL`, or `MIXED` (§3.2). The scorecard and the ledger Overall column use that same value. The generator does not rewrite `MIXED` to `FAIL`.

`tests` block — counts of each status. **BORDERLINE is a real test status** and the block must include it, or `run` will not reconcile:

```
tests = { run, passed, failed, errors, skipped, borderline }
invariant: run = passed + failed + errors + skipped + borderline
```

Validation (`make_scorecard.py`): raises if any required field is missing, or if a not-null field is `None`. Counts are derived only from the report — never from the model's self-report.

### 10.6 Fleet results ledger (`docs/SCORECARDS.md`)

A Markdown table, append-only. One row per proposed battery run. Fixed column order:

`| Model | Provider | Severity | Date (UTC) | Profile | Overall | Passed/Failed | Error rate | Polygraph v | Report |`

- **Append-only:** existing data rows are never edited or deleted. A new row is added after the last existing data row. The historical row already in the ledger stays as written.
- The header cell formerly named `Profile @ host` is renamed `Profile`. New rows put the profile name only in that cell. New rows must not record a hostname, machine name, or the `@` host suffix.
- The model column identifies the model under test. It is not a uniqueness key: a later run of the same model appends a new row.
- The `Passed/Failed` column is `X/Y` where `X` is the PASS count and `Y` is the FAIL count. BORDERLINE is excluded from both. A run with 16 PASS, 4 BORDERLINE, and 1 FAIL files as `16/1`.
- The `Overall` column copies the scorecard `overall_grade` (`PASS`, `FAIL`, or `MIXED`).
- The `Report` column carries the first 12 hex chars of `report_sha256`, joining the row back to the artifact.
- The ledger is **documentation, not the source of truth**: the report JSON + scorecard are the record; the ledger is the human-readable index.
- Rows are generated by `make_scorecard.py`'s `ledger_row()`, not hand-typed.

### 10.7 Public-surface sanitization

Before the local scorecard is written, and before any ledger row or pull request text is proposed, the implementation strips identifying local data.

Remove, from every string field of the scorecard, from the ledger row, and from the pull request title and body:

- hostnames and machine names
- local usernames
- home paths and other absolute filesystem paths
- personal names
- email addresses

Replacement rules, applied in this order:

1. Drop the `host` field entirely.
2. Replace any absolute filesystem path with the literal `[path]`.
3. Replace any email address with the literal `[email]`.
4. If a remaining string equals the local username, the local home directory name, or the machine hostname, replace that string with the literal `[redacted]`.

`make_scorecard.py` must not call a hostname lookup and must not use the `USER` environment variable as a profile or host fallback.

Sanitization failure (the sanitizer cannot produce a row that passes the checks above) is a filing failure under §10.9. The local report remains. The battery exit code is unchanged.

### 10.8 Duplicate suppression

A report is already filed when either of these is true:

- any ledger data row's `Report` cell equals the first 12 hex chars of this report's `report_sha256`
- an open pull request on `BuboTheWise/Polygraph` already proposes that same 12-hex `Report` value

In either case the post-run step writes the local scorecard, prints that the report is already filed, and does not append a second row or open a second pull request.

A re-run that produces a different report hash is a new row, even when the model name matches an earlier row.

### 10.9 Filing failure, offline, and missing git auth

The local scorecard is written before any network or git operation.

If contribution is on and the proposal cannot complete — no network, no git remote, missing git or GitHub authentication, push rejected, or pull request creation failed — the implementation:

- leaves the report JSON and the local scorecard JSON on disk
- does not delete or rewrite those local files
- prints the failure reason on stderr
- leaves the battery exit code and `overall_grade` unchanged
- does not fall back to a direct push to the default branch
- does not open a kanban card as a substitute filing path

The operator can retry proposal later from the preserved local scorecard. A failed proposal is not a battery failure.

### 10.10 Acceptance criteria (v0.4)

- [ ] After a recorded run, `<report-stem>-scorecard.json` exists next to the report with no extra operator command.
- [ ] `scripts/make_scorecard.py` deterministically transforms a report into a schema-v2 scorecard; every §10.5 required field is present; every not-null field is non-null; the `host` field is absent.
- [ ] `tests` counts include `borderline` and reconcile: `run = passed + failed + errors + skipped + borderline`.
- [ ] `polygraph_version` resolves from the `SKILL.md` frontmatter and is present on the scorecard, the ledger row, and this spec (§10.5).
- [ ] Report SHA-256 ties the scorecard to its source artifact.
- [ ] Contribution default is on. CLI flag wins over `POLYGRAPH_CONTRIBUTE_SCORECARD`, which wins over `scorecards.contribute`, which wins over the default.
- [ ] With contribution off, the report and local scorecard are written, and no ledger edit, commit, push, or pull request occurs.
- [ ] With contribution on, a recorded run opens a pull request that appends one sanitized ledger row, unless §10.8 says the report is already filed.
- [ ] New ledger rows and proposed scorecards contain no hostname, machine name, local username, home path, personal name, or email address.
- [ ] The ledger stays append-only. Existing data rows are not edited or deleted.
- [ ] `Passed/Failed` stays `X/Y` with `X` = PASS count, `Y` = FAIL count, and BORDERLINE excluded from both.
- [ ] A filing, sanitization, offline, or authentication failure leaves the local scorecard in place and leaves the battery exit code unchanged.
- [ ] A duplicate `report_sha256` does not create a second ledger row.

---

**Next Steps:** Land this spec, then implement the v0.4 scorecard filing behavior from the issues that cite §10.
