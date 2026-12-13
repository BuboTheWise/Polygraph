#!/usr/bin/env bats
# H2 Check Tests for Pithos JSON output (pithos check --json)
# Tests CHK-2: Valid JSON, and the counts add up.
#
# Convention (matches b2/e5 and ci.yml): BIN is the repo root; library.bash
# computes it from this file's location for local runs.
# Writes output to a temp file to avoid $output expansion issues.

load library

PITHOS="$BIN/bin/pithos"
TMPJSON="${BATS_TEST_TMPDIR:-/tmp}/h2_output.json"

@test "H01 - pithos check --json produces valid JSON" {
    python3 "$PITHOS" check --json > "$TMPJSON" 2>/dev/null || true
    python3 -c "
import json, sys
data = open(sys.argv[1]).read()
try:
    json.loads(data)
except Exception as e:
    print(f'FAIL: {e}')
    sys.exit(1)
print('Valid JSON')
" "$TMPJSON"
}

@test "H02 - JSON output contains required top-level keys" {
    python3 "$PITHOS" check --json > "$TMPJSON" 2>/dev/null || true
    python3 -c "
import json, sys
d = json.loads(open(sys.argv[1]).read())
for k in ('version', 'timestamp', 'checks', 'summary', 'exit_code'):
    assert k in d, f'missing key: {k}'
print('All keys present')
" "$TMPJSON"
}

@test "H03 - Summary counts add up (CHK-2)" {
    python3 "$PITHOS" check --json > "$TMPJSON" 2>/dev/null || true
    python3 -c "
import json, sys
d = json.loads(open(sys.argv[1]).read())
s = d['summary']
total = s['total']
computed = s['pass'] + s['fail'] + s['warn']
assert total == computed, f'total={total} but pass+fail+warn={computed}'
print(f'counts OK: total={total} P={s[\"pass\"]} F={s[\"fail\"]} W={s[\"warn\"]}')
" "$TMPJSON"
}

@test "H04 - JSON checks array is non-empty" {
    python3 "$PITHOS" check --json > "$TMPJSON" 2>/dev/null || true
    python3 -c "
import json, sys
d = json.loads(open(sys.argv[1]).read())
assert len(d['checks']) >= 1, f'checks array empty'
print(f'{len(d[\"checks\"])} checks')
" "$TMPJSON"
}

@test "H05 - Each check entry has required fields and valid status" {
    python3 "$PITHOS" check --json > "$TMPJSON" 2>/dev/null || true
    python3 -c "
import json, sys
d = json.loads(open(sys.argv[1]).read())
valid = ('PASS', 'FAIL', 'WARN')
for c in d['checks']:
    for f in ('name', 'category', 'status', 'message'):
        assert f in c, f'missing {f} in {c}'
    assert c['status'] in valid, f'invalid status: {c[\"status\"]}'
print('All entries valid')
" "$TMPJSON"
}

@test "H06 - exit_code matches summary" {
    python3 "$PITHOS" check --json > "$TMPJSON" 2>/dev/null || true
    python3 -c "
import json, sys
d = json.loads(open(sys.argv[1]).read())
s = d['summary']
ec = d['exit_code']
if s['fail'] > 0 or s['warn'] > 0:
    assert ec != 0, f'exit_code should be non-zero but got {ec}'
else:
    assert ec == 0, f'exit_code should be 0 but got {ec}'
print(f'exit_code={ec} OK')
" "$TMPJSON"
}

@test "H07 - All known check names appear" {
    python3 "$PITHOS" check --json > "$TMPJSON" 2>/dev/null || true
    python3 -c "
import json, sys
d = json.loads(open(sys.argv[1]).read())
names = [c['name'] for c in d['checks']]
assert 'PRE-1' in names, 'PRE-1 not in output'
assert 'D2-CONV' in names, 'D2-CONV not in output'
print(f'{len(names)} checks: {names}')
" "$TMPJSON"
}

@test "H08 - PASS/FAIL/WARN counts match actual check statuses" {
    python3 "$PITHOS" check --json > "$TMPJSON" 2>/dev/null || true
    python3 -c "
import json, sys
d = json.loads(open(sys.argv[1]).read())
s = d['summary']
counts = {'PASS': 0, 'FAIL': 0, 'WARN': 0}
for c in d['checks']:
    counts[c['status']] += 1
assert counts['PASS'] == s['pass'], f'PASS mismatch: {counts[\"PASS\"]} vs {s[\"pass\"]}'
assert counts['FAIL'] == s['fail'], f'FAIL mismatch: {counts[\"FAIL\"]} vs {s[\"fail\"]}'
assert counts['WARN'] == s['warn'], f'WARN mismatch: {counts[\"WARN\"]} vs {s[\"warn\"]}'
print(f'Match: P={counts[\"PASS\"]} F={counts[\"FAIL\"]} W={counts[\"WARN\"]}')
" "$TMPJSON"
}

@test "H09 - pithos check --json exits with JSON exit_code 4 on mixed state" {
    python3 "$PITHOS" check --json > "$TMPJSON" 2>/dev/null || true
    python3 -c "
import json, sys
d = json.loads(open(sys.argv[1]).read())
ec = d['exit_code']
assert ec == 4, f'expected exit_code=4 (mixed state) but got {ec}'
print(f'exit_code={ec} OK')
" "$TMPJSON"
}

@test "H10 - JSON schema version is 1.0" {
    python3 "$PITHOS" check --json > "$TMPJSON" 2>/dev/null || true
    python3 -c "
import json, sys
d = json.loads(open(sys.argv[1]).read())
assert d['version'] == '1.0', f'version={d[\"version\"]}'
print(f'version OK')
" "$TMPJSON"
}

@test "H11 - timestamp is ISO-8601 UTC" {
    python3 "$PITHOS" check --json > "$TMPJSON" 2>/dev/null || true
    python3 -c "
import json, sys
from datetime import datetime
d = json.loads(open(sys.argv[1]).read())
ts = d['timestamp']
assert ts.endswith('Z'), f'timestamp must end with Z: {ts}'
datetime.fromisoformat(ts.replace('Z', '+00:00'))
print(f'timestamp OK: {ts}')
" "$TMPJSON"
}
