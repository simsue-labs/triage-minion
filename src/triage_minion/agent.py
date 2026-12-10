"""Agent construction and the retry-aware turn runner.

The interesting OpenMinion surface is here:

* ``Agent(..., output_type=...)``       structured, schema-validated verdicts
* ``Agent(..., tools=[...])``           read-only repository tools
* ``Agent(..., session_id=...)``        one durable session per repository
* ``subagent(parent, ...)``             a bounded duplicate-detective delegate
* ``agent.run(..., approval_callback=)`` the human-approval hook used by
  ``--apply-comments``
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass

from openminion import Agent, AgentOutputValidationError, ProviderError, subagent

from .models import DuplicateCheck, TriageVerdict
from .tools import TriageContext, build_tools

INSTRUCTIONS = """\
You are TriageMinion, an issue-triage assistant for a GitHub repository.
For the one issue you are given, produce a single triage verdict.

Rules:
- Judge only from the issue text you are given and from tool results.
- Use repo_labels before suggesting labels; suggest at most three labels that exist in that list.
- Use search_issues when the issue could be a repeat of an earlier report; put issue numbers
  you are reasonably sure of in possible_duplicates, otherwise leave it empty.
- needs_info is true when a maintainer could not act without asking the reporter something.
- severity: blocker = data loss, security, or breaks the main workflow for everyone;
  high = main workflow broken for some users; medium = workaround exists; low = cosmetic or question.
- Keep summary to one sentence a maintainer can paste into a weekly triage note.
- Reply with one JSON object and nothing else. Use exactly these keys:
  issue_number (int), category (str), severity (str), area (str), summary (str),
  needs_info (bool), missing_info_question (str), possible_duplicates (list of int),
  suggested_labels (list of str), confidence (float).
  Do not add other keys. Do not prefix the JSON with your name or any text.
