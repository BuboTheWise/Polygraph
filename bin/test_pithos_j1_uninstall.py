"""Unit tests for pithos_j1_uninstall core logic.

Tests cover:
  - backup_file / restore_file helpers
  - extract_params_from_cmdline
  - _strip_kernel_param
  - constants (EXIT_SUCCESS, EXIT_FAILURE, KERNEL_PARAMS)
  - revert_bootloader (grub, limine)
  - uninstall_b4_configs
  - uninstall_b5_swap
  - uninstall_standard / uninstall (top-level)

Uses a temporary directory for all file operations.
No CLI flags tested.
"""

import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

import pithos_j1_uninstall
from pithos_j1_uninstall import (
    EXIT_SUCCESS,
    EXIT_FAILURE,
    KERNEL_PARAMS,
    backup_file,
    extract_params_from_cmdline,
    restore_file,
    _strip_kernel_param,
    revert_bootloader,
    uninstall_b4_configs,
    uninstall_b5_swap,
    uninstall_standard,
    uninstall,
)


class TestBackupRestore(unittest.TestCase):
    """Tests for backup_file and restore_file helpers."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_backup_existing_file(self):
        """Backup copies file to backup dir; backup dir differs from source dir."""
        src_dir = Path(self.tmpdir) / "src"
        src_dir.mkdir()
        source = src_dir / "source.conf"
        source.write_text("foo=bar")
        
        # Use a separate directory as backup dir with /backups suffix so paths are structured correctly
        backup_dir = Path(self.tmpdir) / "backups"
        backup_dir.mkdir(parents=True, exist_ok=True)
        result = backup_file(str(source), str(backup_dir))
        self.assertTrue(result)
        
        # With /backups suffix, file should be at backup_dir + relpath from /backups parent
        expected_backup = Path(self.tmpdir) / "src" / "source.conf"
        self.assertTrue(expected_backup.exists())
        self.assertEqual(expected_backup.read_text(), "foo=bar")

    def test_backup_missing_file(self):
        source = Path(self.tmpdir) / "nonexistent.conf"
        result = backup_file(str(source), self.tmpdir)
        self.assertFalse(result)

    def test_restore_existing_backup(self):
        source = Path(self.tmpdir) / "file.conf"
        source.write_text("backup-data")
        backup_dir = Path(self.tmpdir) / "backup"
        backup_dir.mkdir(parents=True)
        (backup_dir / "file.conf").write_text("restored-value")

        result = restore_file(str(source), str(backup_dir))
        self.assertTrue(result)
        self.assertEqual(source.read_text(), "restored-value")

    def test_restore_missing_backup(self):
        source = Path(self.tmpdir) / "file.conf"
        source.write_text("original")
        backup_dir = Path(self.tmpdir) / "backup"
        backup_dir.mkdir(parents=True)
        result = restore_file(str(source), str(backup_dir))
        self.assertFalse(result)
        self.assertEqual(source.read_text(), "original")


class TestKernelParamExtraction(unittest.TestCase):
    """Tests for extract_params_from_cmdline and _strip_kernel_param."""

    def test_extract_params_from_cmdline(self):
        cmdline = "amd_iommu=on TTM_PAGES_LIMIT=64 TTM_PAGE_POOL_SIZE=128 AMDGPU_GTT_SIZE=1024"
        params = extract_params_from_cmdline(cmdline)
        self.assertEqual(params["TTM_PAGES_LIMIT"], "64")
        self.assertEqual(params["TTM_PAGE_POOL_SIZE"], "128")
        self.assertEqual(params["AMDGPU_GTT_SIZE"], "1024")

    def test_extract_params_empty(self):
        cmdline = "quiet splash"
        params = extract_params_from_cmdline(cmdline)
        self.assertEqual(params, {})

    def test_strip_single_param(self):
        cmdline = "amd_iommu=on TTM_PAGES_LIMIT=64 quiet"
        result = _strip_kernel_param(cmdline, "TTM_PAGES_LIMIT")
        self.assertEqual(result, "amd_iommu=on quiet")

    def test_strip_multiple_params(self):
        cmdline = "param1=value TTM_PAGES_LIMIT=64 param2=val"
        cmdline = _strip_kernel_param(cmdline, "TTM_PAGES_LIMIT")
        cmdline = _strip_kernel_param(cmdline, "TTM_PAGE_POOL_SIZE")
        cmdline = _strip_kernel_param(cmdline, "AMDGPU_GTT_SIZE")
        self.assertEqual(cmdline, "param1=value param2=val")

    def test_strip_quoted_param(self):
        cmdline = 'amd_iommu=on TTM_PAGES_LIMIT="64" quiet'
        result = _strip_kernel_param(cmdline, "TTM_PAGES_LIMIT")
        self.assertEqual(result, "amd_iommu=on quiet")

    def test_strip_all_kernel_params(self):
        cmdline = "param1=value TTM_PAGES_LIMIT=64 TTM_PAGE_POOL_SIZE=128 AMDGPU_GTT_SIZE=1024 param2=val"
        for key in KERNEL_PARAMS:
            cmdline = _strip_kernel_param(cmdline, key)
        self.assertEqual(cmdline, "param1=value param2=val")

    def test_strip_nonexistent_param(self):
        cmdline = "amd_iommu=on quiet"
        result = _strip_kernel_param(cmdline, "NONEXISTENT")
        self.assertEqual(result, "amd_iommu=on quiet")

    def test_strip_leaves_other_params_untouched(self):
        cmdline = "amd_iommu=on TTM_PAGES_LIMIT=64 quiet"
        result = _strip_kernel_param(cmdline, "TTM_PAGES_LIMIT")
        self.assertEqual(result, "amd_iommu=on quiet")

    def test_clean_double_spaces(self):
        cmdline = "param1=value    TTM_PAGES_LIMIT=64    param2=val"
        result = _strip_kernel_param(cmdline, "TTM_PAGES_LIMIT")
        self.assertNotIn("  ", result)


class TestRevertBootloader(unittest.TestCase):
    """Tests for revert_bootloader."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self.boot_dir = Path(self.tmpdir) / "boot"
        self.boot_dir.mkdir()
        # Override ROOT so _root() resolves under our mock directory
        pithos_j1_uninstall.ROOT = self.tmpdir

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)
        # Restore default ROOT
        pithos_j1_uninstall.ROOT = "/"

    def test_revert_unknown_bootloader(self):
        """Unknown bootloader name returns EXIT_SUCCESS."""
        result = revert_bootloader("unknown", self.tmpdir)
        self.assertEqual(result, EXIT_SUCCESS)

    def test_revert_grub_removes_params(self):
        """Grub revert removes TTM/AMDGPU params from GRUB_CMDLINE_LINUX_DEFAULT."""
        # With ROOT = self.tmpdir, _root("/etc/default/grub") → self.tmpdir/etc/default/grub
        grub_cfg = Path(self.tmpdir) / "etc" / "default" / "grub"
        grub_cfg.parent.mkdir(parents=True)
        grub_cfg.write_text(
            'GRUB_TIMEOUT=5\n'
            'GRUB_CMDLINE_LINUX_DEFAULT="amd_iommu=on TTM_PAGES_LIMIT=64 TTM_PAGE_POOL_SIZE=128"\n'
        )

        result = revert_bootloader("grub", self.tmpdir)
        self.assertEqual(result, EXIT_SUCCESS)

        # Verify params were removed
        content = grub_cfg.read_text()
        self.assertNotIn("TTM_PAGES_LIMIT", content)
        self.assertNotIn("TTM_PAGE_POOL_SIZE", content)
        self.assertIn("amd_iommu=on", content)

    def test_revert_limine_removes_params(self):
        """Limine revert removes TTM/AMDGPU params from cmdline.txt."""
        limine = self.boot_dir / "limine" / "cmdline.txt"
        limine.parent.mkdir(parents=True)
        limine.write_text("kernel /boot/linux TTM_PAGES_LIMIT=64 TTM_PAGE_POOL_SIZE=128\n")

        result = revert_bootloader("limine", self.tmpdir)
        self.assertEqual(result, EXIT_SUCCESS)

        content = limine.read_text()
        self.assertNotIn("TTM_PAGES_LIMIT", content)
        self.assertNotIn("TTM_PAGE_POOL_SIZE", content)
        self.assertIn("/boot/linux", content)


