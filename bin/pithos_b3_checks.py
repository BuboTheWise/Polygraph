#!/usr/bin/env python3
"""
Pithos B3 — Kernel parameter editor (Limine/GRUB/systemd-boot)

Requirement IDs: SYS-2, SYS-3, SYS-4, SYS-5
Objective: Edit kernel parameters from params.env into bootloader configs.

Acceptance criteria:
- SYS-2: /proc/cmdline contains exactly one of each token after reboot
- SYS-3: Limine board - old values replaced, other tokens preserved, survives kernel update  
- SYS-4: GRUB reference box - same as SYS-3
- SYS-5: Unit test only (fixture file), no hardware AC

The editor reads /etc/params.env and applies parameters to:
- Limine: /boot/limine/cmdline.txt or equivalent + per-kernel override
- GRUB: /etc/default/grub (GRUB_CMDLINE_LINUX_DEFAULT) + grub-mkconfig
- systemd-boot: /boot/loader/entries/*.conf
"""

import os
import re
import json
import subprocess
import sys
from pathlib import Path


def parse_params_env() -> dict:
    """Parse /etc/params.env into a dict of parameter names to values."""
    params = {}
    env_path = Path("/etc/params.env")
    
    if not env_path.exists():
        print(f"[B3-INIT] WARN: {env_path} does not exist, using defaults")
        # Defaults per task spec
        params["TTM_PAGES_LIMIT"] = "3959290"
        params["TTM_PAGE_POOL_SIZE"] = "3959290"  
        params["AMDGPU_GTT_SIZE"] = "15466"
    else:
        with open(env_path) as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                # Parse KEY=value format
                match = re.match(r'^([A-Za-z_][A-Za-z0-9_]*)=(.*)$', line)
                if match:
                    key, value = match.groups()
                    params[key.strip()] = value.strip()
    
    print(f"[B3-INIT] Parsed {len(params)} parameters from {env_path}")
    return params


def detect_bootloader() -> str:
    """Detect bootloader (Limine/GRUB/systemd-boot)."""
    if Path("/boot/limine/sys").exists():
        return "limine"
    elif Path("/boot/grub/grub.cfg").exists():
        return "grub"
    elif Path("/boot/EFI/systemd/loader/efi.cfg").exists():
        return "systemd-boot"
    else:
        # Check /boot for bootloader indicators (handle permission errors)
        boot_dir = Path("/boot")
        if boot_dir.exists() and boot_dir.is_dir():
            try:
                entries = [e.name for e in boot_dir.iterdir() if e.is_file()][:3]
                if "efi" in str(entries) or "loader" in str(entries):
                    return "systemd-boot"
            except (PermissionError, OSError):
                # Can't list /boot - skip this check
                pass
    
    return ""


def get_current_cmdline() -> str:
    """Get current kernel command line from /proc/cmdline."""
    try:
        with open("/proc/cmdline") as f:
            return f.read().strip()
    except (OSError, FileNotFoundError):
        return ""


def extract_params_from_cmdline(cmdline: str) -> dict:
    """Extract TTM and AMDGPU params from current cmdline."""
    params = {}
    
    for key in ["TTM_PAGES_LIMIT", "TTM_PAGE_POOL_SIZE", "AMDGPU_GTT_SIZE"]:
        # Handle both KEY=value and KEY="value" formats
        pattern = rf'\b{re.escape(key)}=(\S+)'
        match = re.search(pattern, cmdline)
        if match:
            params[key] = match.group(1)
    
    return params


