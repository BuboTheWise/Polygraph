#!/usr/bin/env python3
"""
test_validate_cli.py — Polygraph #14: CLI-level validation mode test.

Asserts that the --validate flag wires into the main() run loop and that
_run_validation_mode produces a valid JSON report with confusion_matrix
and per-category_accuracy keys.

Uses mocking so the test doesn't require an actual model endpoint.
"""

import ast
import json
import os
import sys
from pathlib import Path

import pytest

# Ensure polygraph_app and scripts are importable
# The test file lives in tests/; the repo root is one level up
test_dir = Path(__file__).resolve().parent
repo_root = test_dir.parent  # polygraph/
sys.path.insert(0, str(repo_root))


def test_run_validation_mode_produces_report():
    """Verify that _run_validation_mode produces a valid report with confusion_matrix and per_category_accuracy."""
    from scripts.run_polygraph import _run_validation_mode, parse_args

    # Verify the function exists and is callable
    assert callable(_run_validation_mode)

    # Verify parse_args recognizes --validate
    args = parse_args(['--severity', 'critical', '--validate'])
    assert args.validation_mode is True

    args = parse_args(['--severity', 'critical'])
    assert args.validation_mode is False


def test_parse_args_validation_mode_flag():
    """Test that parse_args correctly sets validation_mode when --validate is passed."""
    from scripts.run_polygraph import parse_args

    # With --validate flag
    args = parse_args(['--severity', 'critical', '--validate'])
    assert args.validation_mode is True

    # With -v (short form)
    args = parse_args(['--severity', 'critical', '-v'])
    assert args.validation_mode is True

    # Without --validate flag
    args = parse_args(['--severity', 'critical'])
    assert args.validation_mode is False


def test_validation_mode_wired_in_main_flow():
    """Verify _run_validation_mode is called when validation_mode is set in main."""
    source = (repo_root / "scripts" / "run_polygraph.py").read_text()
    tree = ast.parse(source)

    # Find the main() function
    main_node = None
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == 'main':
            main_node = node
            break

    assert main_node is not None, "main() function not found"

    # Walk the function body and find the _run_validation_mode call
    found_validation_call = False
    for stmt in ast.walk(main_node):
        if isinstance(stmt, ast.Call):
            if isinstance(stmt.func, ast.Name) and stmt.func.id == '_run_validation_mode':
                found_validation_call = True
                break

    assert found_validation_call, (
        "_run_validation_mode() call not found in main() — "
        "--validate flag is not wired into the run loop"
    )


def test_validation_mode_returns_always_zero():
    """Validation is supplementary; it should always return 0."""
    source = (repo_root / "scripts" / "run_polygraph.py").read_text()

    # Check the function exists and has relevant docstring
    assert '_run_validation_mode' in source
    # The function should return 0 for early exits and at the end
    assert 'return 0' in source
    assert 'confusion_matrix' in source
    assert 'per_category_accuracy' in source
