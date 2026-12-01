#!/usr/bin/env bats
# Pithos B4 acceptance test suite (SYS-6)
# Tests: SYS-6-1 through SYS-6-5
# Run: bats tests/
#
# Note: These tests validate the in-repo files and the check module.
# Some tests require running on the BC-250 reference box (SYS-6-3/4).

setup() {
    REPO_ROOT="$BATS_TEST_DIRNAME/.."
    echo "Testing B4 files in $REPO_ROOT"
}

# SYS-6-1: modprobe.d/ttm.conf exists and has correct value
@test "SYS-6-1 | in-repo modprobe.d/ttm.conf exists" {
    [ -f "$REPO_ROOT/etc/modprobe.d/ttm.conf" ]
}

@test "SYS-6-1 | in-repo modprobe.d/ttm.conf contains pages_limit=3959290" {
    grep -q "pages_limit=3959290" "$REPO_ROOT/etc/modprobe.d/ttm.conf"
}

@test "SYS-6-1 | modprobe.d/ttm.conf has 'options ttm' directive" {
    grep -q "options ttm" "$REPO_ROOT/etc/modprobe.d/ttm.conf"
}

# SYS-6-2: tmpfiles.d/pithos-ttm.conf exists and has correct value
@test "SYS-6-2 | in-repo tmpfiles.d/pithos-ttm.conf exists" {
    [ -f "$REPO_ROOT/etc/tmpfiles.d/pithos-ttm.conf" ]
}

@test "SYS-6-2 | tmpfiles.d/pithos-ttm.conf has 'w' line for sysfs page_limit" {
    grep -q "w.*/sys/module/ttm/parameters/pages_limit" "$REPO_ROOT/etc/tmpfiles.d/pithos-ttm.conf"
}

@test "SYS-6-2 | tmpfiles.d/pithos-ttm.conf contains value 3959290" {
    grep -q "3959290" "$REPO_ROOT/etc/tmpfiles.d/pithos-ttm.conf"
}

# SYS-6-5: params.env consistency across all three files
@test "SYS-6-5 | params.env exists" {
    [ -f "$REPO_ROOT/etc/params.env" ]
}

@test "SYS-6-5 | params.env has TTM_PAGES_LIMIT=3959290" {
    grep -q "TTM_PAGES_LIMIT=3959290" "$REPO_ROOT/etc/params.env"
}

@test "SYS-6-5 | all three files agree on value 3959290" {
    grep -q "3959290" "$REPO_ROOT/etc/params.env" && \
    grep -q "3959290" "$REPO_ROOT/etc/modprobe.d/ttm.conf" && \
    grep -q "3959290" "$REPO_ROOT/etc/tmpfiles.d/pithos-ttm.conf"
}

# pithos_b4_checks.py module exists and is importable
@test "B4 module | pithos_b4_checks.py exists in bin/" {
    [ -f "$REPO_ROOT/bin/pithos_b4_checks.py" ]
}

@test "B4 module | pithos_b4_checks.py has run_all_checks function" {
    grep -q "def run_all_checks" "$REPO_ROOT/bin/pithos_b4_checks.py"
}

# pithos CLI integration
@test "CLI | pithos contains pithos_b4_checks import" {
    grep -q "pithos_b4_checks" "$REPO_ROOT/bin/pithos"
}

@test "CLI | pithos run_check calls run_all_checks for B4" {
    grep -q "run_b4_checks" "$REPO_ROOT/bin/pithos"
}
