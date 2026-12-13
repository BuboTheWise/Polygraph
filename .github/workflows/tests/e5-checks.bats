#!/usr/bin/env bats
# E5: NOM-6 service verification suite.
# Convention (matches h2-checks.bats and ci.yml): BIN is the repo root
# (CI env var), so the CLI is $BIN/bin/pithos. library.bash defaults BIN
# to the repo root computed from this file's location for local runs.
load library

PITHOS="$BIN/bin/pithos"

setup_file() {
    # E5 verifies the declared NOM-6 service set; no fixtures required.
    :
}

@test "NOM-6 has required services" {
    run "$PITHOS" pithos-e5-check
    [[ $status -eq 0 ]]
    for svc in pithos/admin mysql redis dozzle disk-collector; do
        [[ $output == *"$svc"* ]]
    done
}

@test "Each NOM-6 service is checked independently" {
    # Every service gets its own status line.
    run "$PITHOS" pithos-e5-check
    for svc in pithos/admin mysql redis dozzle disk-collector; do
        echo "$output" | grep -q "^${svc}:" || return 1
    done
}

@test "NOM-6 service check passes with valid configuration" {
    run "$PITHOS" pithos-e5-check
    echo "$output" | grep -q "PASS"
}

@test "OPSEC paths are repo-relative" {
    # No /home/<user> paths in the checked entrypoints or this suite's library.
    local count
    count=$(grep -ricE '/home/[a-z]+' \
        "$BIN/bin/pithos" \
        "$BIN/bin/pithos_e5_checks.py" \
        "$BATS_TEST_DIRNAME/library.bash" 2>/dev/null | awk -F: '{s+=$2} END {print s+0}')
    [[ "$count" -eq 0 ]]
}

@test "Additional E5 test block 1" {
    # pithos-e5-check exits 0.
    run "$PITHOS" pithos-e5-check
    [[ $status -eq 0 ]]
}

@test "Additional E5 test block 2" {
    # A summary line reports the declared-service count.
    run "$PITHOS" pithos-e5-check
    [[ $output == *"NOM-6 services declared"* ]]
}

@test "Additional E5 test block 3" {
    # pithos/admin service is reported.
    run "$PITHOS" pithos-e5-check
    echo "$output" | grep -q "^pithos/admin:"
}

@test "Additional E5 test block 4" {
    # mysql service is reported.
    run "$PITHOS" pithos-e5-check
    echo "$output" | grep -q "^mysql:"
}

@test "Additional E5 test block 5" {
    # redis service is reported.
    run "$PITHOS" pithos-e5-check
    echo "$output" | grep -q "^redis:"
}

@test "Additional E5 test block 6" {
    # dozzle service is reported.
    run "$PITHOS" pithos-e5-check
    echo "$output" | grep -q "^dozzle:"
}

@test "Additional E5 test block 7" {
    # disk-collector service is reported.
    run "$PITHOS" pithos-e5-check
    echo "$output" | grep -q "^disk-collector:"
}
