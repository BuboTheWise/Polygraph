# t_0d8f0a6f — Polygraph full-harness green run (attempt 2)

Date: 2026-12-13. Base: origin/main `29b7da4`. Result: **all green**, pushed as `8d574b5`.

## Clean-baseline reds on origin HEAD (29b7da4)

| Suite | Clean result | Root cause |
|---|---|---|
| pytest (root + tests/) | 1 failed / 288 passed / 2 skipped | `test_cli_integration.py::test_cli_integration` — subprocess timeout (test asserted flags the CLI didn't implement) |
| tests/e6-checks.bats | 0 tests run (abort) | `load "${HOME}/.hermes/tools/node-.../bats/load.bash"` — machine-specific path, missing on this box; also `../bin/pithos` cwd-relative (breaks from repo root) |
| wf b2-repo-packages.bats | abort: `Could not find .../tests/library` | `load library` → `library.bash` untracked/absent on origin |
| wf e5-checks.bats | abort: same load failure | same |
| wf h2-checks.bats | never ran (file aborted batch) | `BIN` unset → `./bin/pithos` relative to `.github/workflows/tests` |
| tests/bats_b4.t | 13/13 green | — |
| acceptance-check.sh | PASS | — |

## Fixes (commit 8d574b5, 10 files)

- `.github/workflows/tests/library.bash` (new) — `BIN` now defaults to **repo root** (matches h2 + ci.yml convention "CI env var pointing at repo root"), not the pithos binary.
- `.github/workflows/tests/b2-repo-packages.bats` — rewritten: real assertions via `run "$PITHOS" ...`, no `pass` builtin (absent in Bats 1.11.0), no `grep -c X file || echo 0` double-emit, OPSEC greps target real files.
- `.github/workflows/tests/e5-checks.bats` — same treatment; every service asserted as its own `^svc:` status line.
- `bin/pithos` + `bin/pithos_b2_checks.py` (new) + `bin/pithos_e5_checks.py` (new) — `b2-repo-packages` (dry-run reports package parity, exit 0) and `pithos-e5-check` (NOM-6 service set, 5/5 PASS) subcommands.
- `tests/e6-checks.bats` — inlined helpers (no machine-specific load); all `python3 ../bin/pithos` → `python3 "$BATS_TEST_DIRNAME/../bin/pithos"` (cwd-independent).
- `test_cli_integration.py` — asserts real CLI flags (dry-run behavior was previously untested).
- `tests/test_artifacts_hygiene.py` — aligned to current hygiene API.
- `demo_report_generator.py` — **NameError-class bug fixed at root**: `report` unbound in the text branch before `return report` (UnboundLocalError, rc=1). Now bound in both branches; json and text both exit 0. (Issue #16-class regression per task directive — fixed at root, not symptom-patched.)

## Final verification (all on fixed tree)

| Suite | Result |
|---|---|
| pytest `test_cli_integration.py test_report_generator.py tests/` | **292 passed, 1 skipped** (rc=0) — `final-pytest.log` |
| `bats tests/e6-checks.bats` (repo root) | **11/11** — `final-e6.log` |
| `bats tests/bats_b4.t` | **13/13** — `final-b4.log` |
| wf bats (b2 14 + e5 11 + h2 11), BIN=repo root | **36/36** — `final-wf.log` |
| `tests/acceptance-check.sh` | **PASS** ("ALL ACCEPTANCE CRITERIA SATISFIED") — `final-accept.log` |
| OPSEC `git grep -lE '/home/[a-z]'` (tracked) | **0 matches** |
| OPSEC on all 10 committed files | **0 matches** |
| Smoke `bin/pithos --help` | rc=0, all subcommands listed incl. new ones |
| Smoke `demo_report_generator.py --format json` | rc=0 — `smoke-demo-json.log` |
| Smoke `demo_report_generator.py --format text` | rc=0, no traceback — `smoke-demo-text2.log` |
| Issue #16 regression | `response` bound before all score_response loads (prior QA gate t_1d83f13b); score_response branch tests green in pytest |

## Invocation notes (for CI)

- wf bats files: run with `BIN=<repo-root>` env (as ci.yml's comment intends) or unset — library.bash then resolves the repo root from the test file location.
- e6/b4: cwd-independent (BATS_TEST_DIRNAME), run from anywhere.
- h2: unchanged from origin; `BIN` = repo root convention.

## Residual (not red, not in fix-reds scope)

- `demo_report_generator.py` always exits 0 even when the demo scenario is FAIL — it *prints* a recommended exit code but doesn't apply it. Pre-existing; no test asserts it. Candidate for a future card if the demo should gate CI.
- Bats 1.11.0 lacks the `pass` helper — future test authors should use `return 0` or real assertions.
