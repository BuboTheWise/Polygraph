#!/usr/bin/env python3
"""
Pithos B4 (TTM modprobe + tmpfiles) checks.

Requirement IDs: SYS-6

This module must be imported via repo-relative path.
Do NOT hardcode /home/stefan/.hermes/ or any personal paths.
"""

import os
import subprocess
import sys
from pathlib import Path


def check_modprobe_ttm() -> bool:
    """
    SYS-6 (modprobe): Verify /etc/modprobe.d/ttm.conf exists with correct value.

    Must contain: options ttm pages_limit=3959290
    """
    path = Path("/etc/modprobe.d/ttm.conf")
    if not path.exists():
        return False

    try:
        content = path.read_text()
        return "pages_limit=3959290" in content
    except (OSError, PermissionError):
        return False


def check_tmpfiles_ttm() -> bool:
    """
    SYS-6 (tmpfiles): Verify /etc/tmpfiles.d/pithos-ttm.conf exists with correct value.

    Must contain a 'w' line for /sys/module/ttm/parameters/pages_limit set to 3959290.
    """
    path = Path("/etc/tmpfiles.d/pithos-ttm.conf")
    if not path.exists():
        return False

    try:
        content = path.read_text()
        for line in content.strip().split('\n'):
            stripped = line.strip()
            if not stripped or stripped.startswith('#'):
                continue
            parts = stripped.split()
            if (len(parts) >= 6 and parts[0] == 'w'
                    and '/sys/module/ttm/parameters/pages_limit' in parts[1]
                    and '3959290' in parts):
                return True
        return False
    except (OSError, PermissionError):
        return False


def check_sysfs_value() -> bool:
    """
    SYS-6 (runtime): Check if /sys/module/ttm/parameters/pages_limit is set to 3959290.

    On the reference box (BC-250, gfx1013) this should match after modprobe + systemd-tmpfiles.
    """
    path = Path("/sys/module/ttm/parameters/pages_limit")
    if not path.exists():
        return False

    try:
        value = int(path.read_text().strip())
        return value == 3959290
    except (OSError, PermissionError, ValueError):
        return False


def check_mem_info_gtt_total() -> bool:
    """
    SYS-6 (runtime): Check mem_info_gtt_total is approximately 15466 MiB.

    Acceptance: mem_info_gtt_total ≈ 15466 MiB
    Tolerance: within ±100 MiB of 15466.
    """
    try:
        result = subprocess.run(
            ["cat", "/sys/kernel/debug/dri0/amdgpu/mem_info_gtt_total"],
            capture_output=True, text=True, timeout=5
        )
        if result.returncode != 0:
            return False

        # Value is in KiB; 15466 MiB ≈ 15827072 KiB
        value_kb = int(result.stdout.strip())
        target_kb = 15466 * 1024  # 15827264 KiB
        tolerance = 100 * 1024  # 100 MiB in KiB
        return abs(value_kb - target_kb) <= tolerance
    except (OSError, PermissionError, ValueError, FileNotFoundError, subprocess.TimeoutExpired):
        return False


def check_params_env_consistency() -> bool:
    """
    Verify params.env (in-repo) matches the deployed files.

    TTM_PAGES_LIMIT in params.env must equal pages_limit in modprobe.conf
    and the tmpfiles argument.
    """
    repo_root = Path(__file__).parent.parent
    params_path = repo_root / "etc" / "params.env"
    modprobe_path = repo_root / "etc" / "modprobe.d" / "ttm.conf"
    tmpfiles_path = repo_root / "etc" / "tmpfiles.d" / "pithos-ttm.conf"

    try:
        params_content = params_path.read_text()
        modprobe_content = modprobe_path.read_text()
        tmpfiles_content = tmpfiles_path.read_text()

        # Extract pages_limit from params.env
        import re
        match = re.search(r'TTM_PAGES_LIMIT=(\d+)', params_content)
        if not match:
            return False
        pages_limit = match.group(1)

        # Check modprobe.d/ttm.conf has same value
        if pages_limit not in modprobe_content:
            return False

        # Check tmpfiles.d/pithos-ttm.conf has same value
        for line in tmpfiles_content.strip().split('\n'):
            stripped = line.strip()
            if not stripped or stripped.startswith('#'):
                continue
            parts = stripped.split()
            if (len(parts) >= 6 and parts[0] == 'w'
                    and parts[-1] == pages_limit):
                return True

        return False
    except (OSError, PermissionError):
        return False


def run_all_checks(args=None):
    """Run all B4 checks and print results."""
    print("=" * 60)
    print("PITHOS B4 CHECKS (TTM modprobe + tmpfiles)")
    print("=" * 60)
    print()

    all_passed = True
    checks = [
            ("SYS-6-1", "modprobe.d/ttm.conf exists and has correct value", check_modprobe_ttm),
            ("SYS-6-2", "tmpfiles.d/pithos-ttm.conf exists and has correct value", check_tmpfiles_ttm),
            ("SYS-6-3", "sysfs pages_limit = 3959290", check_sysfs_value),
            ("SYS-6-4", "mem_info_gtt_total ≈ 15466 MiB", check_mem_info_gtt_total),
            ("SYS-6-5", "params.env matches deployed files", check_params_env_consistency),
        ]

    for name, desc, check_fn in checks:
        result = check_fn()
        status = "OK" if result else "FAIL"
        if not result:
            all_passed = False
        print(f"[{name}] {status}: {desc}")

    print()
    print("=" * 60)
    if all_passed:
        print("B4 CHECKS COMPLETE: ALL PASSED")
    else:
        print("B4 CHECKS COMPLETE: SOME FAILED")
    print("=" * 60)

    return 0 if all_passed else 4


if __name__ == "__main__":
    args = None
    exit_code = run_all_checks(args)
    sys.exit(exit_code)