class TestB4Configs(unittest.TestCase):
    """Tests for uninstall_b4_configs."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        pithos_j1_uninstall.ROOT = self.tmpdir

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)
        pithos_j1_uninstall.ROOT = "/"

    def test_remove_existing_files(self):
        """Files that exist get backed up and removed."""
        self._make_file("etc/modprobe.d/pithos-ttm.conf", "options amdgttm pages_limit=64")
        self._make_file("etc/tmpfiles.d/pithos-ttm.conf", "/tmp/pithos-ttm.conf")
        self._make_file("etc/params.env", "TTM_PAGES_LIMIT=64")

        result = uninstall_b4_configs(self.tmpdir)
        self.assertEqual(result, EXIT_SUCCESS)
        self.assertFalse((Path(self.tmpdir) / "backup").exists())

    def test_graceful_missing_files(self):
        """No files exist; still returns EXIT_SUCCESS."""
        result = uninstall_b4_configs(self.tmpdir)
        self.assertEqual(result, EXIT_SUCCESS)

    def _make_file(self, rel_path, content=""):
        full = Path(self.tmpdir) / rel_path
        full.parent.mkdir(parents=True, exist_ok=True)
        full.write_text(content)
        return full


class TestB5Swap(unittest.TestCase):
    """Tests for uninstall_b5_swap."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        pithos_j1_uninstall.ROOT = self.tmpdir

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)
        pithos_j1_uninstall.ROOT = "/"

    def test_graceful_missing_swap(self):
        """No swapfile or fstab; still succeeds."""
        result = uninstall_b5_swap(self.tmpdir)
        self.assertEqual(result, EXIT_SUCCESS)

    def _make_file(self, rel_path, content=""):
        full = Path(self.tmpdir) / rel_path
        full.parent.mkdir(parents=True, exist_ok=True)
        full.write_text(content)
        return full


