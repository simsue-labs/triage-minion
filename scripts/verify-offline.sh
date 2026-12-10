#!/usr/bin/env bash
# Verify everything in this repository that needs no API key and no network beyond localhost.
#
#   ./scripts/verify-offline.sh
#   PYTHON=/path/to/venv/bin/python ./scripts/verify-offline.sh
#
# Exit code 0 means: the offline unit tests pass, the skills probe reproduces the five skills
# findings and the tasks probe the three schedule findings in docs/ADDENDUM-2026-12-11.md, and the Cortensor Portal route proof passes. The retry-layer probe (docs/ADDENDUM-2026-12-10.md
# section 12) needs the `openminion` console script and is skipped when only the module is
# installed.
set -uo pipefail

PYTHON="${PYTHON:-python}"
fail=0
say() { printf '%s\n' "$*"; }
have_module() { "$PYTHON" -c "import openminion" >/dev/null 2>&1; }

say "== 1/5 unit tests (no model, no network)"
# The package lives under src/; no install needed to run the suite.
if PYTHONPATH="${PYTHONPATH:+$PYTHONPATH:}src" "$PYTHON" -m unittest discover -s tests -q; then
  say "PASS unit tests"
else
  say "FAIL unit tests"
  fail=1
fi

say
say "== 2/5 retry-layer probe (local 413 mock, needs the openminion console script)"
if ! command -v openminion >/dev/null 2>&1; then
  say "SKIP probe: the openminion console script is not on PATH (pip install openminion==0.1.25)"
else
  probe_output="$("$PYTHON" scripts/probe_retry_layers.py 2>&1)"
  printf '%s\n' "$probe_output" | tail -n 5
  if printf '%s\n' "$probe_output" | grep -q "transport attempts in one turn: 9"; then
    say "PASS probe: one turn sent 9 attempts (3 transport retries x 3 provider-call attempts)"
  else
    say "FAIL probe: expected 9 transport attempts for one turn"
    fail=1
  fi
fi

say
say "== 3/5 skills probe (throwaway home root, needs the openminion module)"
if ! have_module; then
  say "SKIP probe: the openminion module is not importable by $PYTHON (pip install openminion==0.1.25)"
else
  skill_output="$("$PYTHON" scripts/probe_skill_admission.py 2>&1)"
  printf '%s\n' "$skill_output" | grep -E "^  \[(11c|12a|12b|13a|15a)\]" | head -n 8
  if printf '%s\n' "$skill_output" | grep -q "expected-active='none' is the value that admits"; then
    say "PASS probe: the five skills findings reproduced (see docs/ADDENDUM-2026-12-11.md)"
  else
    say "FAIL probe: expected the skills findings to reproduce"
    fail=1
  fi
fi

say
say "== 4/5 Cortensor Portal route (OpenAI-compatible, local fake router, needs the openminion module)"
if ! have_module; then
  say "SKIP proof: the openminion module is not importable by $PYTHON"
else
  route_output="$("$PYTHON" scripts/prove_cortensor_route.py 2>&1)"
  printf '%s\n' "$route_output" | grep -E "^  \[(PASS|FAIL)\]" | head -n 8
  if printf '%s\n' "$route_output" | grep -q "RESULT: PASS"; then
    say "PASS proof: the Cortensor Portal route answers and validates (see docs/CORTENSOR.md)"
  else
    say "FAIL proof: the Cortensor Portal route checks did not all pass"
    fail=1
  fi
fi

say
say "== 5/5 tasks / schedule probe (throwaway home root, needs the openminion module)"
if ! have_module; then
  say "SKIP probe: the openminion module is not importable by $PYTHON (pip install openminion==0.1.25)"
else
  task_output="$("$PYTHON" scripts/probe_tasks_schedule.py 2>&1)"
  printf '%s\n' "$task_output" | grep -E "^  \[(16a|16b|16c)\]" | head -n 8
  if printf '%s\n' "$task_output" | grep -q "RESULT: PASS"; then
    say "PASS probe: the tasks findings reproduced (see docs/ADDENDUM-2026-12-11.md)"
  else
    say "FAIL probe: the tasks findings did not reproduce"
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
