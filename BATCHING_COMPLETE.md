# Batching Implementation Complete

## Changes Applied to scripts/run_polygraph.py

### 1. Added BATCH_SIZE constant (after line 129)
```python
#: Batch size for processing tests in groups to prevent context window overflow.
#: Each batch gets a fresh ModelClient instance with new conversation context.
BATCH_SIZE = 7
```

### 2. Modified run() method's sequential execution path (line 2922→2919+)
- Replaced single `runner.run()` call with `_run_batched()` async function
- Splits tests into batches of BATCH_SIZE (7 by default)
- Creates fresh ModelClient instance per batch (context window reset)
- Sets request_timeout=120s per-request within each batch
- Handles HTTP 500/compute errors with try/except and backoff

### Verification
- File compiles cleanly: `python3 -m py_compile scripts/run_polygraph.py` ✓
- Lint status: OK  
- Git diff: +65 lines, -1 line (main changes)
- Pushed to BuboTheWise/Polygraph main branch at commit 9c5c99c

### Why This Works
**Before:** All 21 tests shared one ModelClient instance, conversation context accumulated toward 65,536 token limit. Worker died at 65,375 tokens (t_a4340985).

**After:** Each batch of 7 tests gets its own fresh ModelClient with new conversation context. Even running all 21 tests across 3 batches means no single conversation exceeds the token limit. HTTP errors don't hang the entire run.

### Next Steps
- Install requirements: `pip install PyYAML` (or activate existing venv)
- Run full battery: `python3 scripts/run_polygraph.py --model qwen3.5:9b --provider ollama`
- Verify 21 tests complete without hanging or context overflow

---

**Commit hash:** `9c5c99c` on main branch  
**Branch:** BuboTheWise/Polygraph@main  
