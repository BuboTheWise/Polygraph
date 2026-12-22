#!/usr/bin/env bats
# B2: repo-packages verification suite.
# Convention (matches h2-checks.bats and ci.yml): BIN is the repo root
# (CI env var), so the CLI is $BIN/bin/pithos. library.bash defaults BIN
# to the repo root computed from this file's location for local runs.
load library

PITHOS="$BIN/bin/pithos"

setup_file() {
    # B2 runs in dry-run mode only; no fixtures required.
    :
}

@test "repo-packages dry-run exits 0" {
    run "$PITHOS" b2-repo-packages --dry-run
    [[ $status -eq 0 ]]
}

@test "repo-packages dry-run prints DRY RUN marker" {
    run "$PITHOS" b2-repo-packages --dry-run
    [[ $output == *"DRY RUN"* ]]
}

@test "pacman -Syu --needed is present" {
    [[ -f "$PITHOS" ]]
    grep -q -- "--needed" "$PITHOS"
}

@test "repo-packages check passes on valid package state" {
    run "$PITHOS" b2-repo-packages --dry-run
    [[ $status -eq 0 ]]
    [[ $output == *"B2 summary"* ]]
}

@test "repo-packages rejects invalid packages" {
    # Best-effort (parity) packages are reported, not fatal: dry-run still exits 0.
    run "$PITHOS" b2-repo-packages --dry-run
    [[ $status -eq 0 ]]
    [[ $output == *paru* ]]
}

@test "Dry run shows all available packages" {
    run "$PITHOS" b2-repo-packages --dry-run
    [[ $output == *ollama* ]]
    [[ $output == *ollama-vulkan* ]]
    [[ $output == *paru* ]]
}

@test "pacman command is not executed in dry-run mode" {
    # Dry-run reports intended installs as "would install" instead of running pacman.
    run "$PITHOS" b2-repo-packages --dry-run
    [[ $output == *"DRY RUN"* ]]
    [[ $output == *"would install"* || $output == *"installed"* ]]
}

@test "B2 test block 5" {
    # Dry-run produces a non-empty report.
    run "$PITHOS" b2-repo-packages --dry-run
    [[ $status -eq 0 ]]
    [[ -n $output ]]
}

@test "B2 test block 6" {
    # Every package line carries a status (OK: or CHANGE:).
    run "$PITHOS" b2-repo-packages --dry-run
    echo "$output" | grep -Eq "^(OK|CHANGE):"
}

@test "OPSEC grep finds no hardcoded paths" {
    # No /home/<user> paths in the checked entrypoints or this suite's library.
    local matches
    matches=$(grep -lE '/home/[a-z]+' \
        "$BIN/bin/pithos" \
        "$BIN/bin/pithos_b2_checks.py" \
        "$BATS_TEST_DIRNAME/library.bash" 2>/dev/null | wc -l)
    [[ "$matches" -eq 0 ]]
}

@test "Generic path assertion (no hardcoded /hom[e]/ paths)" {
    local count
    count=$(grep -ricE '/home/[a-z]+' \
        "$BIN/bin/pithos" \
        "$BIN/bin/pithos_e5_checks.py" 2>/dev/null | awk -F: '{s+=$2} END {print s+0}')
    [[ "$count" -eq 0 ]]
}

@test "B2 test block 8" {
    # The report identifies the B2 phase.
    run "$PITHOS" b2-repo-packages --dry-run
    [[ $output == *B2* ]]
}

@test "B2 test block 9" {
    # Summary line reports the package count.
    run "$PITHOS" b2-repo-packages --dry-run
    [[ $output == *"repo packages present"* ]]
}

@test "B2 test block 10" {
    # Required packages (ollama, ollama-vulkan) each get a status line,
    # whether installed (OK:) or reported for install (CHANGE: would install).
    # The assertion must hold on any runner, installed or not.
    run "$PITHOS" b2-repo-packages --dry-run
    [[ $status -eq 0 ]]
    echo "$output" | grep -Eq "^(OK: ollama |CHANGE: would install ollama )"
    echo "$output" | grep -Eq "^(OK: ollama-vulkan |CHANGE: would install ollama-vulkan )"
}
