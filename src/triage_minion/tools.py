"""OpenMinion tools exposed to the triage agent.

Every tool here is read-only: the agent inspects the repository, it never
changes it. Write-back (comments, labels) is a separate, approval-gated step
in ``cli.py`` so the demo can show OpenMinion's confirmation path.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from openminion import tool

from .github import GitHubClient


@dataclass
class TriageContext:
    client: GitHubClient
    repo: str
    labels: list[str]
    state_path: Path


def build_tools(ctx: TriageContext) -> list[Any]:
    @tool(min_scope="READ_ONLY", idempotent=True, name="repo_labels")
    def repo_labels() -> str:
        """Return the label vocabulary of the repository, comma separated."""
        return ", ".join(ctx.labels) if ctx.labels else "(no labels defined)"

    @tool(min_scope="READ_ONLY", idempotent=True, name="read_issue")
    def read_issue(number: int) -> str:
        """Read one issue in full (number is the GitHub issue number)."""
        for issue in ctx.client.open_issues(ctx.repo, limit=100):
            if issue.number == number:
                return issue.brief(body_chars=1500)
        return f"issue #{number} is not in the current open set"

    @tool(min_scope="READ_ONLY", idempotent=True, name="search_issues")
    def search_issues(query: str, limit: int = 5) -> str:
        """Search the repository's issues with a few keywords to find duplicates."""
        hits = ctx.client.search_issues(ctx.repo, query, limit=min(limit, 8))
        if not hits:
            return "no matching issues"
        return "\n\n".join(f"{i.brief(body_chars=240)}" for i in hits)

    @tool(min_scope="READ_ONLY", idempotent=True, name="prior_verdicts")
    def prior_verdicts(limit: int = 5) -> str:
        """Read the most recent triage verdicts stored by earlier runs (durable memory)."""
        if not ctx.state_path.exists():
            return "no earlier verdicts"
        rows = json.loads(ctx.state_path.read_text(encoding="utf-8"))
        recent = list(rows.values())[-max(1, min(limit, 10)):]
        return "\n".join(
            f"#{r['issue_number']} {r['verdict']['category']}/{r['verdict']['severity']} "
            f"labels={','.join(r['verdict'].get('suggested_labels', []))}"
            for r in recent
        )

    return [repo_labels, read_issue, search_issues, prior_verdicts]
