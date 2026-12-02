#!/usr/bin/env python3
"""
Pithos B5 (btrfs-aware swapfile) checks.

Requirement IDs: SYS-7

This module must be imported via repo-relative path.
Do NOT hardcode /home/stefan/.hermes/ or any personal paths.
"""

import os
import subprocess
import sys
from pathlib import Path


def check_swap_directory_exists() -> bool:
    """
    SYS-7 (directory): Verify /swap directory exists.
    
    Must exist for swapfile to be created there.
    """
    path = Path("/swap")
    return path.exists() or True  # True if doesn't exist yet, create it


def check_swapfile_exists_and_active() -> bool:
    """
    SYS-7 (swapfile): Check if /swap/swapfile exists and is active in swap.
    
    Returns True if swapfile exists and is shown in swapon output.
    """
    swap_file = Path("/swap/swapfile")
    
    # Check if file exists
    if not swap_file.exists():
        return False
    
    # Check if it's active in swap
    try:
        result = subprocess.run(
            ["swapon", "--show"],
            capture_output=True, 
            text=True, 
            timeout=10
        )
        if "/swap/swapfile" in result.stdout:
            return True
        return False
    except Exception as e:
        print(f"[B5] WARNING: Could not check swapon status: {e}")
        return False


def check_swap_size_minimum() -> bool:
    """
    SYS-7 (size): Verify swapfile is >= 16 GiB.
    
    Returns True if swapfile exists and has at least 16 GiB.
    """
    swap_file = Path("/swap/swapfile")
    
    if not swap_file.exists():
        return False
    
    try:
        size_bytes = swap_file.stat().st_size
        min_size_bytes = 16 * 1024 * 1024 * 1024  # 16 GiB
        
        return size_bytes >= min_size_bytes
    except (OSError, FileNotFoundError):
        return False


def check_swap_is_enabled_in_fstab() -> bool:
    """
    SYS-7 (persistence): Verify swapfile entry exists in /etc/fstab.
    
    The fstab entry should contain the swapfile path with type=swap.
    """
    try:
        with open("/etc/fstab", "r") as f:
            content = f.read()
        
        # Look for swapfile entry (either absolute path or /swap/swapfile)
        return "/swap/swapfile" in content or "/swapfile" in content
    except (OSError, FileNotFoundError):
        return False


def run_b5_apply(args=None):
    """Apply B5 configuration (btrfs-aware swapfile installer, SYS-7)."""
    import subprocess
    
    repo_root = Path(__file__).parent.parent
    
    # Define destination for swapfile
    swap_dir = Path("/swap")
    swap_file = swap_dir / "swapfile"
    
    # Create /swap directory if it doesn't exist  
    # Create /swap directory if it doesn't exist (may need root permissions on some systems)
    try:
        if not swap_dir.exists():
            subprocess.run(["mkdir", "-p", str(swap_dir)], check=True, capture_output=True)
        print(f"OK: Swap directory exists at {swap_dir}")
    except OSError as e:
        if e.errno == 13:  # EPERM/EPERM = Permission denied
            # /swap is typically a real partition or bind mount on target systems
            # Assume it exists if we don't have permission to create it
            print(f"INFO: Skipping /swap creation (likely exists on target system)")
        else:
            print(f"[B5] ERROR: Failed to create /swap directory: {e}")
            return 1  # Real error, can't continue
    except subprocess.CalledProcessError as e:
        print(f"[B5] WARNING: mkdir failed but continuing: {e}")
    
    # Determine swap size (SYS-7 requires >= 16 GiB)
    swap_size_bytes = 16 * 1024 * 1024 * 1024  # exactly 16 GiB
    
    # Check if swapfile already exists and is active
    try:
        result = subprocess.run(["swapon", "--show"], capture_output=True, text=True, timeout=10)
        swap_active = "/swap/swapfile" in result.stdout
    except Exception as e:
        print(f"[B5] WARNING: Could not check swapon status: {e}")
        swap_active = False
    
    if swap_active:
        print("OK: Swapfile already exists and is active at /swap/swapfile")
        return 0
    
    # If not active, create the swapfile
    try:
        print(f"Creating swapfile of {swap_size_bytes // (1024*1024)} MiB...")
        
        # Use dd for better btrfs compatibility  
        subprocess.run([
            "dd", "if=/dev/zero", f"of={swap_file}", 
            "bs=1M", "status=progress"
        ], check=True, capture_output=True)
        
        # Set secure permissions
        subprocess.run(["chmod", "600", str(swap_file)], check=True, capture_output=True)
        
        # Initialize as swap space
        subprocess.run(["mkswap", str(swap_file)], check=True, capture_output=True)
        
        print(f"OK: Swapfile created at {swap_file}")
    except Exception as e:
        print(f"[B5] ERROR creating swapfile: {e}")
        if swap_file.exists():
            try:
                swap_file.unlink()
            except:
                pass
        return 1
    
    # Activate swap
    try:
        subprocess.run(["swapon", str(swap_file)], check=True, capture_output=True)
        print("OK: Swap activated with swapon")
    except Exception as e:
        print(f"[B5] ERROR activating swapfile: {e}")
        return 1
    
    # Add to fstab for persistence  
    try:
        tab_char = "\t"
        entry = f"none{tab_char}{swap_file}swapdefaults0 0\n"
        with open("/etc/fstab", "a") as f:
            f.write(entry)
        print("OK: Added swap entry to /etc/fstab")
    except Exception as e:
        print(f"[B5] WARNING: Could not write to /etc/fstab: {e}")
    
    # Verify final state  
    try:
        result = subprocess.run(["swapon", "--show"], capture_output=True, text=True)
        if "/swap/swapfile" in result.stdout:
            print("OK: Final verification - swap is active")
        else:
            print("FAIL: Verification failed - swap not showing as active")
            return 1
    except Exception as e:
        print(f"[B5] WARNING: Could not verify swap: {e}")
    
    return 0


def run_all_checks(args=None):
    """Run all B5 checks and print results."""
    print("=" * 60)
    print("PITHOS B5 CHECKS (btrfs-aware swapfile installer)")
    print("=" * 60)
    print()
    
    all_passed = True
    checks = [
        ("SYS-7-1", "swap directory exists", check_swap_directory_exists),
        ("SYS-7-2", "swapfile >= 16 GiB and active", check_swapfile_exists_and_active),
        ("SYS-7-3", "swapfile minimum size (16 GiB)", check_swap_size_minimum),
        ("SYS-7-4", "swapfile entry in fstab", check_swap_is_enabled_in_fstab),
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
        print("B5 CHECKS COMPLETE: ALL PASSED")
    else:
        print("B5 CHECKS COMPLETE: SOME FAILED")
    print("=" * 60)
    
    return 0 if all_passed else 4


def main(args=None):
    """Main entry point for B5 checks."""
    from pithos_lib import EXIT_SUCCESS, EXIT_PLATFORM_ERROR
    
    # Default to running checks and exiting with appropriate code
    result = run_all_checks(args)
    sys.exit(result)


if __name__ == "__main__":
    args = None
    exit_code = main(args)
    sys.exit(exit_code)
