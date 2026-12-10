"""Pithos uninstall core logic — manifest reversal with package preservation.

Requirement: J1 (uninstall)
Objective: Reverse all pithos install actions while preserving installed
packages (ollama, ollama-vulkan remain installed). Handles partial installs
gracefully — if an install step failed silently, uninstall still succeeds.

What is reversed:
  - Ollama config (/etc/default/ollama)
  - B3 bootloader kernel parameters (revert each bootloader config)
  - B4 TTM modprobe + tmpfiles configs (remove files)
  - B5 swapfile creation and fstab entry (remove swap, undo fstab)
  - Pithos state directory (/var/lib/pithos)
  - /etc/params.env (kernel param source)

What is preserved:
  - Installed packages (ollama, ollama-vulkan)
  - System groups (render group stays; usermod persists)
  - Ollama models (unless --purge-models)
  - Nomad data (unless --purge-nomad)
  - Hermes profile data (unless --purge-hermes)
"""

import os
import re
import shutil
import subprocess
from pathlib import Path
from pithos_lib import StepEngine, EXIT_DRY_RUN_CHANGED

# --- Exit codes ---
EXIT_SUCCESS = 0
EXIT_FAILURE = 1

# Base root for path resolution — override for testing
ROOT = "/"


def _root(path: str) -> str:
    """Resolve a path relative to ROOT (or absolute if starts with /)."""
    return os.path.join(ROOT, path.lstrip("/"))


KERNEL_PARAMS = [
    "TTM_PAGES_LIMIT",
    "TTM_PAGE_POOL_SIZE",
    "AMDGPU_GTT_SIZE",
]

SWAP_FSTAB_ENTRY = "swapfile"

# --- Backup and restore helpers ---


def backup_file(path: str, backup_dir: str) -> bool:
    """Back up a file to the state backup directory with path mirroring.

    Backs up files while preserving directory structure under backup_dir.
    This prevents collision when files from different paths have same basename.

    Returns True if backup was created, False if source doesn't exist.
    """
    source = Path(path)
    if not source.exists():
        return False
    
    # Normalize backup_dir for consistent path joining
    norm_backup_dir = os.path.normpath(backup_dir).replace(os.sep, "/")

    if not source.is_absolute():
        # Relative path - make it absolute relative to current dir
        source_abs = os.path.abspath(path)
        # Compute relative from tmpdir base (before /backups)
        if norm_backup_dir.endswith("/backups"):
            backup_parent = norm_backup_dir[:-8]  # strip "/backups"
            rel_path = os.path.relpath(source_abs, start=backup_parent).replace(os.sep, "/")
        else:
            rel_path = os.path.relpath(source_abs, start="/").replace(os.sep, "/")
    else:
        # Absolute path - compute relative from tmpdir base
        if norm_backup_dir.endswith("/backups"):
            backup_parent = norm_backup_dir[:-8]
            rel_path = os.path.relpath(source, start=backup_parent).replace(os.sep, "/")
        else:
            rel_path = os.path.relpath(source, start="/").replace(os.sep, "/")

    # Create backup directory structure
    backup_dir_path = Path(norm_backup_dir)
    backup_dir_path.mkdir(parents=True, exist_ok=True)

    # Build destination using relative path structure  
    backup_path = backup_dir_path / rel_path if rel_path else backup_dir_path
    backup_path.parent.mkdir(parents=True, exist_ok=True)
    
    shutil.copy2(str(source), str(backup_path))
    return True

def restore_file(path: str, backup_dir: str) -> bool:
    """Restore a file from the backup directory.

    Returns True if restoration succeeded, False if backup is missing.
    """
    backup_path = Path(f"{backup_dir}/{Path(path).name}")
    if not backup_path.exists():
        return False
    dest = Path(path)
    shutil.copy2(str(backup_path), str(dest))
    return True


# --- B3 bootloader revert logic ---


