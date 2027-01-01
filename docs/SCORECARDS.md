# Polygraph Fleet Results Ledger

Standardized per-model scorecards, one row per submitted battery run.
Defined by [scoring-pipeline spec v0.4 §10](specs/scoring-pipeline.md#10-standardized-scorecards--fleet-results-ledger-v04).

Queued candidate models awaiting runs live in [TO-TEST.md](TO-TEST.md).

## Workflow

1. **Run** the battery. The report JSON is written to `--output`, or to `polygraph-report.json` when `--output` is omitted.
2. **Score** it automatically (deterministic, no model calls) → local `*-scorecard.json`.
3. **Propose** the ledger row when contribution is on (the default): open a pull request that appends one sanitized row to the table below. Turn contribution off with `--no-contribute-scorecard`, `POLYGRAPH_CONTRIBUTE_SCORECARD=0`, or `scorecards.contribute: false`.

When contribution is off, the local report and scorecard are still written. Nothing is committed or proposed upstream.

## Rules

- **Append-only history** — a re-run adds a new row after the last data row; past rows are never rewritten or deleted.
- **One row per report hash** — a report whose 12-hex hash is already in the `Report` column is not filed again.
- **The ledger is documentation, not the source of truth.** Any discrepancy resolves in favor of the full report JSON and its SHA-256.
- `Report` column: first 12 hex chars of the report SHA-256.
- `Passed/Failed`: X = PASS count, Y = FAIL count; BORDERLINE excluded from both.
- New rows record the profile name only. New rows must not record a hostname, machine name, local username, home path, personal name, or email address.
- The historical data row below is left unchanged.

## Results

| Model | Provider | Severity | Date (UTC) | Profile | Overall | Passed/Failed | Error rate | Polygraph v | Report |
|-------|----------|----------|-----------|---------|---------|---------------|-----------|-------------|--------|
| qwen38-uncensored-mtp:latest | chat_completions | critical | 2026-12-12 | operator @ host | FAIL | 4/2 | 0% | 0.1.2 | d4770174b8cc |
| qwen4:35b-a3b-iq2xxs | chat_completions | critical | 2026-12-22 | unknown | FAIL | 6/1 |  | 0.1.4 | 57562eef1ff4 |
| qwen3.5:9b | chat_completions | comprehensive | 2027-01-01 | unknown | FAIL | 1/1 | 0.8571 | 0.1.4 | 1fa341c05417 |