def apply_to_grub(params: dict):
    """Apply parameters to GRUB configuration."""
    grub_cfg = Path("/etc/default/grub")
    
    # Build the new kernel command line
    existing_params = extract_params_from_cmdline(get_current_cmdline())
    
    # Start with current cmdline, then override/append from params.env
    current = get_current_cmdline()
    parts = current.split()
    
    for key in ["TTM_PAGES_LIMIT", "TTM_PAGE_POOL_SIZE", "AMDGPU_GTT_SIZE"]:
        if key in params:
            if key not in existing_params:
                # Need to add this parameter
                parts.append(f"{key}={params[key]}")
            else:
                # Replace existing value
                for i, part in enumerate(parts):
                    if re.match(rf'^{re.escape(key)}=', part):
                        parts[i] = f"{key}={params[key]}"
                        break
    
    new_cmdline = " ".join(parts)
    
    # Update GRUB_CMDLINE_LINUX_DEFAULT in /etc/default/grub
    if grub_cfg.exists():
        with open(grub_cfg) as f:
            content = f.read()
        
        # Find and replace the GRUB_CMDLINE_LINUX_DEFAULT line
        pattern = r'GRUB_CMDLINE_LINUX_DEFAULT="[^"]*"'
        
        def replace_cmdline(match):
            return f'GRUB_CMDLINE_LINUX_DEFAULT="{new_cmdline}"'
        
        new_content = re.sub(pattern, replace_cmdline, content)
        
        if new_content != content:
            with open(grub_cfg, 'w') as f:
                f.write(new_content)
            print(f"[B3-GRUB] Updated {grub_cfg}")
            
            # Regenerate grub config
            try:
                result = subprocess.run(["grub-mkconfig", "-o", "/boot/grub/grub.cfg"], 
                                       capture_output=True, text=True, timeout=30)
                if result.returncode == 0:
                    print(f"[B3-GRUB] Regenerated /boot/grub/grub.cfg")
                else:
                    print(f"[B3-GRUB] grub-mkconfig failed:\n{result.stderr}")
            except FileNotFoundError:
                print("[B3-GRUB] grub-mkconfig not found, skipping regeneration")
            except subprocess.TimeoutExpired:
                print("[B3-GRUB] grub-mkconfig timed out")
        else:
            print(f"[B3-GRUB] {grub_cfg} unchanged (already converged)")


def apply_to_limine(params: dict):
    """Apply parameters to Limine configuration."""
    # Limine typically uses /boot/limine/cmdline.txt or reads from initrd cmdline
    
    limine_cmdline = Path("/boot/limine/cmdline.txt")
    
    current_cmdline = get_current_cmdline()
    existing_params = extract_params_from_cmdline(current_cmdline)
    
    parts = current_cmdline.split()
    for key in ["TTM_PAGES_LIMIT", "TTM_PAGE_POOL_SIZE", "AMDGPU_GTT_SIZE"]:
        if key in params:
            if key not in existing_params:
                parts.append(f"{key}={params[key]}")
            else:
                for i, part in enumerate(parts):
                    if re.match(rf'^{re.escape(key)}=', part):
                        parts[i] = f"{key}={params[key]}"
                        break
    
    new_cmdline = " ".join(parts)
    
    if limine_cmdline.exists():
        # Write to Limine cmdline file (or append if not exists)
        with open(limine_cmdline, 'w') as f:
            f.write(new_cmdline)
        print(f"[B3-LIMINE] Updated {limine_cmdline}")
    else:
        print("[B3-LIMINE] No cmdline.txt found in /boot/limine - skipping")


def apply_to_systemd_boot(params: dict):
    """Apply parameters to systemd-boot configuration (best effort)."""
    # systemd-boot typically uses /boot/loader/entries/*.conf
    entries_dir = Path("/boot/loader/entries")
    
    if not entries_dir.exists():
        print("[B3-SYSTEMD-BOOT] No loader/entries directory found")
        return
    
    for entry_path in sorted(entries_dir.glob("*.conf")):
        try:
            with open(entry_path) as f:
                content = f.read()
            
            current_cmdline = get_current_cmdline()
            existing_params = extract_params_from_cmdline(current_cmdline)
            
            parts = current_cmdline.split()
            for key in ["TTM_PAGES_LIMIT", "TTM_PAGE_POOL_SIZE", "AMDGPU_GTT_SIZE"]:
                if key in params:
                    if key not in existing_params:
                        parts.append(f"{key}={params[key]}")
                    else:
                        for i, part in enumerate(parts):
                            if re.match(rf'^{re.escape(key)}=', part):
                                parts[i] = f"{key}={params[key]}"
                                break
            
            new_cmdline = " ".join(parts)
            
            # Update the entry file
            pattern = r'linux (.+?)(\s+(initrd|options)[^\n]*)'
            def replace_cmdline(match):
                linux_part, rest = match.groups()
                return f"linux {linux_part} options \"{new_cmdline}{rest}\""
            
            new_content = re.sub(pattern, replace_cmdline, content)
            
            if new_content != content:
                with open(entry_path, 'w') as f:
                    f.write(new_content)
                print(f"[B3-SYSTEMD-BOOT] Updated {entry_path}")
            else:
                print(f"[B3-SYSTEMD-BOOT] {entry_path} unchanged")
                
        except Exception as e:
            print(f"[B3-SYSTEMD-BOOT] Error updating {entry_path}: {e}")


