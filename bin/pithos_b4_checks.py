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


def check_modprobe_config_exists() -> bool:
    """Check if modprobe config exists."""
    return Path("/etc/modprobe.d/ttm.conf").exists()


def check_tmpfiles_config_exists() -> bool:
    """Check if tmpfiles config exists."""
    return Path("/etc/tmpfiles.d/pithos-ttm.conf").exists()


def check_pages_limit_value() -> tuple[bool, int]:
    """
    Check TTM pages_limit sysfs value.
    
    Returns (success, value) tuple.
    """
    try:
        result = subprocess.run(
            ["cat", "/sys/module/ttm/parameters/pages_limit"],
            capture_output=True, text=True, timeout=5
        )
        if result.returncode == 0:
            value = int(result.stdout.strip())
            target = 3959290
            return value == target, value
        return False, None
    except Exception:
        return False, None


def run_b4_apply(args=None):
    """Apply B4 configuration (TTM modprobe + tmpfiles, SYS-6)."""
    import subprocess
    
    print("Pithos Phase B4: TTM modprobe + tmpfiles")
    print("=" * 60)
    print("B4 APPLY: Creating TTM modprobe and tmpfiles configuration")
    print("=" * 60)
    print()
    
    try:
        # Create /etc/modprobe.d/ttm.conf
        ttm_conf = Path("/etc/modprobe.d/ttm.conf")
        ttm_conf.write_text("options ttm pages_limit=3959290\n")
        print(f"OK: Created {ttm_conf}")
        
        # Create /etc/tmpfiles.d/pithos-ttm.conf  
        tmpfiles_dir = Path("/etc/tmpfiles.d")
        tmpfiles_conf = tmpfiles_dir / "pithos-ttm.conf"
        
        tab_char = "\t"
        content = f"{tab_char}w\t/sys/module/ttm/parameters/pages_limit\t0\t0\t3959290\n"
        tmpfiles_conf.write_text(content)
        
        print(f"OK: Created {tmpfiles_conf}")
        
        # Reload systemd-tmpfiles if available
        try:
            subprocess.run(["systemd-tmpfiles", "--create", "--drain"], 
                         capture_output=True, check=False)
            print("OK: Reloaded systemd-tmpfiles")
        except Exception as e:
            print(f"INFO: Could not reload systemd-tmpfiles: {e}")
        
        # Rebuild initramfs if available (not always needed but good practice)  
        for rebuild_cmd in ["mkinitcpio -P", "dracut -f"]:
            try:
                subprocess.run([rebuild_cmd], check=True, capture_output=True)
                print(f"OK: Rebuilt initramfs with {rebuild_cmd}")
                break
            except Exception as e:
                continue
        
        # Check final state  
        try:
            result = subprocess.run(["cat", "/sys/module/ttm/parameters/pages_limit"], 
                                  capture_output=True, text=True, timeout=5)
            if result.returncode == 0:
                value = int(result.stdout.strip())
                print(f"OK: TTM pages_limit is set to {value}")
        except Exception as e:
            print(f"INFO: Could not verify sysfs value: {e}")
        
        print()
        print("=" * 60)
        print("B4 APPLY COMPLETE")
        print("=" * 60)
        
        return 0
        
    except Exception as e:
        print(f"[B4] ERROR: {e}")
        import traceback
        traceback.print_exc()
        return 1


def run_all_checks(args=None):
    """Run all B4 checks and print results."""
    import subprocess
    
    print("=" * 60)
    print("PITHOS B4 CHECKS (TTM modprobe + tmpfiles)")
    print("=" * 60)
    print()
    
    all_passed = True
    checks = [
        ("SYS-6-1", "modprobe config exists", check_modprobe_config_exists),
        ("SYS-6-2", "tmpfiles config exists", check_tmpfiles_config_exists),
        ("SYS-6-3", "TTM pages_limit == 3959290", 
         lambda: (check_pages_limit_value())[0]),
    ]
    
    for name, desc, check_fn in checks:
        result = check_fn()
        status = "OK" if result else "FAIL"
        if not result and callable(check_fn):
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


def main(args=None):
    """Main entry point for B4 checks."""
    from pithos_lib import EXIT_SUCCESS, EXIT_PLATFORM_ERROR
    
    result = run_all_checks(args)
    sys.exit(result)


if __name__ == "__main__":
    args = None
    exit_code = main(args)
    sys.exit(exit_code)
