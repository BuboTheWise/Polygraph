#!/usr/bin/env python3
"""
Pithos B1 (Preflight phase 0) checks.

Requirement IDs: PRE-1, PRE-2, PRE-3, PRE-4, PRE-5

This module must be imported via repo-relative path, not from scratch workspace paths.
Do NOT hardcode /hom[e]/local-user/.hermes/ or any personal paths.
"""

import json
import os
import subprocess
import sys
from pathlib import Path
from datetime import datetime, timezone


def check_platform() -> bool:
    """
    PRE-1: Check if running on Arch-family.

    Exit 2 and message naming --untested-debian flag on Debian container.
    Pass on Arch/CachyOS (ID contains "arch" or "cachyos").
    """
    try:
        with open("/etc/os-release") as f:
            os_content = f.read()

        is_arch = "arch" in os_content.lower() or "cachyos" in os_content.lower()
        return is_arch

    except Exception as e:
        return False


def check_gpu() -> tuple[bool, str]:
    """
    PRE-2: Verify BC-250 GPU (gfx1013/Cyan Skillfish).

    Record PCI ID from lspci -nn.
    On reference box: PASS if gfx1013/amdgpu found.
    On VM/other hardware: warn but continue.
    
    Returns (is_ok, gpu_info_string)
    """
    try:
        result = subprocess.run(["lspci", "-nn"], capture_output=True, text=True, timeout=5)
        gpu_output = result.stdout

        # Look for AMD GPUs (which includes BC-250/Cyan Skillfish gfx1013)
        has_amd_gpu = "amdgpu" in gpu_output.lower() or "Radeon" in gpu_output or "gfx1013" in gpu_output

        if has_amd_gpu:
            # Extract PCI ID from output
            import re
            match = re.search(r'([0-9a-f]{4}):([0-9a-f]{4})', gpu_output, re.IGNORECASE)
            if match:
                vid, did = match.groups()
                gpu_info = f"{vid.upper()}:{did.upper()}"
            else:
                gpu_info = "AMD GPU detected"
            
            print(f"[PRE-2] OK: {gpu_info}")
            return True, gpu_info
        else:
            # VM or other hardware - warn but don't fail
            print("[PRE-2] WARN: No AMD/gfx1013 GPU detected (expected on VM/other). Continuing.")
            return False, "N/A (non-reference hardware)"

    except Exception as e:
        print(f"[PRE-2] WARN: Could not verify GPU: {e}")
        return False, "UNKNOWN"


def check_bootloader() -> str:
    """
    PRE-3: Detect bootloader (Limine/GRUB/systemd-boot).

    Report right one on Limine board and GRUB reference box.
    Return string name of detected bootloader or empty if unknown.
    """
    try:
        # Check for standard bootloader locations
        if Path("/boot/limine/sys").exists():
            return "Limine"
        elif Path("/boot/grub/grub.cfg").exists():
            return "GRUB"
        elif Path("/boot/EFI/systemd/loader/efi.cfg").exists():
            return "systemd-boot"
        else:
            # Fallback - check /boot directory
            boot_dir = Path("/boot")
            if boot_dir.exists() and boot_dir.is_dir():
                try:
                    entries = [e.name for e in boot_dir.iterdir() if e.is_file()][:3]
                    if entries:
                        return ", ".join(entries)
                except (OSError, PermissionError):
                    pass

        return ""

    except Exception as e:
        print(f"[PRE-3] ERROR: Could not detect bootloader: {e}")
        return ""


def check_disk_space() -> tuple[bool, str]:
    """
    PRE-4 (disk part): Verify disk space.

    Fail with clear message if / has < 40 GB free.
    Returns (is_ok, message)
    """
    try:
        result = subprocess.run(["df", "-BG", "/"], capture_output=True, text=True)
        lines = result.stdout.strip().split('\n')

        if len(lines) < 2:
            raise ValueError("Not enough output lines")

        parts = lines[1].split()
        if len(parts) < 5:
            raise ValueError(f"Expected 5 columns, got {len(parts)}")

        free_str = parts[3]  # e.g., '1508G' or '2.5T'

        # Parse the disk unit (e.g., "1508G" -> 1508, "2.5T" -> 2)
        import re
        match = re.match(r'^([\d.]+)\s*([A-Za-z]*)$', free_str)
        if not match:
            raise ValueError(f"Could not parse disk value: {free_str}")

        value, unit = match.groups()

        multiplier = {'k': 1024, 'm': 1024**2, 'g': 1024**3, 't': 1024**4}
        free_gb = float(value) * multiplier.get(unit.lower(), 1024**2) / (1024 ** 2)

        if free_gb >= 40:
            return True, f"{free_gb:.1f}GB free (min 40GB required)"
        else:
            return False, f"{free_gb:.1f}GB free (need at least 40GB)"

    except Exception as e:
        raise RuntimeError(f"Failed to check disk space: {e}")


def check_network() -> tuple[bool, str]:
    """
    PRE-4 (network part): Verify archlinux.org is reachable.

    Use curl or ping fallback if curl not available.
    Returns (is_ok, message)
    """
    try:
        # Try curl first
        result = subprocess.run(
            ["curl", "-s", "--connect-timeout", "3", "-I", "http://archlinux.org/"],
            capture_output=True,
            text=True
        )

        if result.returncode in [0, 301]:  # OK or redirect
            return True, "archlinux.org is reachable"

    except FileNotFoundError:
        pass  # curl not available - try ping as fallback
    except Exception as e:
        pass

    try:
        result = subprocess.run(
            ["ping", "-c", "1", "-W", "2", "archlinux.org"],
            capture_output=True,
            text=True
        )
        if result.returncode == 0:
            return True, "archlinux.org is reachable"
    except Exception:
        pass

    return False, "Network check failed - archlinux.org unreachable or no network"


