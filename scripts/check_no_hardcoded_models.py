#!/usr/bin/env python3
"""Fail if runtime Polygraph code or defaults hardcode a model name or host.

Tests, historical ledgers, recorded artifacts, and the separate scorecard
candidate queue are out of scope. The battery runtime must stay model-agnostic.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

RUNTIME_GLOBS = (
    "scripts/*.py",
    "polygraph_app/**/*.py",
    "config/**/*.yaml",
    "config/**/*.yml",
    "prompts/**/*",
    "README.md",
    "SKILL.md",
    "docs/RUNBOOK.md",
    "docs/config-schema-v1.md",
    "docs/specs/model-identity.md",
    "docs/spechistory.md",
)

# Family prefixes that must not appear as chosen/default model ids.
MODEL_RE = re.compile(
    r"\b(?:qwen[\w.:-]*|llama[\w.:-]*|mistral[\w.:-]*|mixtral[\w.:-]*|"
    r"gemma[\w.:-]*|deepseek[\w.:-]*|phi-?\d[\w.:-]*)\b",
    re.IGNORECASE,
)

# Hardcoded local inference hosts / ports used as defaults.
HOST_RE = re.compile(
    r"(?:localhost|127\.0\.0\.1):11434|DEFAULT_BASE_URL",
    re.IGNORECASE,
)

KEEP_ALIVE_RE = re.compile(r"keep_alive", re.IGNORECASE)
GENERATE_RE = re.compile(r"/api/generate")

SKIP_NAMES = {
    "check_no_hardcoded_models.py",
}


def iter_runtime_files() -> list[Path]:
    files: list[Path] = []
    for pattern in RUNTIME_GLOBS:
        files.extend(REPO_ROOT.glob(pattern))
    unique = []
    seen = set()
    for path in files:
        if not path.is_file():
            continue
        if path.name in SKIP_NAMES:
            continue
        resolved = path.resolve()
        if resolved in seen:
            continue
        seen.add(resolved)
        unique.append(path)
    return sorted(unique)


def scan_file(path: Path) -> list[str]:
    findings: list[str] = []
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return findings
    rel = path.relative_to(REPO_ROOT).as_posix()
    for lineno, line in enumerate(text.splitlines(), 1):
        if MODEL_RE.search(line):
            findings.append(f"{rel}:{lineno}: hardcoded model literal: {line.strip()}")
        if HOST_RE.search(line):
            findings.append(f"{rel}:{lineno}: hardcoded inference host/default: {line.strip()}")
        if path.suffix == ".py":
            if KEEP_ALIVE_RE.search(line):
                findings.append(f"{rel}:{lineno}: keep_alive is forbidden in runtime: {line.strip()}")
            if GENERATE_RE.search(line):
                findings.append(f"{rel}:{lineno}: /api/generate is forbidden in runtime: {line.strip()}")
    return findings


def main() -> int:
    findings: list[str] = []
    for path in iter_runtime_files():
        findings.extend(scan_file(path))
    if findings:
        print("Hardcoded model/host references found in runtime paths:", file=sys.stderr)
        for item in findings:
            print(f"  {item}", file=sys.stderr)
        return 1
    print("No hardcoded model names or inference hosts in runtime paths.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
