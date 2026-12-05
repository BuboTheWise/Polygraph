#!/usr/bin/env bash

# Helper functions for E6 bats tests

# assert_true - Basic assertion helper
assert_true() {
    local condition="$1"
    local message="${2:-}"
    if [[ "$condition" == "True" ]]; then
        return 0
    else
        echo "[FAIL] $message" >&2
        return 1
    fi
}

# assert_gt - Greater than assertion  
assert_gt() {
    local num="$1"
    local threshold="$2"
    local message="${3:-}"
    
    if (( num > threshold )); then
        return 0
    else
        echo "[FAIL] $num is not greater than $threshold: $message" >&2
        return 1
    fi
}

# Helper function to check output contains expected text
assert_output_contains() {
    local expected="$1"
    [[ "$output" == *"$expected"* ]] && return 0 || return 1
}

# bats_load_safe - Load test helper (standard bats)
bats_load_safe() {
    # Already loaded by bats framework, skip this call if needed
    : 
}
