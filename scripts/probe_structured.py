"""Probe: how often does a one-shot structured turn come back as the task-entry clarify message?

Finding #17 in docs/ADDENDUM-2026-12-11.md is the measurement this script produces: which
tool list the payload carries with and without output_type, and whether a tool call comes back.
"""
from __future__ import annotations

import sys

from openminion import Agent, AgentOutputValidationError, tool

from triage_minion.models import TriageVerdict


@tool(min_scope="READ_ONLY", idempotent=True, name="repo_labels")
def repo_labels() -> str:
    """Return the label vocabulary."""
    return "bug, enhancement, documentation, question, good first issue"


ISSUE = """#990 [bug] OpenMinion 0.1.25
title: AgentOutputValidationError drops the turn's stats and run_id
body: When structured output validation fails, the raised error does not carry the run stats, so a caller cannot log cost. Expected: stats available on the error. Actual: only raw_text."""


def main() -> int:
    variant = sys.argv[1] if len(sys.argv) > 1 else "a"
    prompts = {
        "a": "Triage this issue and return the JSON verdict.\n\n",
        "b": "Return one JSON object that triages this GitHub issue.\n\n",
        "c": "Fill the triage schema for this GitHub issue. Output JSON only.\n\n",
    }
    text = prompts[variant] + ISSUE
    for attempt in range(1, 4):
        try:
            with Agent(
                name="probe",
                instructions="Reply with a bare JSON object matching the schema. No prose.",
                tools=[repo_labels],
                output_type=TriageVerdict,
                session_id=f"probe-{variant}-{attempt}",
            ) as agent:
                result = agent.run(text, timeout_seconds=240)
            print(f"[{variant} #{attempt}] OK {result.output.model_dump_json()[:200]}")
            return 0
        except AgentOutputValidationError as exc:
            print(f"[{variant} #{attempt}] INVALID {exc.raw_text[:160]!r}")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
