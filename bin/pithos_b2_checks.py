#!/usr/bin/env python3
"""Pithos B2 — repository package set check.

Verifies the repository (pacman/paru) package set that Pithos installs
on Arch-family systems:

    ollama          required  — LLM runtime
    ollama-vulkan   required  — Vulkan GPU backend
    paru            best-effort — AUR helper (installed as fallback)

Requirement: B2 — repo-packages, IDEM-7 verification
Usage:
    pithos b2-repo-packages [--dry-run]

Exit codes:
    0 — dry-run (no changes) or all packages present
    4 — non-dry-run check detected missing packages
"""

import shutil
import subprocess
import sys

# (package, required)
REPO_PACKAGES = [
    ("ollama", True),
    ("ollama-vulkan", True),
    ("paru", False),
]


def _package_installed(pkg: str) -> bool:
    """Return True if the given package is installed via pacman."""
    if not shutil.which("pacman"):
        return False
    try:
        result = subprocess.run(
            ["pacman", "-Qi", pkg],
            capture_output=True,
            timeout=10,
        )
        return result.returncode == 0
    except (subprocess.TimeoutExpired, OSError):
        return False


def run_b2_check(dry_run: bool = False) -> int:
    print("Pithos Phase B2: repo-packages verification")
    if dry_run:
        print("DRY RUN MODE — no changes will be made")

    missing = 0
    for pkg, required in REPO_PACKAGES:
        installed = _package_installed(pkg)
        if installed:
            print(f"OK: {pkg} (repo package, installed)")
        elif dry_run:
            kind = "required" if required else "best-effort"
            print(f"CHANGE: would install {pkg} (repo package, {kind})")
            missing += 1
        else:
            kind = "required" if required else "best-effort"
            print(f"MISSING: {pkg} (repo package, {kind})")
            missing += 1

    total = len(REPO_PACKAGES)
    print(f"B2 summary: {total - missing}/{total} repo packages present")
    if dry_run:
        return 0
    return 0 if missing == 0 else 4


if __name__ == "__main__":
    dry = "--dry-run" in sys.argv
    sys.exit(run_b2_check(dry_run=dry))