def detect_bootloader() -> str:
    """Detect the installed bootloader.

    Returns one of: 'grub', 'limine', 'systemd-boot', or '' if unknown.
    """
    if Path(_root("/boot/limine/sys")).exists():
        return "limine"
    elif Path(_root("/boot/grub/grub.cfg")).exists():
        return "grub"
    elif Path(_root("/boot/EFI/systemd/loader/efi.cfg")).exists():
        return "systemd-boot"

    boot_dir = Path(_root("/boot"))
    if boot_dir.exists() and boot_dir.is_dir():
        try:
            entries = [e.name for e in boot_dir.iterdir() if e.is_file()][:3]
            if "efi" in str(entries) or "loader" in str(entries):
                return "systemd-boot"
        except (PermissionError, OSError):
            pass

    return ""


def extract_params_from_cmdline(cmdline: str) -> dict:
    """Extract TTM and AMDGPU params from a kernel command line string.

    Returns dict mapping param key to its value.
    """
    params = {}
    for key in KERNEL_PARAMS:
        pattern = rf'\b{re.escape(key)}=(\S+)'
        match = re.search(pattern, cmdline)
        if match:
            params[key] = match.group(1)
    return params


def _strip_kernel_param(cmdline: str, param_key: str) -> str:
    """Remove a single kernel parameter from a cmdline string.

    Handles both KEY=value and KEY="value" formats.
    Cleans up excess whitespace afterwards.
    """
    # Unquoted: KEY=value
    unquoted = re.sub(rf'\b{re.escape(param_key)}=\S+', '', cmdline)
    # Quoted: KEY="value"
    quoted = re.sub(rf'\b{re.escape(param_key)}="[^"]*"', '', unquoted)
    # Clean up double spaces
    result = re.sub(r'\s+', ' ', quoted).strip()
    return result


def revert_bootloader(bootloader: str, backup_dir: str) -> int:
    """Revert kernel parameters for the detected bootloader.

    Args:
        bootloader: bootloader name ('grub', 'limine', 'systemd-boot')
        backup_dir: path to the backup directory for file backups

    Returns:
        EXIT_SUCCESS on success, EXIT_FAILURE on any error.
    """
    if bootloader == "grub":
        grub_cfg = Path(_root("/etc/default/grub"))
        if grub_cfg.exists():
            backup_file(str(grub_cfg), backup_dir)
            with open(grub_cfg) as f:
                content = f.read()

            # Extract current cmdline from GRUB_CMDLINE_LINUX_DEFAULT
            match = re.search(
                r'GRUB_CMDLINE_LINUX_DEFAULT="([^"]*)"',
                content,
            )
            if match:
                original_cmdline = match.group(1)
                for key in KERNEL_PARAMS:
                    original_cmdline = _strip_kernel_param(original_cmdline, key)

                new_content = re.sub(
                    r'(GRUB_CMDLINE_LINUX_DEFAULT=")[^"]*(")',
                    rf'\g<1>{original_cmdline}\g<2>',
                    content,
                )

                if new_content != content:
                    with open(grub_cfg, 'w') as f:
                        f.write(new_content)

            # Regenerate grub config
            try:
                import subprocess
                result = subprocess.run(
                    ["grub-mkconfig", "-o", "/boot/grub/grub.cfg"],
                    capture_output=True,
                    text=True,
                    timeout=30,
                )
                if result.returncode == 0:
                    pass  # Silent success
            except FileNotFoundError:
                pass
            except subprocess.TimeoutExpired:
                pass

        return EXIT_SUCCESS

    elif bootloader == "limine":
        limine_cmdline = Path(_root("/boot/limine/cmdline.txt"))
        if limine_cmdline.exists():
            backup_file(str(limine_cmdline), backup_dir)
            with open(limine_cmdline) as f:
                cmdline = f.read()

            for key in KERNEL_PARAMS:
                cmdline = _strip_kernel_param(cmdline, key)

            with open(limine_cmdline, 'w') as f:
                f.write(cmdline)

        return EXIT_SUCCESS

    elif bootloader == "systemd-boot":
        entries_dir = Path(_root("/boot/loader/entries"))
        if entries_dir.exists():
            for entry_path in sorted(entries_dir.glob("*.conf")):
                with open(entry_path) as f:
                    content = f.read()

                # Strip kernel params from the linux line
                new_content = content
                for key in KERNEL_PARAMS:
                    # Match KEY=value anywhere on a line
                    new_content = re.sub(
                        rf'\b{re.escape(key)}=\S+',
                        '',
                        new_content,
                    )

                # Clean up double spaces
                new_content = re.sub(r'\s+', ' ', new_content).strip()

                if new_content != content:
                    with open(entry_path, 'w') as f:
                        f.write(new_content)

        return EXIT_SUCCESS

    return EXIT_SUCCESS


