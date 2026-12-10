#!/usr/bin/env python3
"""Probe: the tasks / schedule block (finding 16 in docs/ADDENDUM-2026-12-11.md).

The tasks block is the other building block TriageMinion does not use, so it is
exercised the same way as the skills probe: a throwaway home root, the `echo`
provider, no daemon, no model, no network, no API key.

What this prints, one line per observation:

  [16a] a one-shot in the past is created *active* and can never fire
  [16b] `--cron` help says "5-field", the parser accepts 6
  [16c] re-creating the same name and schedule returns the same id with deduped

Exit 0 when all three reproduce (that is the finding), 1 when the wheel no longer
behaves that way (the finding is fixed and the addendum needs an update).

    pip install openminion==0.1.25
    python scripts/probe_tasks_schedule.py
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

FINDINGS: list[str] = []


def section(number: int, title: str) -> None:
    print(f"\n=== {number}. {title} ===")


def note(finding: str, text: str, detail: str = "") -> None:
    FINDINGS.append(f"{finding}: {text}")
    print(f"  [{finding}] {text}")
    if detail:
        for line in detail.strip().splitlines():
            print(f"      {line}")


def clean(out: str) -> str:
    """Drop the logging lines the CLI writes before its answer."""
    keep = [
        line
        for line in out.splitlines()
        if " INFO " not in line and " WARNING " not in line and " DEBUG " not in line
    ]
    return "\n".join(keep).strip()


def om(home: Path, *args: str) -> tuple[int, str]:
    env = dict(os.environ)
    env["HOME"] = str(home)
    env.setdefault("USER", "probe")
    env.setdefault("LOGNAME", "probe")
    proc = subprocess.run(
        [sys.executable, "-m", "openminion", "--home-root", str(home), *args],
        capture_output=True,
        text=True,
        env=env,
    )
    return proc.returncode, clean(proc.stdout + proc.stderr)


def dig(obj, key, default=None):
    """Find key anywhere in a nested payload (the CLI wraps the answer in result/data)."""
    if isinstance(obj, dict):
        if key in obj:
            return obj[key]
        for value in obj.values():
            found = dig(value, key)
            if found is not None:
                return found
    elif isinstance(obj, list):
        for value in obj:
            found = dig(value, key)
            if found is not None:
                return found
    return default


def main() -> int:
    root = Path(tempfile.mkdtemp(prefix="om-task-probe-"))
    home = root / "home"
    home.mkdir()
    print(f"home: {home}")
    code, out = om(home, "config", "init", "--provider", "echo")
    if code != 0:
        print(out)
        print("the probe needs a config in the throwaway home; `config init` failed")
        return 2

    # 16a — a one-shot in the past is accepted as an active task
    section(16, "a one-shot in the past (--at 2020-01-01) is created active")
    code, out = om(
        home, "schedule", "create", "--instruction", "echo hi",
        "--at", "2020-01-01T00:00:00Z", "--name", "past-at", "--json",
    )
    created = {}
    try:
        created = json.loads(out)
        body = json.dumps({
            "ok": dig(created, "ok"),
            "task_id": dig(created, "task_id"),
            "schedule": dig(created, "schedule"),
            "scheduler": (dig(created, "scheduler") or {}).get("state"),
        })
    except json.JSONDecodeError:  # the wheel printed prose, not JSON
        body = out
    note("16a", f"create with a past --at returned code={code}", body)

    code, out = om(home, "tasks", "list")
    row = next((ln for ln in out.splitlines() if "past-at" in ln), "")
    if row.startswith("[active]") and "next=2020-01-01" in row:
        note("16a", "the task lists as [active] with next= in 2020 and last=-", row)
    else:
        note("16a", "the task did not list as an impossible active task", row or out)

    # 16b — the help says 5 fields, the parser takes 6
    section(16, "the --cron help says 5 fields; the parser accepts 5 or 6")
    code, out = om(home, "schedule", "create", "--help")
    help_line = next((ln for ln in out.splitlines() if "cron expression" in ln), "")
    code, out = om(
        home, "schedule", "create", "--instruction", "echo hi",
        "--cron", "*/5 * * * * *", "--name", "six-field", "--json",
    )
    accepted = "ok" in out and '"ok": true' in out
    note("16b", f"help says {help_line.strip()!r}; a 6-field expression returned code={code}", out[:400])
    if accepted:
        note("16b", "the six-field cron was accepted although the help documents five")

    # 16c — a repeat create is deduplicated, and says so without naming what it adopted
    section(16, "re-creating the same name and schedule is deduplicated")
    code, out = om(
        home, "schedule", "create", "--instruction", "echo hi",
        "--cron", "*/5 * * * *", "--name", "dedup-me", "--json",
    )
    first_id = ""
    try:
        first_id = dig(json.loads(out), "task_id") or ""
    except json.JSONDecodeError:
        pass
    code, out = om(
        home, "schedule", "create", "--instruction", "echo hi",
        "--cron", "*/5 * * * *", "--name", "dedup-me", "--json",
    )
    deduped = False
    same = False
    try:
        data = json.loads(out)
        deduped = bool(dig(data, "deduped"))
        same = bool(first_id) and dig(data, "task_id") == first_id
    except json.JSONDecodeError:
        pass
    note("16c", f"second create deduped={deduped}, same task id={same}", out[:400])

    print(f"\n--- {len(FINDINGS)} observations ---")
    for line in FINDINGS:
        print(f"  {line}")
    ok = (
        any(f.startswith("16a") and "[active]" in f for f in FINDINGS)
        and any("six-field cron was accepted" in f for f in FINDINGS)
        and any(f.startswith("16c") and "deduped=True" in f for f in FINDINGS)
    )
    verdict = (
        "the tasks block still behaves as documented"
        if ok
        else "the findings did not reproduce (fixed? update the addendum)"
    )
    print(f"RESULT: {'PASS' if ok else 'FAIL'} — {verdict}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