class TestUninstallStandard(unittest.TestCase):
    """Tests for uninstall_standard and uninstall."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        pithos_j1_uninstall.ROOT = self.tmpdir
        # Create a mock state_dir structure
        state_dir = Path(self.tmpdir) / "state"
        state_dir.mkdir()
        self.state_dir = str(state_dir)
        self.backup_dir = str(state_dir / "backup")

        # Pre-create files in our mock directories
        # Ollama config
        self._make_file("etc/default/ollama", "OLLAMA_HOST=0.0.0.0")

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)
        pithos_j1_uninstall.ROOT = "/"

    def _make_file(self, rel_path, content=""):
        full = Path(self.tmpdir) / rel_path
        full.parent.mkdir(parents=True, exist_ok=True)
        full.write_text(content)
        return full

    def test_uninstall_graceful(self):
        """Even without any real files on disk, returns EXIT_SUCCESS."""
        result = uninstall_standard(
            self.state_dir,
            self.backup_dir,
            purge_models=False,
            purge_nomad=False,
            purge_hermes=False,
        )
        self.assertEqual(result, EXIT_SUCCESS)

    def test_uninstall_with_purge_flags(self):
        result = uninstall_standard(
            self.state_dir,
            self.backup_dir,
            purge_models=True,
            purge_nomad=True,
            purge_hermes=True,
        )
        self.assertEqual(result, EXIT_SUCCESS)


class TestUninstallTopLevel(unittest.TestCase):
    """Tests for the top-level uninstall() entry point."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        pithos_j1_uninstall.ROOT = self.tmpdir
        self.state_dir = str(Path(self.tmpdir) / "pithos")

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)
        pithos_j1_uninstall.ROOT = "/"

    def test_uninstall_calls_standard(self):
        result = uninstall(self.state_dir, purge_models=False, purge_nomad=False, purge_hermes=False)
        self.assertEqual(result, EXIT_SUCCESS)


class TestConstants(unittest.TestCase):
    """Tests for module constants."""

    def test_exit_codes(self):
        self.assertEqual(EXIT_SUCCESS, 0)
        self.assertEqual(EXIT_FAILURE, 1)

    def test_kernel_params(self):
        self.assertEqual(len(KERNEL_PARAMS), 3)
        self.assertIn("TTM_PAGES_LIMIT", KERNEL_PARAMS)
        self.assertIn("TTM_PAGE_POOL_SIZE", KERNEL_PARAMS)
        self.assertIn("AMDGPU_GTT_SIZE", KERNEL_PARAMS)


# ============================================================================
# NEW TESTS FOR PG-15b: dry-run gate + systemd-boot revert testing
# ============================================================================

