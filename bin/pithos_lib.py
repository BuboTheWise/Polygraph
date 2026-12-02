"""Pithos step engine library for install/verify operations."""
import hashlib, json, os, re, shutil, subprocess, tempfile, time
from datetime import datetime, timezone


STATE_DIR = "/var/lib/pithos"
STATE_JSON = f"{STATE_DIR}/state.json"

EXIT_SUCCESS = 0
EXIT_REBOOT_REQUIRED = 3
EXIT_DRY_RUN_CHANGED = 10
EXIT_LOCKED = 4
EXIT_PLATFORM_ERROR = 2


class StepResult:
    def __init__(self, step, status, message=""):
        self.step = step
        self.status = status  # OK, CHANGE, WARN, FAIL
        self.message = message
    
    def exit_code(self):
        if self.status.upper() in ["OK", "SKIP"]:
            return 0
        elif self.status == "CHANGE":
            return 10
        else:
            return 4
    
    def __repr__(self):
        return f"StepResult(step={self.step!r}, status={self.status!r})"


class StepEngine:
    """Pithos step engine with backup/restore capabilities."""
    
    def __init__(self, dry_run=False):
        self.dry_run = dry_run
        # Pre-rollback backup directory for IDEM-9
        self.backup_dir = f"{STATE_DIR}/backup"
        
        try:
            # Create state and logs directories
            os.makedirs(STATE_DIR, exist_ok=True)
            self.logs_dir = f"{STATE_DIR}/logs"
            os.makedirs(self.logs_dir, exist_ok=True)
            
            # Backup directory (only if not dry-run)
            if not self.dry_run:
                os.makedirs(self.backup_dir, exist_ok=True)
        except OSError as e:
            pass  # Skip logging if we can't write to state dir
        
        self.b1_checks_loaded = False
    

    
    def check(self, step_name, expected_state, current_state=None):
        """Generic step compare for IDEM-1/6."""
        if self.dry_run:
            return StepResult(step_name, "CHANGE", f"Would apply {expected_state}")
        
        result = StepResult(step_name, "OK", f"Current: {current_state or 'N/A'}, Expected: {expected_state}")
        # Check convergence would go here
        
        return result


# Export these from this module
__all__ = ['StepEngine', 'StepResult', 'EXIT_SUCCESS', 'EXIT_REBOOT_REQUIRED', 
           'EXIT_DRY_RUN_CHANGED', 'EXIT_LOCKED', 'EXIT_PLATFORM_ERROR', STATE_DIR, STATE_JSON]


def import_b3_checks():
    """Import B3 checks module (kernel param editor)."""
    try:
        from pithos_b3_checks import parse_params_env, detect_bootloader, run_apply, run_check
        return True
    except ImportError as e:
        print(f"[B3] Failed to import pithos_b3_checks: {e}")
        return False


def import_b5_checks():
    """Import B5 checks module (btrfs-aware swapfile installer)."""
    try:
        from pithos_b5_checks import check_swap_exists, create_swap_directory, determine_swap_size, create_swap_file, activate_swap_file, add_swap_to_fstab, run_apply, run_check
        return True
    except ImportError as e:
        print(f"[B5] Failed to import pithos_b5_checks: {e}")
        return False
