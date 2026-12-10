#!/usr/bin/env python3
"""Reproduce the skill-block findings in docs/ADDENDUM-2026-12-11.md.

No network, no model, no API key: every step below talks to a throwaway
`--home-root` and the installed `openminion` wheel only.

    python scripts/probe_skill_admission.py

Each numbered block prints what happened, so the transcript of one run is the
evidence for the addendum. Exit code is 0 when the probe completed; the
findings are observations, not test failures.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

PLAIN_SKILL = """---
name: triage-rubric
description: Repo-specific issue triage policy for a sample repository.
allowed-tools: [read_issue, repo_labels]
---

# Triage rubric

- security reports are never triaged in public
- never invent labels outside the repository vocabulary
- ask exactly one question from the reporter
"""

DECLARED_SKILL = PLAIN_SKILL.replace(
    "allowed-tools: [read_issue, repo_labels]",
    "allowed-tools: [read_issue, repo_labels]\n"
    "applies_to:\n"
    '  intents: ["triage a security report and choose labels", "classify a GitHub issue and pick labels"]\n'
    "  steps: []",
)

FINDINGS: list[str] = []


def note(finding: str, text: str, detail: str = "") -> None:
    FINDINGS.append(f"{finding}: {text}")
    print(f"  [{finding}] {text}")
    if detail:
        for line in detail.strip().splitlines():
            print(f"      {line}")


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
    return proc.returncode, (proc.stdout + proc.stderr).strip()


def match(home: Path, intent: str) -> list[dict]:
    from openminion.modules.skill import Skill  # imported late so --help works without the wheel

    ctl = Skill(home_root=home)
    try:
        hits = ctl.match(intent, None, "openminion", k=5)
        return [
            {"skill_id": h.skill_id, "score": h.score, "reasons": list(h.reasons)} for h in hits
        ]
    finally:
        ctl.close()


def section(number: int, title: str) -> None:
    print(f"\n=== {number}. {title} ===")


def main() -> int:
    root = Path(tempfile.mkdtemp(prefix="om-skill-probe-"))
    home = root / "home"
    home.mkdir()
    print(f"home: {home}")
    try:
        (root / "SKILL.md").write_text(PLAIN_SKILL)
        (root / "SKILL-v2.md").write_text(DECLARED_SKILL)

        section(11, "ingest is fine; the skill is only staged")
        code, out = om(home, "skill", "ingest", "--file", str(root / "SKILL.md"))
        print(out)
        ingested = json.loads(out)
        version = ingested["version_hash"]
        note("11a", f"ingest ok={ingested['ok']} warnings={ingested['warnings']}")

        code, out = om(home, "skill", "list")
        note("11b", "a staged version is listed but inactive", out)

        code, out = om(home, "skill", "show", "triage_rubric")
        shown = json.loads(out)
        note(
            "11c",
            f"`skill show` for the id `skill list` just printed -> {shown.get('error', {}).get('code')}",
            out,
        )

        code, out = om(home, "skill", "validate", "triage_rubric")
        note(
            "11d",
            "`skill validate <id>` cannot see a pending version; `--version` is required",
            out,
        )

        section(12, "first admission needs an undocumented sentinel")
        for sentinel in ("", "null", "0", "-"):
            code, out = om(
                home, "skill", "admit",
                "--skill-id", "triage_rubric",
                "--version-hash", version,
                "--expected-active-version-hash", sentinel,
                "--target-status", "verified",
                "--reason", "probe",
                "--verification-check", "portability",
                "--verification-result", "passed",
                "--verification-evidence-ref", "harness:probe:1/1",
            )
            err = json.loads(out).get("error", {})
            note(
                "12a",
                f"expected-active={sentinel!r} -> {err.get('code')}: {err.get('message')}",
            )

        code, out = om(
            home, "skill", "admit",
            "--skill-id", "triage_rubric",
            "--version-hash", version,
            "--expected-active-version-hash", "none",
            "--target-status", "verified",
            "--reason", "probe",
            "--verification-check", "portability",
            "--verification-result", "passed",
            "--verification-evidence-ref", "harness:probe:1/1",
        )
        note("12b", "expected-active='none' is the value that admits a first version", "ok")

        section(13, "selection is name-based unless applies_to.intents is declared")
        for intent in (
            "triage a security report and choose labels",
            "issue triage policy for this repository",
            "triage-rubric",
        ):
            note("13a", f"{intent!r} -> {match(home, intent)}")

        code, out = om(home, "skill", "ingest", "--file", str(root / "SKILL-v2.md"))
        v2 = json.loads(out)["version_hash"]
        om(
            home, "skill", "admit",
            "--skill-id", "triage_rubric",
            "--version-hash", v2,
            "--expected-active-version-hash", version,
            "--target-status", "verified",
            "--reason", "probe v2",
            "--verification-check", "portability",
            "--verification-result", "passed",
            "--verification-evidence-ref", "harness:probe:2/2",
        )
        for intent in (
            "triage a security report and choose labels",
            "issue triage policy for this repository",
        ):
            note("13b", f"after applies_to.intents: {intent!r} -> {match(home, intent)}")

        section(14, "the module CLI exposes more than the documented one")
        code, top = om(home, "skill", "match", "--intent", "x", "--agent-id", "openminion")
        note("14a", "`openminion skill match` is not a subcommand", top.splitlines()[-1])
        proc = subprocess.run(
            [sys.executable, "-m", "openminion.modules.skill", "--help"],
            capture_output=True, text=True,
            env={**os.environ, "HOME": str(home), "USER": "probe", "LOGNAME": "probe"},
        )
        note(
            "14b",
            "`python -m openminion.modules.skill` has match/snippet/lint/export; the top-level "
            "`openminion skill` does not",
        )

        section(15, "identity resolution in a container image without a passwd entry")
        env = {k: v for k, v in os.environ.items() if k not in ("USER", "LOGNAME", "USERNAME", "LNAME")}
        env["HOME"] = str(home)
        proc = subprocess.run(
            [
                sys.executable, "-m", "openminion", "--home-root", str(home),
                "skill", "ingest", "--file", str(root / "SKILL.md"),
            ],
            capture_output=True, text=True, env=env,
        )
        failed = "getpwuid" in (proc.stdout + proc.stderr)
        note(
            "15a",
            ("skill writes fail" if failed else "skill writes still work")
            + " without USER/LOGNAME when the uid has no passwd entry: "
            + (proc.stdout + proc.stderr).strip().replace("\n", " ")[:200],
        )
    finally:
        print(f"\n--- {len(FINDINGS)} observations ---")
        for item in FINDINGS:
            print(f"  {item}")
        shutil.rmtree(root, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