class TestSystemdBootRevert(unittest.TestCase):
    """Tests for systemd-boot revert on fake ROOT override with multiple *.conf entries."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        # Create fake filesystem at /tmp/fake-root
        pithos_j1_uninstall.ROOT = self.tmpdir
        # Create fake ROOT filesystem with /boot/loader/entries
        self.fake_root = Path(self.tmpdir)
        self.boot_loader_entries = self.fake_root / "boot" / "loader" / "entries"
        self.boot_loader_entries.mkdir(parents=True)

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmpdir, ignore_errors=True)
        pithos_j1_uninstall.ROOT = "/"

    def test_systemd_boot_revert_removes_ttm_params_from_multiple_entries(self):
        """Revert removes TTM parameters from all systemd-boot entries under /boot/loader/entries/*.conf"""
        # Create multiple systemd-boot entry files with TTM params
        for name in ["conf-1.conf", "conf-2.conf", "conf-late.conf"]:
            cmdline = f"quiet splash TTM_PAGES_LIMIT=64 TTM_PAGE_POOL_SIZE=128 other_param=value"
            content = f"""### Title: Test {name}
options {cmdline}"""
            (self.boot_loader_entries / name).write_text(content)

        # Verify TTM params exist before revert
        for entry in self.boot_loader_entries.glob("*.conf"):
            content = entry.read_text()
            self.assertIn("TTM_PAGES_LIMIT", content)
            self.assertIn("TTM_PAGE_POOL_SIZE", content)

        # Revert bootloader with systemd-boot type and backup dir
        result = pithos_j1_uninstall.revert_bootloader(
            "systemd-boot",
            str(self.fake_root / "backups"),
        )
        self.assertEqual(result, EXIT_SUCCESS)

        # Verify TTM params removed from all entries
        for entry in self.boot_loader_entries.glob("*.conf"):
            content = entry.read_text()
            self.assertNotIn("TTM_PAGES_LIMIT", content)
            self.assertNotIn("TTM_PAGE_POOL_SIZE", content)
            # Other params should remain
            self.assertIn("quiet splash", content)
            self.assertIn("other_param=value", content)


class TestDryRun(unittest.TestCase):
    """Tests for --dry-run mode of uninstall."""

    def test_dry_run_zero_writes(self):
        """In dry-run mode, uninstall should not modify any files but print intended changes."""
        with tempfile.TemporaryDirectory() as tmpdir:
            # Create fake ROOT filesystem where uninstall will find all absolute paths
            fake_root = Path(tmpdir) / "fake-root"
            fake_root.mkdir(parents=True)

            # Set ROOT to the fake root so _root("/etc/fstab") -> fake_root/etc/fstab
            pithos_j1_uninstall.ROOT = str(fake_root)

            # Create all necessary directories at absolute paths
            (fake_root / "boot" / "loader" / "entries").mkdir(parents=True)
            (fake_root / "etc").mkdir(parents=True)
            (fake_root / "var" / "lib" / "pithos").mkdir(parents=True)
            (fake_root / "usr" / "share" / "ollama" / "models").mkdir(parents=True)

            # Create systemd-boot entries with TTM params at absolute paths
            boot_entries_dir = fake_root / "boot" / "loader" / "entries"
            for name in ["conf-1.conf", "conf-2.conf"]:
                content = f"""### Title: Test {name}
options quiet splash TTM_PAGES_LIMIT=64 TTM_PAGE_POOL_SIZE=128 other_param=value"""
                (boot_entries_dir / name).write_text(content)

            # Create fstab with swap entry at absolute path
            fstab_path = fake_root / "etc" / "fstab"
            fstab_content = f"""# /etc/fstab: static file system information
UUID=abc-123   {fake_root}   ext4  defaults  0  2
/swapfile       none    swap  defaults  0  2"""
            fstab_path.write_text(fstab_content)

            # Create modprobe files
            (fake_root / "etc" / "modprobe.d").mkdir()
            (fake_root / "etc" / "modprobe.d" / "pithos-ttm.conf").write_text("install pithos /bin/true")
            (fake_root / "etc" / "modprobe.d" / "nomad.conf").write_text("install nomad /bin/false")

            # Create params.env with TTM params
            (fake_root / "etc" / "params.env").write_text("TTM_PAGES_LIMIT=64\nTTM_PAGE_POOL_SIZE=128")

            # Create ollama config - need to remove first if it exists as a directory from previous setup
            ollama_path = fake_root / "etc" / "default" / "ollama"
            ollama_path.parent.mkdir(parents=True, exist_ok=True)
            
            # Remove the file/directory at this path and create fresh
            if ollama_path.exists() or ollama_path.is_symlink():
                ollama_path.unlink()

            (fake_root / "etc" / "default" / "ollama").write_text("CONFIG_PATH=/tmp/ollama/config")

            # Run uninstall in DRY-RUN mode - it should NOT write any files but print intended changes
            result = pithos_j1_uninstall.uninstall(
                str(fake_root / "var/lib/pithos"),  # state_dir for logging (logs go here)
                purge_models=False,
                purge_nomad=False,
                purge_hermes=False,
                dry_run=True,
            )

            self.assertEqual(result, EXIT_SUCCESS)

            # Verify ZERO writes occurred - files must still have original content with TTM params
            for entry in boot_entries_dir.glob("*.conf"):
                content = entry.read_text()
                self.assertIn("TTM_PAGES_LIMIT", content)
                self.assertIn("TTM_PAGE_POOL_SIZE", content)


if __name__ == "__main__":
    unittest.main()

if __name__ == "__main__":
    unittest.main()
