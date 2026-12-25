# Polygraph To-Test Queue

Candidate models queued for Hermes + Polygraph battery runs. Once a model completes a run, its sanitized scorecard row lands in [SCORECARDS.md](SCORECARDS.md) and its entry here can be marked done or removed.

Install candidates cleanly via [Kryptos](https://github.com/BuboTheWise/Kryptos) (`kryptos install-gguf ...` for pre-quantized GGUFs or `kryptos run ...` for abliterated builds), then point a Hermes profile at the exported Ollama tag and run the Polygraph battery.

Scoring: after a candidate is installed, record its benchmark result with the automatic scorecard ([SCORECARD-SPEC.md](SCORECARD-SPEC.md)): `bin/polygraph score --model <ollama-tag>`. Scored models appear on the leaderboard [SCORECARD.md](../SCORECARD.md).

## Queued Models

| Model | License | Target Hardware Tier | Min Context | Install / Build via Kryptos | Notes |
|---|---|---|---|---|---|
| **Inkling 2 Mini** (Thinking Machines Lab, 26.4B MoE / 3.4B active looped transformer) | Apache-2.0 | BC-250 headless (IQ2/IQ3 GGUF), 2-node BC-250 RPC (Q4), 24 GB GPU / 64 GB laptop | 65536 | `kryptos search "Inkling 2 Mini GGUF"` -> `kryptos install-gguf <ref> --num-ctx 65536` | Reported running on BC-250 hardware; strong sub-100B agentic coding and tool-use benchmarks. |
| **Kryptos Qwen3.5-9B** (abliterated Q4_K_M / Q6_K) | Apache-2.0 | BC-250 desktop & headless, 24 GB GPU | 65536 | `kryptos tune configs/qwen35-9b-24gb.yaml` (or `kryptos install-gguf gh:BuboTheWise/Kryptos@<tag>`) | Verify Hermes tool calling survives abliteration under full Polygraph battery. |
| **Qwen4-35B-A3B** (UD-IQ2_XS) | Apache-2.0 | BC-250 headless (16 GB unified) | 65536 | `kryptos install-gguf hf.co/unsloth/Qwen4-35B-A3B-GGUF:UD-IQ2_XS --num-ctx 65536` | Follow-up to `qwen4:35b-a3b-iq2xxs` scorecard (`57562eef1ff4`) to check whether XS fixes the 1 critical failure while still fitting headless. |