"""


@dataclass
class TurnStats:
    issue_number: int
    llm_calls: int
    tool_calls: int
    input_tokens: int
    output_tokens: int
    duration_ms: int
    retries: int = 0


class TriageAgent:
    def __init__(
        self,
        *,
        ctx: TriageContext,
        config_path: str | None = None,
        model: str | None = None,
        session_id: str | None = None,
        use_tools: bool = True,
    ) -> None:
        self.ctx = ctx
        self.tools = build_tools(ctx)
        self.config_path = config_path
        self.model = model
        self.session_id = session_id or _session_id_for(ctx.repo)
        # The verdict turn gets the read-only tools unless the operator turns
        # them off: the model checks the real label vocabulary and searches for
        # earlier reports instead of guessing from what the prompt pasted in.
        # ``--no-tools`` reproduces the one-shot behaviour for cost comparisons.
        self.use_tools = use_tools

    def _agent(
        self,
        tools: list | None = None,
        session_id: str | None = None,
        output_type: type | None = TriageVerdict,
        instructions: str = INSTRUCTIONS,
    ) -> Agent:
        kwargs = {
            "name": "triage-minion",
            "instructions": instructions,
            "tools": self.tools if tools is None else tools,
            "session_id": session_id or self.session_id,
        }
        if output_type is not None:
            kwargs["output_type"] = output_type
        if self.model:
            kwargs["model"] = self.model
        if self.config_path:
            kwargs["config_path"] = self.config_path
        return Agent(**kwargs)

    def triage(self, issue_text: str, issue_number: int, retries: int = 2) -> tuple[TriageVerdict, TurnStats]:
        """Run one triage turn, backing off when the provider rate-limits us."""
        attempt = 0
        format_nudge = ""
        while True:
            started = time.monotonic()
            try:
                with self._agent(
                    tools=self.tools if self.use_tools else [],
                    session_id=f"{self.session_id}-{issue_number}",
                ) as agent:
                    result = agent.run(
                        "Triage this issue and return the JSON verdict.\n"
                        + format_nudge
                        + "\nRepository labels: "
                        + ", ".join(self.ctx.labels)
                        + "\n\n"
                        + issue_text,
                        timeout_seconds=300,
                    )
                verdict = result.output
                verdict.issue_number = issue_number  # the caller knows it; the model need not echo it
                stats = result.stats or {}
                turn = TurnStats(
                    issue_number=issue_number,
                    llm_calls=int(stats.get("llm_calls", 0) or 0),
                    tool_calls=int(stats.get("tool_calls", 0) or 0),
                    input_tokens=int(stats.get("input_tokens", 0) or 0),
                    output_tokens=int(stats.get("output_tokens", 0) or 0),
                    duration_ms=int(stats.get("duration_ms", (time.monotonic() - started) * 1000)),
                    retries=attempt,
                )
                return verdict, turn
            except AgentOutputValidationError as exc:
                # The provider returned prose around (or instead of) the JSON.
                # OpenMinion validates but does not ask a second time, and the
                # error drops stats/run_id, so the app salvages and retries.
                salvaged = _first_json_object(exc.raw_text)
                if salvaged is not None:
                    try:
                        verdict = TriageVerdict.model_validate(salvaged)
                        verdict.issue_number = issue_number
                        return verdict, TurnStats(
                            issue_number=issue_number,
                            llm_calls=0,
                            tool_calls=0,
                            input_tokens=0,
                            output_tokens=0,
                            duration_ms=int((time.monotonic() - started) * 1000),
                            retries=attempt,
                        )
                    except Exception:
                        pass
                attempt += 1
                if attempt > retries:
                    raise
                format_nudge = (
                    "Your previous reply was not a bare JSON object. "
                    "Reply now with exactly one JSON object and no other text.\n"
                )
            except ProviderError as exc:
                attempt += 1
                message = f"{exc.code} {exc.message}"
                rate_limited = "413" in message or "429" in message or "rate" in message.lower()
                if not rate_limited or attempt > retries:
                    raise
                # Groq reports tokens-per-minute exhaustion as HTTP 413, which the
                # 0.1 provider layer does not treat as a rate limit, so the app
                # waits out the window itself.
                time.sleep(62)

    def verify_duplicates(self, issue_text: str, candidates: list[int]) -> DuplicateCheck | None:
        """Bounded subagent: second opinion on suspected duplicates."""
        if not candidates:
            return None
        with self._agent() as parent:
            detective = subagent(
                parent,
                name="duplicate-detective",
                instructions=(
                    "You check whether a GitHub issue duplicates an earlier one. "
                    "Use search_issues to look at the candidate numbers. "
                    "Answer with JSON only: issue_number, duplicate_of (list of numbers), reasoning."
                ),
                tools=self.tools,
                output_type=DuplicateCheck,
                timeout_seconds=180,
            )
            result = detective.run(
                f"Candidate duplicates for this issue: {candidates}\n\n{issue_text}",
                timeout_seconds=180,
            )
            return result.output


def _session_id_for(repo: str) -> str:
    """Build a session id the memory layer accepts.

    ``session:owner/repo`` looked right but the memory adapter rejects ``:`` and
    ``/`` in a scope, logs a warning and silently continues without memory
    context. A flat, dash-separated id keeps the namespace valid.
    """
    safe = "".join(ch if ch.isalnum() or ch in "-_" else "-" for ch in repo)
    return f"triage-minion-{safe}"


def _first_json_object(text: str) -> dict | None:
    """Pull the first balanced JSON object out of a prose reply."""
    start = text.find("{")
    while start != -1:
        depth = 0
        for index in range(start, len(text)):
            char = text[index]
            if char == "{":
                depth += 1
            elif char == "}":
                depth -= 1
                if depth == 0:
                    chunk = text[start : index + 1]
                    try:
                        return json.loads(chunk)
                    except json.JSONDecodeError:
                        break
        start = text.find("{", start + 1)
    return None
