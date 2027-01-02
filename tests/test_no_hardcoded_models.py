"""Regression: runtime paths must not hardcode a model name or inference host."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
CHECKER = REPO / "scripts" / "check_no_hardcoded_models.py"


def test_runtime_paths_have_no_hardcoded_model_or_host():
    result = subprocess.run(
        [sys.executable, str(CHECKER)],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr or result.stdout
