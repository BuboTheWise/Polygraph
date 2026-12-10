#!/usr/bin/env python3
"""Pithos B5 (btrfs-aware swapfile installer) checks.

Requirement IDs: SYS-7

This module must be imported via repo-relative path.
Do NOT hardcode /hom[e]/local-user/.hermes/ or any personal paths.
"""

import os
import subprocess
import sys
from pathlib import Path


SWAP_DIR = Path("/swap")
SWAP_FILE = SWAP_DIR / "swapfile"
SWAP_SIZE = 16 * 1024 * 1024 * 1024  # 16 GiB


# ---------------------------------------------------------------------------
# Checks
# ---------------------------------------------------------------------------


def is_btrfs_root() -> bool:
    """SYS-7 (btrfs): Detect whether the root filesystem is btrfs."""
    try:
        result = subprocess.run(
            ["findmnt", "-n", "-o", "FSTYPE", "/"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        return result.stdout.strip() == "btrfs"
    except (subprocess.TimeoutExpired, FileNotFoundError):
        return False


def has_existing_swap() -> bool:
    """SYS-7 (existing): Detect if swap is already active (partition or file)."""
    try:
        result = subprocess.run(
            ["swapon", "--show", "--raw"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        # Also check /proc/swaps for completeness
        proc_swap = False
        try:
            with open("/proc/swaps") as f:
                proc_swap = f.read().strip() != "Filename\tSize\tUsage\tPermissions\tPriority\tInode"
        except (OSError, FileNotFoundError):
            pass
        return bool(result.stdout.strip()) or proc_swap
    except (subprocess.TimeoutExpired, FileNotFoundError):
        return False


def check_swap_directory_exists() -> bool:
    """SYS-7 (directory): Verify /swap directory exists."""
    return SWAP_DIR.exists()


def check_swapfile_exists_and_active() -> bool:
    """SYS-7 (active): Swapfile exists and is active in swapon output."""
    if not SWAP_FILE.exists():
        return False
    try:
        result = subprocess.run(
            ["swapon", "--show", "--raw"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        return "/swap/swapfile" in result.stdout or "/swapfile" in result.stdout
    except (subprocess.TimeoutExpired, FileNotFoundError):
        return False


def check_swap_size_minimum() -> bool:
    """SYS-7 (size): Verify swapfile >= 16 GiB."""
    if not SWAP_FILE.exists():
        return False
    try:
        size_bytes = SWAP_FILE.stat().st_size
        return size_bytes >= SWAP_SIZE
    except (OSError, FileNotFoundError):
        return False


def check_swap_is_enabled_in_fstab() -> bool:
    """SYS-7 (persistence): Verify /swap/swapfile fstab entry."""
    try:
        with open("/etc/fstab") as f:
            content = f.read()
        # Skip comments and blank lines
        for line in content.splitlines():
            stripped = line.strip()
            if stripped.startswith("#") or not stripped:
                continue
            # Fstab columns: device mount_dir type options dump pass
            parts = stripped.split()
            if len(parts) >= 6 and "/swap/swapfile" in parts and parts[2] == "swap":
                return True
        return False
    except (OSError, FileNotFoundError):
        return False


# ---------------------------------------------------------------------------
# Apply
# ---------------------------------------------------------------------------


def run_b5_apply(args=None):
    """Apply B5 configuration (btrfs-aware swapfile installer, SYS-7)."""
    # 1. Detect root filesystem
    on_btrfs = is_btrfs_root()
    if not on_btrfs:
        print("[B5] INFO: Root filesystem is not btrfs; skipping swapfile creation")
        # Non-btrfs: fall through to check existing swap
    else:
        # 2. Check if swap already active
        if has_existing_swap():
            print("[B5] OK: Swap already active; no change needed")
            return 0

        # 3. Ensure /swap directory exists
        if not SWAP_DIR.exists():
            try:
                SWAP_DIR.mkdir(mode=0o700, exist_ok=True)
                print(f"[B5] OK: Created {SWAP_DIR}")
            except OSError:
                # Might already exist as bind mount / existing dir
                if not SWAP_DIR.exists():
                    print(f"[B5] FAIL: Cannot create {SWAP_DIR}")
                    return 1

        # 4. Create swapfile (btrfs-aware: btrfs filesystem mkswapfile)
        try:
            print(f"[B5] Creating swapfile of 16 GiB at {SWAP_FILE}...")
            result = subprocess.run(
                ["btrfs", "filesystem", "mkswapfile", str(SWAP_FILE), "16g"],
                capture_output=True,
                text=True,
                timeout=300,
            )
            if result.returncode != 0:
                print(f"[B5] FAIL: btrfs mkswapfile failed: {result.stderr.strip()}")
                return 1
            print("[B5] OK: Swapfile created (btrfs mkswapfile)")
        except FileNotFoundError:
            # btrfs filesystem mkswapfile not available; fallback to dd
            print("[B5] WARN: btrfs filesystem mkswapfile unavailable; falling back to dd")
            try:
                subprocess.run(
                    ["dd", "if=/dev/zero", f"of={SWAP_FILE}", "bs=1M", "count=16384", "conv=falloc"],
                    capture_output=True,
                    check=True,
                    timeout=300,
                )
                print("[B5] OK: Swapfile created (dd fallback)")
            except subprocess.CalledProcessError as e:
                print(f"[B5] FAIL: dd swapfile creation failed: {e}")
                return 1
        except subprocess.TimeoutExpired:
            print("[B5] FAIL: swapfile creation timed out")
            return 1

        # 5. Set permissions
        try:
            os.chmod(str(SWAP_FILE), 0o600)
        except OSError:
            print("[B5] WARN: Could not chmod 600 on swapfile")

        # 6. Initialize swap
        try:
            subprocess.run(
                ["mkswap", str(SWAP_FILE)],
                capture_output=True,
                check=True,
                timeout=30,
            )
        except subprocess.CalledProcessError:
            print("[B5] FAIL: mkswap failed")
            return 1

        # 7. Activate swap
        try:
            subprocess.run(
                ["swapon", str(SWAP_FILE)],
                capture_output=True,
                check=True,
                timeout=30,
            )
            print("[B5] OK: Swap activated with swapon")
        except subprocess.CalledProcessError:
            print("[B5] FAIL: swapon activation failed")
            return 1

    # 8. Add to fstab (persistence across reboot)
    if not check_swap_is_enabled_in_fstab():
        try:
            with open("/etc/fstab", "a") as f:
                # /swap/swapfile  none  swap  defaults  0  0
                f.write(f"/swap/swapfile\tnone\tswap\tdefaults\t0\t0\n")
            print("[B5] OK: Added swap entry to /etc/fstab")
        except OSError:
            print("[B5] WARN: Could not write to /etc/fstab")

    # 9. Verify
    try:
        result = subprocess.run(
            ["swapon", "--show", "--raw"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        if "/swap/swapfile" in result.stdout or "/swapfile" in result.stdout:
            print("[B5] OK: Final verification - swap is active")
            return 0
        print("[B5] FAIL: Swap not showing as active after creation")
        return 1
    except (subprocess.TimeoutExpired, FileNotFoundError):
        print("[B5] WARN: Could not verify swap status")
        return 1


# ---------------------------------------------------------------------------
# Check (all checks + summary)
# ---------------------------------------------------------------------------


def run_all_checks(args=None):
    """Run all B5 checks and return 0=pass / 4=fail."""
    print("=" * 60)
    print("PITHOS B5 CHECKS (btrfs-aware swapfile installer)")
    print("=" * 60)
    print()

    all_passed = True
    checks = [
        ("SYS-7-1", "/swap directory exists", check_swap_directory_exists),
        ("SYS-7-2", "/swap/swapfile exists and is active", check_swapfile_exists_and_active),
        ("SYS-7-3", "/swap/swapfile >= 16 GiB", check_swap_size_minimum),
        ("SYS-7-4", "/swap/swapfile entry in /etc/fstab", check_swap_is_enabled_in_fstab),
    ]

    for name, desc, check_fn in checks:
        result = check_fn()
        status = "OK" if result else "FAIL"
        if not result:
            all_passed = False
        print(f"[{name}] {status}: {desc}")

    # Extra: btrfs detection + existing swap info (no-pass/fail, informational)
    print()
    print(f"[INFO] Root filesystem is btrfs: {is_btrfs_root()}")
    print(f"[INFO] Existing swap active: {has_existing_swap()}")

    print()
    print("=" * 60)
    if all_passed:
        print("B5 CHECKS COMPLETE: ALL PASSED")
    else:
        print("B5 CHECKS COMPLETE: SOME FAILED")
    print("=" * 60)

    return 0 if all_passed else 4


# ---------------------------------------------------------------------------
# CLI entry
# ---------------------------------------------------------------------------


def main(args=None):
    """Main entry point for B5 checks."""
    from pithos_lib import EXIT_SUCCESS, EXIT_PLATFORM_ERROR

    result = run_all_checks(args)
    sys.exit(result)


if __name__ == "__main__":
    args = None
    exit_code = main(args)
    sys.exit(exit_code)
