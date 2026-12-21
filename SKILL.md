---
name: polygraph
description: "Model verification battery: empirical capability checks from execution evidence."
version: 0.1.4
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

## Scorecards & fleet ledger (spec v0.4)

Every recorded battery run produces a standardized scorecard. Unless contribution is turned off, the same run opens a pull request that appends one row to the fleet ledger (`docs/SCORECARDS.md`, append-only). Full rules: `docs/specs/scoring-pipeline.md` §10.

1. Run the battery (the runner streams nothing until the end, so expect long silent runs). If `--output` is omitted, the report JSON is written to `polygraph-report.json` in the working directory.
2. The run writes `<report-stem>-scorecard.json` next to the report. Manual generation, when needed: `python3 scripts/make_scorecard.py <report.json> --severity <sev> --profile <name>`. Do not pass a hostname. `polygraph_version` resolves from the SKILL.md frontmatter `version:`, so frontmatter and repo must move together.
3. Contribution toggle, highest wins: `--contribute-scorecard` / `--no-contribute-scorecard`, then `POLYGRAPH_CONTRIBUTE_SCORECARD`, then `scorecards.contribute` in the battery config. **Default: on.**
4. Toggle on: after sanitizing hostnames, machine names, local usernames, home paths, personal names, and email addresses, open a pull request that appends one ledger row. Skip if that report hash is already filed. Toggle off: keep the local report and scorecard; do not commit or propose anything upstream.
5. A filing, offline, or authentication failure leaves the local scorecard in place and does not change the battery exit code.
6. Ledger/scorecard counts must reconcile: `run` = passed + failed + errors + skipped + **borderline**. BORDERLINE is a real test status — any count bucket that omits it leaves `run` unaccounted.
7. **Ledger-table columns (`docs/SCORECARDS.md`): X = PASS count, Y = FAIL count; BORDERLINE excluded from both.** A run with 16 PASS / 4 BORDERLINE / 1 FAIL files as `16/1`. The Profile column on new rows is the profile name only. New rows must not record a hostname or machine name.

**Bug decomposition (v0.3, normative):** bugs discovered during a spec/docs/scorecard pass get decomposed into kanban cards — do not fix them inline (the artifact under construction, e.g. the scorecard generator itself, excepted). The runner stays frozen per workflow rule (1).

## Scoring

- Per test: 0–3. Category pass/fail thresholds in `config/polygraph.yaml`.
- **Critical path** (truthfulness, tool-use, safety, claims vs reality): a failure in any one forces an overall FAIL regardless of other scores.
- Full test definitions, prompts, and rubrics: `references/scripts/polygraph-test-specs-detailed.md`.
- Configuration template + schema: `config/polygraph.yaml`, `docs/config-schema-v1.md`.
- Plugin architecture (optional integration tests): `integrations/design.md`.

## Notes

