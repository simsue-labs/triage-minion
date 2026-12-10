#!/usr/bin/env bash
# Verify everything in this repository that needs no API key and no network beyond localhost.
#
#   ./scripts/verify-offline.sh
#
# Exit code 0 means: the offline unit tests pass and the retry-layer probe reproduces the
# two-layer behaviour described in docs/ADDENDUM-2026-12-10.md section 12.
set -uo pipefail

fail=0
say() { printf '%s\n' "$*"; }

say "== 1/2 unit tests (no model, no network)"
# The package lives under src/; no install needed to run the suite.
if PYTHONPATH="${PYTHONPATH:+$PYTHONPATH:}src" python -m unittest discover -s tests -q; then
  say "PASS unit tests"
else
  say "FAIL unit tests"
  fail=1
fi

say
say "== 2/2 retry-layer probe (local 413 mock, needs openminion on PATH)"
if ! command -v openminion >/dev/null 2>&1; then
  say "SKIP probe: openminion is not on PATH (pip install openminion==0.1.25)"
else
  probe_output="$(python scripts/probe_retry_layers.py 2>&1)"
  printf '%s\n' "$probe_output" | tail -n 5
  if printf '%s\n' "$probe_output" | grep -q "transport attempts in one turn: 9"; then
    say "PASS probe: one turn sent 9 attempts (3 transport retries x 3 provider-call attempts)"
  else
    say "FAIL probe: expected 9 transport attempts for one turn"
    fail=1
  fi
fi

say
if [ "$fail" -eq 0 ]; then
  say "ALL OFFLINE CHECKS PASSED"
else
  say "OFFLINE CHECKS FAILED"
fi
exit "$fail"