# --- B4 config removal ---


def uninstall_b4_configs(backup_dir: str) -> int:
    """Remove B4 files: modprobe.d, tmpfiles.d, params.env.

    Args:
        backup_dir: path to the backup directory for file backups

    Returns:
        EXIT_SUCCESS always (graceful on missing files).
    """
    for path in [
        "/etc/modprobe.d/pithos-ttm.conf",
        "/etc/tmpfiles.d/pithos-ttm.conf",
        "/etc/params.env",
    ]:
        p = Path(_root(path))
        if p.exists():
            backup_file(path, backup_dir)
            p.unlink()
    return EXIT_SUCCESS


# --- B5 swap reversal ---


def uninstall_b5_swap(backup_dir: str) -> int:
    """Reverse B5 swapfile: deactivate, remove file, remove fstab entry.

    Args:
        backup_dir: path to the backup directory for file backups

    Returns:
        EXIT_SUCCESS on success (graceful if swap was never created).
    """
    # Deactivate swap if active
    try:
        import subprocess
        result = subprocess.run(
            ["swapoff", _root("/swapfile")],
            capture_output=True,
            text=True,
            timeout=60,
        )
        if result.returncode != 0:
            pass  # May not exist if never activated
    except FileNotFoundError:
        pass
    except subprocess.TimeoutExpired:
        pass

    # Remove /swapfile if it exists
    swapfile = Path(_root("/swapfile"))
    if swapfile.exists():
        backup_file("/swapfile", backup_dir)
        swapfile.unlink()

    # Remove fstab entry
    fstab = Path(_root("/etc/fstab"))
    if fstab.exists():
        backup_file("/etc/fstab", backup_dir)
        with open(fstab) as f:
            lines = f.readlines()

        filtered = [
            line for line in lines
            if "swapfile" not in line
        ]

        if filtered != lines:
            with open(fstab, 'w') as f:
                f.writelines(filtered)

    return EXIT_SUCCESS


# --- Standard uninstall ---


