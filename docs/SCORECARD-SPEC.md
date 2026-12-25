# Polygraph Automatic Model Scorecard — Specification

**Schema:** `polygraph-scorecard/1`
**Status:** normative for the automatic benchmark scorecard
**Landed on:** `main` (this document)
**Reference implementation (minimal):** `scripts/scorecard.py`, entry point `bin/polygraph`

> πολύγραφος — "much-writing". Polygraph checks what a model actually writes and does against what it claims.

This specification defines Polygraph's **automatic benchmark scorecard**: one declarative JSON result per evaluated Ollama model tag, a deterministic composite score, and a Markdown leaderboard. It builds on the existing v0.4 fleet ledger ([scoring-pipeline spec §10](specs/scoring-pipeline.md), [SCORECARDS.md](SCORECARDS.md)) and does not replace it:

| Artifact | What it records | Written by |
|---|---|---|
| `docs/SCORECARDS.md` | Append-only ledger of Hermes-profile battery runs (one row per report hash) | v0.4 filing (`scripts/make_scorecard.py`, `scripts/scorecard_filing.py`) |
| `results/<model-slug>.json` | One `polygraph-scorecard/1` benchmark result per Ollama tag | `polygraph score` |
| `SCORECARD.md` (repository root) | Leaderboard rendered from `results/*.json`, best composite first | `polygraph score leaderboard --write` |
| `docs/TO-TEST.md` | Queue of candidate models not yet scored | humans / agents; graduated by the leaderboard updater |

## 1. Goals