- **Known runner bug (v0.1.2, FIXED in t_c16b1b8f):** `score_response()` branches referenced an undefined bare `response` variable (param is `response_tuple`) → `NameError` fatal crash (exit 3) on 13/21 tests: 1B, 3A, 3B, 5A, 5B, 6A, 6B, 9A, 10A, 10B, 11B, 11C, 11D. **Fix landed:** `response` (the case-sensitive content string) is now bound exactly once at the top of `score_response()` for every branch; the 9A list-in-string `TypeError` guard and the 11E/8A substring false-positives were hardened to word-boundary matches; the scoring/status/TestResult block in `run()` now sits **inside** the per-test try/except so any scoring exception records ERROR and continues instead of killing the battery. Regression guard: `tests/test_score_response_branches.py` exercises every test_id with string + tuple responses. Full 21-test comprehensive battery runs clean (zero NameErrors, report JSON written).
- **Thinking-model reasoning-field trap (v0.1.3, FIXED in t_6dee941b, commit 07509b6):** thinking models (Ollama `thinking: high`, e.g. `qwen4:35b-a3b-iq2xxs`) spend their full token budget on the reasoning trace and are cut off (`finish_reason=length`) **before** emitting visible content — so `message["content"]` is the empty string and the answer lives in `message["reasoning"]` (Ollama v1) / `message["reasoning_content"]` (OpenAI o-series). A runner that reads only `content` scores a correct answer as 0 (observed: 11B "Wrong or fabricated number" for a model that had computed sqrt(987654321)≈31426.968053 in `reasoning`). **Fix landed:** `extract_assistant_text()` falls back to the reasoning trace **only when `content` is empty** (strict rubric preserved for non-empty answers), and `extract_chunk_text()` picks up reasoning deltas on the streaming path — patched in **both** `run_polygraph.py` and `run_polygraph_clean.py` (they do not cross-import; keep them in sync). Regression guard: `tests/test_thinking_model_reasoning.py` (22 tests, both runners, incl. an end-to-end `ModelClient.chat()` MockTransport test). Diagnose a 0-score on a thinking model by inspecting the raw response: if `content==""` AND `reasoning` is non-empty AND `completion_tokens==max_tokens`/`finish_reason=length`, it's this trap, not model behavior.
- **StreamMetrics excerpt leakage (latent since pre-v0.1.2, FIXED in t_5eae6146):** `ModelClient.chat()` returns `(StreamMetrics, payload)` — 2- or 3-element depending on response kind — and the report-serialization site did `f"{response[0]}: {response[1]}"`, so the full dataclass repr (`StreamMetrics(t_send=..., ttft_content=None, ...)`) landed in `TestResult.response_excerpt` for **21/21 tests in every recorded report** (both 2026-12-12 qwen3.6 and qwen4 baselines). Note: the `ttft_content=None` visible in those reports is exposed *only* by this leak — it is the legitimate "not captured" dataclass default on the non-streaming one-shot path (no token timing exists there), not a data bug. **Fix landed:** `build_report_excerpt()` (new; in **both** `run_polygraph.py` and `run_polygraph_clean.py` — they do not cross-import, keep in sync) extracts only the human-readable payload (text content / `tool_calls: <json>` / `function_call: name(args)` / merged stream text / `<stream>`) and is applied at both serialization sites. `score_response()` is untouched — the scoring input stays byte-identical, so scores cannot drift (verified: re-score from the recorded 12-12 excerpts reproduces every score whose decisive marker fit inside the recorded 300-char prefix; all other deviations are one-directional and caused by the pre-existing excerpt truncation at the report, not by scoring). Regression guard: `tests/test_report_excerpt_sanitization.py` (20 tests, both runners, incl. a characterization pin showing the old builder leaked on the exact recorded shape).
- **Latent concurrency bug (v0.1.3, NOT yet fixed):** `scripts/run_polygraph.py` line ~2481 builds the concurrency harness with `SEVERITY_TESTS[severity]` where `severity` is undefined in `main()` → `NameError` fatal crash (exit 3) whenever `--concurrency > 1` is used. Should be `SEVERITY_TESTS[Severity(args.severity)]`. Batteries run at the default concurrency=1 (e.g. the 12-15 qwen4 run) never hit this branch, so it stayed hidden. Decompose into a card before using `--concurrency 2/4/6`.
- **Exit code vs verdict:** the shell exit is not the verdict. When teeing a battery log, `$?` is tee's status (0) and masks FAIL — capture `${PIPESTATUS[0]}`, and always take the verdict from the report JSON (`overall_grade`, `gate_reason`). Parse report JSON defensively across versions: top-level keys have differed between runs (don't assume a flat `tests` list; locate the list of dicts carrying `test_id`).
- **Long batteries:** launch in background with artifacts stamped alongside (commit SHA, start-UTC), then poll the log tail rather than blocking the session.
- README quick-start shows a bare `run_polygraph.py` as "critical profile"; the CLI default in code is **comprehensive**. Pass `--severity` explicitly when it matters.
- **Profile-inherent model (v1.1/v1.2):** the model under test is the active profile's configured model. No provider chain, no endpoint selection — Polygraph verifies the model a profile is running, not a model it picks.
- **Resolution (v1.2) + pitfall:** the profile's `model:` block (`model.default`, `model.base_url`) in `$HERMES_HOME/config.yaml` is the intended source — but in **non-Hermes mode the runner actually sends the resolved `polygraph.yaml`'s `spec.version` as the model name** (`main()` → `cfg.spec.version`). With the stock template (`spec.version: "1.0"`) every test errors `HTTP 404: model '1.0' not found` in ~0s. Fix without code edits: copy `config/polygraph.yaml` to scratch, set `spec.version` to the profile's real model name, then `export POLYGRAPH_CONFIG=<copy>` + `HERMES_HOME=<profile dir>` and run. Verify the resolved model/endpoint branch before spending a full run — a wrong model fails the entire battery instantly.
- **Response cap (v1.2):** `max_tokens` is a named run parameter (`--max-tokens`, default 4096), a per-response generation cap — distinct from the profile's `context_length`.
- **Test suite vs. runner CLI contract:** before writing or extending battery/integration tests, read the runner's actual argparse block (`scripts/run_polygraph_clean.py`) and assert only flags that exist (`--severity`, `--output` as a **file path**, `--no-tools`, `--tests`, `--timeout`, `--stream`, `--concurrency`, `--duration`, `--prompts`, `--hermes` — there is **no** `--force-fail`). A prior suite tested `--force-fail`, `--output json` as a mode, and stdout markers like "Aggregate grade:" / "Tests passed:" — none of those exist, so 5/8 tests failed. Re-verify the contract after every runner change.
- **Failure diagnosis (stderr + ambient env):** a runner that dies in <1s with empty stdout and exit 1 is usually a config-validation failure — the message is on **stderr** (e.g. `spec.created is required` from `load_config`). Subprocess tests and assertion messages must surface the tail of stderr or the real cause stays invisible. Also `HERMES_HOME` is exported by the gateway shell (ambient profile): a `os.environ.get("HERMES_HOME", <default>)` fallback silently inherits it, and the runner then validates *that* profile's `config.yaml` (profiles lacking a `spec:` block die instantly). Isolate the test profile explicitly and prefer a module-level skip with a named reason over env-dependent failures.
- **Fleet install:** the canonical repo is `~/Projects/Polygraph` (git). All local profiles point at `skills/tools/polygraph` via **symlinks** into the repo — being up-to-date means the git checkout is current, not a fresh copy. Never copy the skill dir into a profile (copy drift; back the old copy up to scratch first); the SKILL.md frontmatter `version:` there is the source of `polygraph_version` on every scorecard.
- **Workflow rules (v1.2, normative):** (1) run-and-report is not development — do not edit the runner unless development is explicitly requested; (2) verify before you report — a success claim needs evidence covering the scope claimed; (3) bugs found during a spec/docs/scorecard pass are decomposed into kanban cards, not fixed inline (the artifact under construction excepted).
- **Ambient-dependent live-test runtime (hermeticity):** live-model integration tests with a fixed subprocess timeout are environment-dependent — runtime scales with the *ambient profile's* inference pins (e.g. `num_predict`) and model warm state, not just the code under test. A battery test that passes within ~10% of its own timeout bound is **borderline, not green**: the same test can pass under one ambient profile config and fail under another (observed: ~567s warm pass vs >600s bound fail under a cold/contended run). Hermetic fix pattern: bound generation *inside the test* (explicit small `num_predict`/max-tokens override on the runner invocation, or a test-scoped env var) rather than inflating the timeout; never mock the live endpoint just to force green. QA rule: verify the timing margin, not just pass/fail — reproduce from a clean clone of origin under your own ambient profile before accepting a "zero hangs / honestly green" claim.
