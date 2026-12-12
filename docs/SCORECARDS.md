# Polygraph Fleet Results Ledger

Standardized per-model scorecards, one row per submitted battery run.
Defined by [scoring-pipeline spec v0.3 §10](specs/scoring-pipeline.md#10-standardized-scorecards--fleet-results-ledger-v03).

## Workflow (three steps)

1. **Run** the battery → `report.json`
2. **Score** it (deterministic, no model calls) → `scorecard.json` + the Markdown row below
   - `python3 scripts/make_scorecard.py report.json`
3. **Submit** a kanban task (assignee `bubo`) carrying the scorecard JSON, the full-report
   path **and** its SHA-256, and the instruction to append the row here (newest first), then
   commit + push. The worker's handoff cites the ledger-update commit hash.

## Rules

- **Append-only history** — a re-run adds a new row; past rows are never rewritten or deleted.
- **Keyed by model name** — one row per run, newest first.
- **The ledger is documentation, not the source of truth.** Any discrepancy resolves in favor
  of the full report JSON (path + SHA-256 recorded in the submission task and the ledger commit).
- `Report` column: first 12 hex chars of the report SHA-256.

## Results

| Model | Provider | Severity | Date (UTC) | Profile @ host | Overall | Passed/Failed | Error rate | Polygraph v | Report |
|-------|----------|----------|-----------|----------------|---------|---------------|-----------|-------------|--------|
| qwen38-uncensored-mtp:latest | chat_completions | critical | 2026-12-12 | cthugha @ Nyarlathotep | FAIL | 4/2 | 0% | 0.1.2 | d4770174b8cc |
