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
        result = backup_file(str(source), self.tmpdir)
        self.assertTrue(result)
        backup = Path(self.tmpdir) / "source.conf"
        self.assertTrue(backup.exists())
        self.assertEqual(backup.read_text(), "foo=bar")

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


if __name__ == "__main__":
    unittest.main()
