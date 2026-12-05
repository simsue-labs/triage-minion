# Triage report — openminion/openminion

- run: `2026-12-05 04:24 UTC`
- model: `(configured agent default)`
- issues triaged: **1**
- write-backs: none (dry run)

| Issue | Category | Severity | Area | Needs info | Suggested labels |
| --- | --- | --- | --- | --- | --- |
| #990 `AgentOutputValidationError` drops the turn's `stats`, `run_id` and `session_id` | unknown | major | unknown | no | — |

## #990 — `AgentOutputValidationError` drops the turn's `stats`, `run_id` and `session_id`

Agent._run_once coerces output before building AgentRunResult, so a failed output_type validation raises an exception carrying only raw_text and validation_error, losing the billed turn's stats, run_id, session_id and metadata.

- severity: **major** / category: unknown / area: unknown / confidence: 0.50
- suspected duplicates: none

_run cost: 3 model calls, 0 tool calls, 7151+483 tokens, 55542 ms, 2 TPM retries_