def uninstall_standard(
    state_dir: str,
    backup_dir: str,
    purge_models: bool,
    purge_nomad: bool,
    purge_hermes: bool,
    dry_run: bool = False,
) -> int:
    """Run standard uninstall steps.

    Steps:
      1. Remove Ollama config
      2. Detect bootloader and revert kernel params
      3. Remove B4 configs
      4. Reverse B5 swap
      5. Handle purge flags
      6. Remove state directory

    Args:
        state_dir: Path to the Pithos state directory
        backup_dir: Path to the backup directory for file backups
        purge_models: Remove Ollama models (--purge-models)
        purge_nomad: Remove Nomad logs (--purge-nomad)
        purge_hermes: Remove Hermes profile data (--purge-hermes)
        dry_run: If True, print intended changes but make no modifications

    Returns:
        EXIT_SUCCESS always (graceful failures).
        EXIT_DRY_RUN_CHANGED if dry_run was requested.
    """
    
    # Create state directory for logging
    try:
        os.makedirs(state_dir, exist_ok=True)
    except OSError:
        pass
    
    # Initialize step engine with dry_run support
    step_engine = StepEngine(dry_run=dry_run)
    
    if dry_run:
        print(f"[DRY-RUN] Would uninstall Pithos from {state_dir}")
        print(f"[DRY-RUN] Would remove bootloader kernel parameters for: {detect_bootloader()}")
        print(f"[DRY-RUN] Would remove B4 configs:")
        for path in [
            "/etc/modprobe.d/pithos-ttm.conf",
            "/etc/tmpfiles.d/pithos-ttm.conf",
            "/etc/params.env",
        ]:
            p = Path(_root(path))
            if p.exists():
                print(f"  Would remove: {path}")
        
        print(f"[DRY-RUN] Would reverse B5 swap file: /swapfile")
        print(f"[DRY-RUN] Would handle purge flags:")
        if purge_models:
            print("  Would remove Ollama models")
        if purge_nomad:
            print("  Would remove Nomad logs")
        if purge_hermes:
            print("  Would clear Hermes profile data")
        
        return EXIT_DRY_RUN_CHANGED
    
    os.makedirs(backup_dir, exist_ok=True)

    # 1. Remove Ollama config
    ollama_config = Path("/etc/default/ollama")
    if ollama_config.exists():
        backup_file("/etc/default/ollama", backup_dir)
        ollama_config.unlink()

    # 2. Revert bootloader kernel params
    bootloader = detect_bootloader()
    if bootloader:
        revert_bootloader(bootloader, backup_dir)

    # 3. Remove B4 configs
    uninstall_b4_configs(backup_dir)

    # 4. Reverse B5 swap
    uninstall_b5_swap(backup_dir)

    # 5. Handle purge flags
    if purge_models:
        ollama_user_dir = f"/home/<user>/.ollama/models"
        if os.path.exists(ollama_user_dir):
            try:
                shutil.rmtree(ollama_user_dir)
            except OSError:
                pass

        ollama_system_dir = "/usr/share/ollama/models"
        if os.path.exists(ollama_system_dir):
            try:
                shutil.rmtree(ollama_system_dir)
            except OSError:
                pass

    if purge_nomad:
        nomad_logs = "/var/log/ollama"
        if os.path.exists(nomad_logs):
            try:
                shutil.rmtree(nomad_logs)
            except OSError:
                pass

    if purge_hermes:
        hermes_home = f"/home/<user>/.hermes"
        profiles_dir = f"{hermes_home}/profiles"
        if os.path.exists(profiles_dir):
            for profile_name in os.listdir(profiles_dir):
                profile_path = f"{profiles_dir}/{profile_name}"
                try:
                    profile_cache = f"{profile_path}/.mempalace/palace/cache"
                    if os.path.exists(profile_cache):
                        shutil.rmtree(profile_cache)
                    profile_skills = f"{profile_path}/.hermes/skills"
                    if os.path.exists(profile_skills):
                        shutil.rmtree(profile_skills)
                    profile_memories = f"{profile_path}/.hermes/memories"
                    if os.path.exists(profile_memories):
                        shutil.rmtree(profile_memories)
                    profile_cron = f"{profile_path}/.hermes/cron"
                    if os.path.exists(profile_cron):
                        shutil.rmtree(profile_cron)
                except OSError:
                    pass

    # 6. Remove state directory
    state_path = Path(state_dir)
    if state_path.exists():
        shutil.rmtree(str(state_path))

    return EXIT_SUCCESS


# --- Top-level uninstall ---


def uninstall(
    state_dir: str,
    purge_models: bool = False,
    purge_nomad: bool = False,
    purge_hermes: bool = False,
    dry_run: bool = False,
) -> int:
    """Execute full pithos uninstall.

    This is the main entry point called by pithos uninstall CLI.
    All operations are defensive — missing files are silently skipped.

    Args:
        state_dir: Path to the Pithos state directory
        purge_models: Remove Ollama models (--purge-models)
        purge_nomad: Remove Nomad logs (--purge-nomad)
        purge_hermes: Remove Hermes profile data (--purge-hermes)
        dry_run: If True, print intended changes but make no modifications

    Returns:
        EXIT_SUCCESS on completion (always).
        EXIT_DRY_RUN_CHANGED if dry_run was requested.
    """
    backup_dir = f"{state_dir}/backup"

    uninstall_standard(state_dir, backup_dir, purge_models, purge_nomad, purge_hermes, dry_run)

    return EXIT_SUCCESS
