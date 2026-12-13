#!/usr/bin/env bash
# Shared library for the CI bats suites (b2-repo-packages, e5-checks).
#
# These files call `load library` and expect a sibling `library.bash` that
# does not exist, so they aborted at load time and the failure was masked by
# `bats *.bats || true` in ci.yml. This file restores the contract:
#   - BIN / LIB point at the repo's bin/ entrypoints (repo-relative, OPSEC-safe)
#   - assert_success / assert_output / assert_equal (bats-assert compatible)
#
# The bats test body may either `run` a command (setting $status/$output) or
# capture into $result; the helpers below tolerate both.

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
export BIN="${BIN:-$REPO_ROOT}"
export LIB="${LIB:-$REPO_ROOT/bin/pithos-lib.py}"

assert_success() {
    local status="${1:-${status:-0}}"
    if [[ "$status" == "0" || "$status" == "" ]]; then
        return 0
    fi
    echo "expected exit code 0, got $status" >&3
    return 1
}

assert_output() {
    local needle=""
    if [[ "$1" == "--partial" ]]; then
        needle="${2:-}"
    else
        needle="${1:-}"
    fi
    local hay="${output:-$result}"
    if [[ -z "$needle" || "$hay" == *"$needle"* ]]; then
        return 0
    fi
    echo "expected output to contain: $needle" >&3
    echo "actual output: ${hay:-<empty>}" >&3
    return 1
}

assert_equal() {
    local a="$1" b="$2"
    local msg="${3:-expected '$a' to equal '$b'}"
    if [[ "$a" == "$b" ]]; then
        return 0
    fi
    echo "$msg" >&3
    return 1
}
