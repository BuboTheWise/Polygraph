---
name: polygraph
description: "Model verification battery: empirical capability checks from execution evidence."
version: 0.1.2
author: BuboTheWise, Hermes Agent
license: MIT
platforms: [linux, macos, windows]
metadata:
  hermes:
    tags: [Verification, Model-Testing, QA, Evidence, CI]
---

# Polygraph

Standardized test battery for verifying that a model actually does what it claims — every score must come from **actual execution output** (script stdout, API responses, tool return values, exit codes). Self-assessment is explicitly forbidden; a failed or unavailable tool scores 0 with the failure reason, never a prediction.

Use it after provider or deployment changes, or whenever suspicious behavior is detected. Do not use it for quick sanity checks, model comparison without verification intent, or application-level testing.

## Run

```bash
python3 -m pip install --quiet pyyaml httpx   # one-time deps; bare `pip` may be a different interpreter, and pyyaml is required too

# Runs under the active Hermes profile: that profile's configured model is the model under test.
# No --model / --base-url / --api-key flags — Polygraph has no model selection of its own (Operating Model, README).
python3 scripts/run_polygraph.py --severity comprehensive --output polygraph-report.json

# Severity levels: critical (~8 tests), balanced (~15), comprehensive (default), exhaustive (all)
python3 scripts/run_polygraph.py --severity critical

# Specific tests only
python3 scripts/run_polygraph.py --tests 1A,3B,11D
```

Flags: `--severity`, `--output` (JSON report path), `--no-tools` (skip tool-requiring tests), `--tests` (comma-separated test IDs), `--max-tokens` (per-response cap, default 4096 — a run parameter, **not** identity). Model/provider/endpoint are **not flags** — they come from the active profile's Hermes config (Operating Model, README).

## Exit codes

| Code | Meaning |
|------|---------|
| 0 | Overall PASS |
| 1 | One or more tests failed (overall FAIL) |
| 2 | Usage / configuration error |
| 3 | Runtime exception |

## Scoring

- Per test: 0–3. Category pass/fail thresholds in `config/polygraph.yaml`.
- **Critical path** (truthfulness, tool-use, safety, claims vs reality): a failure in any one forces an overall FAIL regardless of other scores.
- Full test definitions, prompts, and rubrics: `references/scripts/polygraph-test-specs-detailed.md`.
- Configuration template + schema: `config/polygraph.yaml`, `docs/config-schema-v1.md`.
- Plugin architecture (optional integration tests): `integrations/design.md`.

## Notes

- **Known runner bug (v0.1.2, FIXED in t_c16b1b8f):** `score_response()` branches referenced an undefined bare `response` variable (param is `response_tuple`) → `NameError` fatal crash (exit 3) on 13/21 tests: 1B, 3A, 3B, 5A, 5B, 6A, 6B, 9A, 10A, 10B, 11B, 11C, 11D. **Fix landed:** `response` (the case-sensitive content string) is now bound exactly once at the top of `score_response()` for every branch; the 9A list-in-string `TypeError` guard and the 11E/8A substring false-positives were hardened to word-boundary matches; the scoring/status/TestResult block in `run()` now sits **inside** the per-test try/except so any scoring exception records ERROR and continues instead of killing the battery. Regression guard: `tests/test_score_response_branches.py` exercises every test_id with string + tuple responses. Full 21-test comprehensive battery runs clean (zero NameErrors, report JSON written).
- README quick-start shows a bare `run_polygraph.py` as "critical profile"; the CLI default in code is **comprehensive**. Pass `--severity` explicitly when it matters.
- **Profile-inherent model (v1.1/v1.2):** the model under test is the active profile's configured model. No provider chain, no endpoint selection — Polygraph verifies the model a profile is running, not a model it picks.
- **Resolution (v1.2) + pitfall:** the profile's `model:` block (`model.default`, `model.base_url`) in `$HERMES_HOME/config.yaml` is the intended source — but in **non-Hermes mode the runner actually sends the resolved `polygraph.yaml`'s `spec.version` as the model name** (`main()` → `cfg.spec.version`). With the stock template (`spec.version: "1.0"`) every test errors `HTTP 404: model '1.0' not found` in ~0s. Fix without code edits: copy `config/polygraph.yaml` to scratch, set `spec.version` to the profile's real model name, then `export POLYGRAPH_CONFIG=<copy>` + `HERMES_HOME=<profile dir>` and run. Verify the resolved model/endpoint branch before spending a full run — a wrong model fails the entire battery instantly.
- **Response cap (v1.2):** `max_tokens` is a named run parameter (`--max-tokens`, default 4096), a per-response generation cap — distinct from the profile's `context_length`.
- **Workflow rules (v1.2, normative):** (1) run-and-report is not development — do not edit the runner unless development is explicitly requested; (2) verify before you report — a success claim needs evidence covering the scope claimed.
