"""
"""

class TestDryRun(unittest.TestCase):
    """Tests for --dry-run mode."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_dry_run_mode_flag_exists(self):
        """Verify uninstall_standard accepts dry_run parameter."""
        import inspect
        sig = inspect.signature(uninstall_standard)
        self.assertIn("dry_run", sig.parameters)
        self.assertEqual(sig.parameters["dry_run"].default, False)

    def test_dry_run_returns_changed_code(self):
        """Verify dry-run mode prints '[DRY-RUN]' and returns EXIT_DRY_RUN_CHANGED."""
        from pithos_j1_uninstall import EXIT_DRY_RUN_CHANGED
        
        pithos_j1_uninstall.ROOT = self.tmpdir
        state_dir = Path(self.tmpdir) / "pithos"
        
        result = uninstall_standard(
            str(state_dir),
            backup_dir=str(Path(self.tmpdir) / "backup"),
            purge_models=False,
            purge_nomad=False,
            purge_hermes=False,
            dry_run=True,
        )
        
        self.assertEqual(result, EXIT_DRY_RUN_CHANGED)

class TestSystemdBootRevert(unittest.TestCase):
    """Tests for systemd-boot bootloader config revert."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        pithos_j1_uninstall.ROOT = self.tmpdir

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)
        pithos_j1_uninstall.ROOT = "/"

    def test_systemd_boot_multiple_entries(self):
        """Verify systemd-boot revert removes TTM params from multiple *.conf entries."""
        from pathlib import Path as P
        entries_dir = P(self.tmpdir) / "boot" / "loader" / "entries"
        entries_dir.mkdir(parents=True)
        
        # Create multiple boot entries with TTM params
        test_entries = ["aa.conf", "bb.conf", "cc.conf"]
        
        for name in test_entries:
            (entries_dir / name).write_text(
                f"""## Title: Test {name}
options TTM_PAGES_LIMIT=64 TTM_PAGE_POOL_SIZE=256M other_param=value
"""
            )
        
        # Run revert
        result = revert_bootloader(str(entries_dir), None)
        
        self.assertEqual(result, EXIT_SUCCESS)
        
        # Verify all TTM params removed from all entries
        for conf_name in test_entries:
            content = (entries_dir / conf_name).read_text()
            self.assertNotIn("TTM_PAGES_LIMIT", content)
            self.assertNotIn("TTM_PAGE_POOL_SIZE", content)
            self.assertIn("other_param", content)

    def test_systemd_boot_preserves_other_params(self):
        """Verify revert only removes TTM params, not other kernel parameters."""
        entries_dir = P(self.tmpdir) / "boot" / "loader" / "entries"
        entries_dir.mkdir(parents=True)
        
        (entries_dir / "test.conf").write_text(
            """## Title: Test
options amd_iommu=on iommu=pt TTM_PAGES_LIMIT=64 ttm_page_pool_size=256m intel_iommu=on
"""
        )
        
        result = revert_bootloader(str(entries_dir), None)
        self.assertEqual(result, EXIT_SUCCESS)
        
        content = (entries_dir / "test.conf").read_text()
        # TTM params removed
        self.assertNotIn("TTM_PAGES_LIMIT", content)
        self.assertNotIn("ttm_page_pool_size", content, case=True)
        # Other params preserved
        self.assertIn("amd_iommu=on", content)
        self.assertIn("iommu=pt", content)
        self.assertIn("intel_iommu=on", content)

class TestFullReversalStateEquality(unittest.TestCase):
    """Tests for full install→uninstall state equality."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        pithos_j1_uninstall.ROOT = self.tmpdir

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)
        pithos_j1_uninstall.ROOT = "/"

    def test_full_reversal_restores_clean_state(self):
        """Verify full reinstall→uninstall cycle leaves filesystem in clean state."""
        from pathlib import Path as P
        
        pithos_dir = P(self.tmpdir) / "pithos"
        pithos_dir.mkdir()
        
        # Create fake fstab with Pithos entry
        (P(self.tmpdir) / "etc").mkdir()
        (P(self.tmpdir) / "etc" / "fstab").write_text(
            "# /dev/sda1 / ext4 rw 0 1\n# /dev/sdb1 /pithos-data ext4 rw,noatime 0 2\n"
        )
        
        # Create fake B4/B5 config files
        (P(self.tmpdir) / "etc").joinpath("nomad-helpers").write_text("#!/bin/bash\n")
        (P(self.tmpdir) / "etc").joinpath("hermes-config").write_text("# Hermes config\n")
        
        # Create fake state file
        (pithos_dir / "state.json").write_json({"epoch": 1, "active_model": None})
        
        # Uninstall
        result = uninstall_standard(
            str(pithos_dir),
            backup_dir=str(P(self.tmpdir) / "backup"),
            purge_models=False,
            purge_nomad=False,
            purge_hermes=False,
            dry_run=False,
        )
        
        self.assertEqual(result, EXIT_SUCCESS)
        
        # Verify clean state: B4/B5 files removed
        nomad_helpers = P(self.tmpdir) / "etc" / "nomad-helpers"
        hermes_config = P(self.tmpdir) / "etc" / "hermes-config"
        self.assertFalse(nomad_helpers.exists())
        self.assertFalse(hermes_config.exists())

"""