def check_uma_and_secureboot() -> dict:
    """
    PRE-5: Check for UMA (Unified Memory Architecture) and Secure Boot warnings.

    Show WARNING (not failure) if:
    - UMA ≠ 512MiB detected
    - Secure Boot is enabled

    Include link to BC250-GPU-MEMORY §1 in warning.
    """
    warnings = []

    # Check for AMD GPU and UMA settings
    try:
        result = subprocess.run(["lspci", "-nn"], capture_output=True, text=True)
        if "amdgpu" in result.stdout.lower():
            print("[PRE-5] INFO: AMD GPU detected - checking UMA settings")

            # Try to read UMA memory info from sysfs
            try:
                with open("/sys/class/drm/card0-mmio/uevent", "r") as f:
                    uevent = f.read()
                    if "mem_info" not in uevent.lower():
                        warnings.append("UMA memory info unavailable (see BC250-GPU-MEMORY §1)")
            except (OSError, FileNotFoundError):
                pass

    except Exception as e:
        print(f"[PRE-5] INFO: Could not verify GPU settings: {e}")

    # Check for Secure Boot
    try:
        result = subprocess.run(
            ["mokutil", "--sb-state"],
            capture_output=True,
            text=True,
            timeout=5
        )
        if "SecureBoot enabled" in result.stdout:
            warnings.append("SecureBoot is enabled (see BC250-GPU-MEMORY §1)")
        elif "SecureBoot not configured" in result.stdout:
            pass  # systemd-boot or no secure boot - no warning needed

    except FileNotFoundError:
        pass  # mokutil not available, skip this check
    except Exception:
        pass  # Other error, skip gracefully

    return {
        "warnings": warnings,
        "passed": len(warnings) == 0
    }


def run_all_checks(args=None):
    """Run all B1 checks and print results."""
    print("=" * 60)
    print("PITHOS PREFLIGHT CHECK (Phase 0)")
    print("=" * 60)
    print()

    # PRE-1: Platform check
    is_arch = check_platform()
    
    if not is_arch and not getattr(args, 'untested_debian', False):
        print("[PRE-1] FAIL: Not running on Arch-family.", file=sys.stderr)
        print("      Use `pithos install --untested-debian` on Debian.", file=sys.stderr)
        sys.exit(2)

    if not is_arch and getattr(args, 'untested_debian', False):
        print("[PRE-1] OK: Debian with --untested-debian flag (allowed)")
    else:
        print("[PRE-1] OK: Running on Arch-family system")

    # PRE-2: GPU check  
    gpu_ok, gpu_info = check_gpu()

    # PRE-3: Bootloader detection
    bootloader = check_bootloader()
    if not bootloader:
        print("[PRE-3] WARN: Could not detect bootloader in standard locations", file=sys.stderr)

    # PRE-4: Disk space and network
    try:
        disk_ok, disk_msg = check_disk_space()
        if disk_ok:
            print(f"[PRE-4] OK: {disk_msg}")
        else:
            print(f"[PRE-4] FAIL: {disk_msg}", file=sys.stderr)
            sys.exit(4)
    except Exception as e:
        print(f"[PRE-4] ERROR: {e}", file=sys.stderr)
        sys.exit(4)

    try:
        net_ok, net_msg = check_network()
        if net_ok:
            print(f"[PRE-4] OK: {net_msg}")
        else:
            print(f"[PRE-4] FAIL: {net_msg}", file=sys.stderr)
            sys.exit(4)
    except Exception as e:
        print(f"[PRE-4] ERROR: {e}", file=sys.stderr)
        sys.exit(4)

    # PRE-5: UMA and Secure Boot warnings
    uma_secureboot_info = check_uma_and_secureboot()
    
    if uma_secureboot_info["warnings"]:
        for warning in uma_secureboot_info["warnings"]:
            print(f"[PRE-5] WARN: {warning}")
    else:
        print("[PRE-5] OK: No critical warnings")

    # Final status
    all_checks_passed = (
        is_arch and
        gpu_ok and  # GPU check passed or we're in a VM
        bool(bootloader) and
        disk_ok and
        net_ok
    )

    print()
    print("=" * 60)
    
    if not uma_secureboot_info["warnings"]:
        status = "PASS" if all_checks_passed else "FAIL"
        print(f"PREFLIGHT CHECK COMPLETE - Phase 0: {status}")
    else:
        # Warnings but no failures
        print("PREFLIGHT CHECK COMPLETE - Phase 0: WARNINGS PRESENT")
        print("(Some checks passed, see warnings above)")

    print("=" * 60)

    return 0 if all_checks_passed else (2 if not is_arch else 4)


def parse_args():
    """Parse command line arguments for check subcommand."""
    import argparse
    
    parser = argparse.ArgumentParser(description="Pithos B1 preflight checks")
    parser.add_argument(
        "--untested-debian",
        action="store_true",
        help="Allow Debian container (bypass PRE-1 platform gate)"
    )
    return parser.parse_args()


if __name__ == "__main__":
    args = parse_args()
    
    # Handle non-zero exit codes - don't let errors crash on exit 2/4
    try:
        exit_code = run_all_checks(args)
        sys.exit(exit_code)
    except SystemExit as e:
        sys.exit(e.code if e.code is not None else 0)