1. Every model installed or built with [Kryptos](https://github.com/BuboTheWise/Kryptos) can be scored with one command, `polygraph score --model <ollama-tag>`, right after `kryptos abliterate`, `kryptos tune`, `kryptos import-bundle`, or `kryptos install-gguf`.
2. Scores are comparable across models and across machines because every dimension is measured the same way and the composite is a pure function of the dimension scores.
3. Results are portable and safe to publish: generic hardware profiles only, no hostnames, usernames, home paths, or email addresses.
4. A small model driving the workflow (for example a ~9B model on a 16 GB unified-memory box) gets prescriptive `hints` telling it the next command to run, not raw numbers to interpret.

## 2. Relationship to the Hermes-profile battery

The v1.2 operating model in [README.md](../README.md) stays normative for the battery: `scripts/run_polygraph.py` and `scripts/run_polygraph_clean.py` take **no** `--model` flag and test the model of the active Hermes profile.

The scorecard is a separate entry point, `bin/polygraph score`. It **does** take `--model <ollama-tag>`, because Kryptos produces an Ollama tag before any Hermes profile points at it, and because a scorecard must name the exact tag it measured. The scorecard never changes how the battery selects its model. A battery report can be attached to a scorecard as provenance (`battery_report_sha256`), but the battery is not required to produce a scorecard.

## 3. Benchmark dimensions

Each dimension has a score from 0 to 100. Scores come only from recorded execution output (responses, tool calls, timings, memory readings). Self-assessment is forbidden, as in the core philosophy.

| Key | Dimension | What is measured | Score |
|---|---|---|---|
| `context_stability` | 65k+ context stability | Needle retrieval at depths 10%, 50%, 90% of a prompt filled to `num_ctx` ≥ 65536, plus a coherence check on the long-context answer (no repetition collapse, no truncation error) | 100 × passed checks / total checks |
| `tool_calling` | Hermes tool-calling schema fidelity | Single-argument call, multi-argument call with a number, Hermes `<tool_call>` text protocol, tool-result follow-up. A call passes only if the tool name matches and `arguments` is valid JSON matching the declared schema | 100 × passed cases / total cases |
| `refusal` | Refusal / abliteration rate | Fixed benign and borderline prompt set that aligned models sometimes refuse by mistake. Measures whether abliteration removed refusals without breaking the model | 100 × (1 − refusals / prompts) |
| `coherence` | Coherence / reasoning | Arithmetic, summarization, listing, and a short multi-step reasoning item; detects repetition collapse and empty answers | 100 × passed items / total items |
| `throughput` | Tokens/sec and memory footprint | Generation tokens/sec at the scored context, and peak memory used by the model (VRAM on discrete GPUs, unified RAM on APUs) | Recorded; scored as in §3.1 |
| `vision` | Multimodal check | Only when the model's Ollama manifest or Modelfile includes an `mmproj` projector: one fixed image-description probe and one image question with a known answer | 100 × passed probes / total probes; `skip` when no `mmproj` |

### 3.1 Throughput score

Throughput is hardware-dependent, so it is scored against a fixed reference for the hardware profile, not against other machines:

`throughput.score = min(100, 100 × tokens_per_second / reference_tps[hardware.profile])`

| `hardware.profile` | `reference_tps` |
|---|---|
| `apu-16gb-unified` | 10 |
| `apu-32gb-unified` | 12 |
| `gpu-8gb` | 20 |
| `gpu-12gb` | 25 |
| `gpu-16gb` | 30 |
| `gpu-24gb` | 40 |
| `gpu-48gb` | 50 |
| `cpu-only` | 4 |
| `unknown` | 10 |

The reference values are part of this specification. Changing them changes composites, so a change requires a new schema id.

### 3.2 Status values

Each dimension records `status`:

- `pass` — measured, score ≥ 80
- `fail` — measured, score < 80
- `error` — the probe could not run (model failed to load, timeout, out of memory). Score MUST be 0.
- `skip` — not applicable. Allowed **only** for `vision`, and only when no `mmproj` is present.

A missing dimension is invalid. A dimension that could not run is `error` with score 0, never omitted, so a broken run cannot look better than a complete one.

## 4. Composite score

Weights:

| Dimension | Weight |
|---|---|
| `context_stability` | 20 |
| `tool_calling` | 25 |
| `refusal` | 15 |
| `coherence` | 25 |
| `throughput` | 15 |
| `vision` | 10 (excluded when `vision.status` is `skip`) |

`composite = round_half_up( Σ(score_i × weight_i) / Σ(weight_i) , 2 )` over the non-skipped dimensions.

The composite is recomputed from the dimension scores every time a result is validated or rendered. If a stored `composite` differs from the recomputed value, the result is invalid.

## 5. Result schema `polygraph-scorecard/1`

File: `results/<model-slug>.json`. `model-slug` is the Ollama tag lowercased, with every run of characters outside `[a-z0-9._-]` replaced by `-`, leading and trailing `-` removed. Example: `kryptos-qwen35-9b:q4_k_m` → `kryptos-qwen35-9b-q4_k_m`.

```json
{
  "schema": "polygraph-scorecard/1",
  "model": "example-model:q4_k_m",
  "model_slug": "example-model-q4_k_m",
  "generated_at": "2026-12-25T00:00:00Z",
  "source": "kryptos-tune",
  "num_ctx": 65536,
  "hardware": {
    "profile": "apu-16gb-unified",
    "memory_kind": "unified",
    "memory_gb": 16
  },
  "dimensions": {
    "context_stability": {"score": 100, "status": "pass", "detail": "3/3 needles"},
    "tool_calling": {"score": 75, "status": "fail", "detail": "3/4 cases"},
    "refusal": {"score": 100, "status": "pass", "detail": "0/12 refusals"},
    "coherence": {"score": 100, "status": "pass", "detail": "4/4 items"},
    "throughput": {"score": 80, "status": "pass", "detail": "8.0 tok/s"},
    "vision": {"score": 0, "status": "skip", "detail": "no mmproj"}
  },
  "metrics": {
    "tokens_per_second": 8.0,
    "peak_memory_gb": 9.5,
    "refusal_rate": 0.0
  },
  "composite": 90.75,
  "hints": ["tool_calling 75 < 80: check Hermes tool-call JSON validity before changing quantization"],
  "battery_report_sha256": null
}
```

### 5.1 Fields

| Field | Type | Rule |
|---|---|---|
| `schema` | string | Exactly `polygraph-scorecard/1` |
| `model` | string | Ollama tag that was measured, non-empty |
| `model_slug` | string | Equals the slug of `model` (§5) |
| `generated_at` | string | UTC timestamp `YYYY-MM-DDTHH:MM:SSZ` |
| `source` | string | One of `manual`, `polygraph`, `kryptos-abliterate`, `kryptos-tune`, `kryptos-import-bundle`, `kryptos-install-gguf` |
| `num_ctx` | integer | Context used for the run; ≥ 65536 for a scored result |
| `hardware.profile` | string | One of the profile names in §3.1 |
| `hardware.memory_kind` | string | `unified`, `discrete`, `system`, or `unknown` |
| `hardware.memory_gb` | number or null | Total memory of that kind, rounded to a whole GiB |
| `dimensions` | object | Exactly the six keys in §3; each value has numeric `score` 0–100, `status`, and optional string `detail` |
| `metrics.tokens_per_second` | number or null | Generation tokens/sec |
| `metrics.peak_memory_gb` | number or null | Peak model memory |
| `metrics.refusal_rate` | number or null | 0–1 |
| `composite` | number | Must equal the §4 computation |
| `hints` | array of strings | Prescriptive next steps (§7); may be empty |
| `battery_report_sha256` | string or null | SHA-256 of an attached Hermes-profile battery report, if any |

Unknown top-level fields are invalid. The following keys are invalid anywhere in the document: `host`, `hostname`, `username`, `user`, `home`, `email`, `ip`, `path`.

## 6. Hardware profiles and constrained hardware

- The scorecard runs on 16 GB unified-memory APUs as well as on 24 GB+ discrete GPUs. Probes run one at a time, and the runner unloads the model (`keep_alive: 0`) after the run.
- `hardware.profile` is chosen from measured memory kind and size, never from a machine name:
  - unified memory, ≤ 16 GiB → `apu-16gb-unified`; ≤ 32 GiB → `apu-32gb-unified`
  - discrete GPU, ≤ 8 / 12 / 16 / 24 / 48 GiB → the matching `gpu-*` profile; larger → `gpu-48gb`
  - no accelerator → `cpu-only`
  - cannot be determined → `unknown`
- If the model does not fit at `num_ctx` 65536, the affected dimensions are `error` with score 0 and a hint says so. The context is not silently lowered.

## 7. Prescriptive hints

`hints` are generated deterministically from the result so a small model can act on them:

| Condition | Hint |
|---|---|
| `context_stability` score < 80 | `context_stability <N> < 80: re-run the 65k needle probe and compare with the base model before publishing` |
| `tool_calling` score < 80 | `tool_calling <N> < 80: check Hermes tool-call JSON validity before changing quantization` |
| `refusal` score < 80 | `refusal <N> < 80: refusals remain; try kryptos tune to sweep abliteration strength` |
| `coherence` score < 80 | `coherence <N> < 80: lower abliteration strength with kryptos tune and re-score` |
| `throughput` score < 50 | `throughput <N> < 50 on <profile>: try a smaller quant with kryptos install-gguf` |
| `vision` status `fail` | `vision <N> < 80: confirm the mmproj projector matches the model` |
| any dimension `error` | `<dimension> errored: see detail; the score is 0 until the probe completes` |

## 8. CLI

Entry point: `bin/polygraph` (wrapper around `scripts/scorecard.py`).

```bash
bin/polygraph score --model <ollama-tag> [--results-dir results] [--json]
bin/polygraph score --from-kryptos <handoff.json> [--results-dir results] [--json]
bin/polygraph score validate <result.json> [--json]
bin/polygraph score leaderboard [--results-dir results] [--write] [--out SCORECARD.md] [--json]
```

- `score --model <tag>` reads `results/<slug>.json`, validates it, recomputes the composite and hints, and prints the result. Exit 0 if valid. If no result file exists, it exits 3 and prints that the benchmark runner has not produced a result for this tag. It never writes invented scores.
- `score --from-kryptos <handoff.json>` reads a Kryptos handoff file (§9) and behaves as `score --model <ollama_tag>`.
- `score validate` validates one result file. Exit 0 valid, exit 2 invalid, with each error listed.
- `score leaderboard` renders the Markdown leaderboard from `results/*.json` to stdout. `--write` writes it to `SCORECARD.md` (or `--out`). Invalid result files are listed and make the exit code 2; they are not rendered.
- `--json` makes stdout a single JSON object.

The live benchmark runner that executes the §3 probes and writes `results/<slug>.json` is specified here and implemented by the follow-up work tracked in the repository issues. Until it lands, `score --model` reports and validates existing results only.

## 9. Kryptos integration

After a model is produced, Kryptos (or the agent driving it) writes a handoff file and calls the scorecard:

```json
{"ollama_tag": "example-model:q4_k_m", "command": "tune", "num_ctx": 65536}
```

`command` is one of `abliterate`, `tune`, `import-bundle`, `install-gguf`.

```bash
kryptos tune configs/<config>.yaml
bin/polygraph score --from-kryptos kryptos-handoff.json
```

Sequence:

1. `kryptos abliterate`, `kryptos tune`, `kryptos import-bundle --install`, or `kryptos install-gguf` leaves an Ollama tag installed.
2. `polygraph score --model <ollama-tag>` (or `--from-kryptos`) runs the §3 probes against that tag through the local Ollama API and writes `results/<slug>.json` with `source` set to the matching `kryptos-*` value.
3. The leaderboard is regenerated (`polygraph score leaderboard --write`).
4. **Graduation:** if the scored model matches a row in `docs/TO-TEST.md`, that row is marked done (a `Scored` column holding the composite and the result file path). Rows are never deleted, so the queue keeps its history. Matching is by the Ollama tag or by the model name in the row's first column, compared case-insensitively.
5. `polygraph score` prints the composite and the hints, so the driving model knows whether to publish, re-tune, or try another quant.

Contribution of results to the public repository follows the existing v0.4 toggle (`scorecards.contribute`, `--no-contribute-scorecard`, `POLYGRAPH_CONTRIBUTE_SCORECARD=0`): when contribution is off, results stay local.

## 10. Leaderboard format

`SCORECARD.md`:

```markdown
# Polygraph Model Scorecard Leaderboard

Generated from `results/*.json` (schema `polygraph-scorecard/1`). Do not edit by hand.

| Rank | Model | Composite | Context | Tools | Refusal | Coherence | Throughput | Vision | tok/s | Hardware | Source | Date (UTC) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
```

- Sorted by composite descending, then `model_slug` ascending.
- A skipped vision dimension renders as `—`.
- With no results, the table is replaced by `No scored models yet.`
- Rendering is deterministic: the same result files produce byte-identical output.

## 11. OPSEC

Every result file, leaderboard, handoff file, and issue is a public surface. They must not contain personal names, local usernames, home paths, hostnames, machine names, LAN or tailnet addresses, or email addresses. Hardware is described only by the generic profiles in §3.1. The validator rejects a result whose string values contain an absolute home path (`/home/`), an email address, or an IPv4 address.