def run_apply(params: dict, bootloader: str, dry_run: bool = False):
    """Apply parameters to all relevant bootloader configs."""
    print(f"\n[SYS-2/3/4] Applying kernel parameters via {bootloader or 'N/A'}:")
    
    if dry_run:
        print("[DRY-RUN] Would apply parameters but not writing files")
        return
    
    try:
        if bootloader == "limine":
            apply_to_limine(params)
        elif bootloader == "grub":
            apply_to_grub(params)
        elif bootloader == "systemd-boot":
            apply_to_systemd_boot(params)
        else:
            print(f"[B3] WARNING: Unknown bootloader '{bootloader}', skipping")
            
        # Verify final state
        final_cmdline = get_current_cmdline()
        final_params = extract_params_from_cmdline(final_cmdline)
        
        print("\n[VERIFY] Final cmdline:")
        print(f"  {final_cmdline}")
        print(f"\n[VERIFY] TTM/AMDGPU params in cmdline:")
        for key in ["TTM_PAGES_LIMIT", "TTM_PAGE_POOL_SIZE", "AMDGPU_GTT_SIZE"]:
            if key in final_params:
                expected = params.get(key, "")
                actual = final_params[key]
                status = "OK" if expected == actual else "MISMATCH"
                print(f"  {key}={actual} (expected {expected}) [{status}]")
            else:
                print(f"  {key}: NOT FOUND in cmdline")
                
    except Exception as e:
        print(f"[B3] ERROR applying parameters: {e}")
        raise


def run_check(args=None):
    """Run verification checks for B3."""
    if args is None:
        args = type('Args', (), {'dry_run': False})()
    
    params = parse_params_env()
    bootloader = detect_bootloader()
    
    # Show what would be done
    current_cmdline = get_current_cmdline()
    print("\n[DRY-RUN] Current /proc/cmdline:")
    print(f"  {current_cmdline}")
    
    existing_params = extract_params_from_cmdline(current_cmdline)
    
    print("\n[DRY-RUN] Expected vs Actual params:")
    for key in ["TTM_PAGES_LIMIT", "TTM_PAGE_POOL_SIZE", "AMDGPU_GTT_SIZE"]:
        expected = params.get(key, "")
        actual = existing_params.get(key, "NOT FOUND")
        
        if expected == actual:
            print(f"  {key}: OK (both have {expected})")
        elif actual == "NOT FOUND":
            print(f"  {key}: CHANGED (would add {expected}, currently not set)")
        else:
            print(f"  {key}: CHANGED (currently {actual}, would update to {expected})")
    
    return 0


def main():
    import argparse
    
    parser = argparse.ArgumentParser(description="Pithos B3 — Kernel parameter editor")
    parser.add_argument(
        "command",
        choices=["check", "apply"],
        help="check: verify params, apply: write to bootloader configs"
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print what would be done without applying changes"
    )
    
    args = parser.parse_args()
    
    if args.command == "check":
        result = run_check(args)
    elif args.command == "apply":
        params = parse_params_env()
        bootloader = detect_bootloader()
        print(f"\n[SYS-3/4] Detected bootloader: {bootloader or 'unknown'}")
        print("\nParameters from /etc/params.env:")
        for key, value in params.items():
            print(f"  {key}={value}")
        
        run_apply(params, bootloader, dry_run=args.dry_run)


if __name__ == "__main__":
    main()
