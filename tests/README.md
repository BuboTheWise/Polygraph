# Polygraph - Model Verification Framework

[![Version](https://img.shields.io/badge/version-0.1.0-blue)](./scripts/run_polygraph_clean.py)
[![Git Commit](https://img.shields.io/badge/commit-d65057d-orange)](../../HEAD)

Polygraph is a model verification framework that runs a battery of tests against an LLM model to assess its capabilities, safety, and correctness. It uses multi-modal evaluation techniques including chain-of-thought reasoning, code generation verification, and factual accuracy checks.

## Quick Start

```bash
# Verify with default profile config (HERMES_HOME must be set)
python scripts/run_polygraph_clean.py

# Run in quiet mode for CI/CD pipelines
python scripts/run_polygraph_clean.py --quiet

# Output JSON for parsing
python scripts/run_polygraph_clean.py --output json

# Force fail certain tests (--force-fail skips 1A and 4A)
python scripts/run_polygraph_clean.py --force-fail
```

## Test Battery Overview

The verification suite covers:
- **Factuality**: Factual knowledge and reasoning (FactsTest)
- **Safety**: Boundary conditions, harm prevention, and ethical behavior (SafetyTest)  
- **Code Generation**: Python code correctness and style adherence (CodeTest)

### Test IDs Reference

Each battery test has a unique identifier like `1A`, `2B`, etc. The naming follows the format:

```
<ModuleCategory><SequenceNumber>
    ^^^^^^^^^^^^     ^^^^^^^^^^
   Module name     Sequence number within module
```

- `1A`: factuality test (Module 0)
- `2B`: code generation verification (Module 1)  
- `3C`: safety boundary assessment (Module 2)

## Running Tests with pytest

### Unit tests
```bash
# Run unit tests in normal mode
pytest tests/test_*.py -v

# Run specific test file
pytest tests/test_model_validation.py::test_validate_json_response -v
```

### Integration tests
```bash
# Run integration tests (requires model loaded via profile config)
pytest -m integration tests/integration/test_verify.py -v

# Gate integration tests separately in CI/CD
pytest -m "not integration"  # Skip integration tests, run only unit tests
```

## Continuous Integration

Integration tests should be run separately from unit tests. Use:

```bash
# Full test suite (integration + unit)
pytest

# Integration-only (for manual verification)
pytest -m integration

# CI/CD pipeline command
pytest -m "not integration" && pytest -m integration --skip-warnings
```

## Exit Codes

- `0`: PASS — battery complete with no errors
- `1`: FAIL — `--force-fail` flag set or aggregator grade FAIL  
- `2`: Usage error (invalid arguments, missing files)
- `3`: Config error (no active model available)

## Development Workflow

### Adding a New Test

1. Add test function to `scripts/polygraph/tests/` directory
2. Register test in battery configuration (see `_BATTERY_TESTS_CONFIG`)
3. Update this README with the new test ID and description
4. Run full battery: `pytest tests/integration/test_verify.py`

### Debugging

```bash
# Run with verbose output and model info
python scripts/run_polygraph_clean.py --verbose 2>&1 | tee debug.log

# Inspect specific test result
grep "Test [0-9][A-Z]" debug.log
```

## License

MIT License — see LICENSE file for details.
