# Triage report — openminion/openminion

- run: `2026-12-05 04:29 UTC`
- model: `(configured agent default)`
- issues triaged: **2**
- write-backs: none (dry run)

| Issue | Category | Severity | Area | Needs info | Suggested labels |
| --- | --- | --- | --- | --- | --- |
| #990 `AgentOutputValidationError` drops the turn's `stats`, `run_id` and `session_id` | bug | high | unknown | no | bug, area:sdk, area:sessions |
| #979 tools: show the schema command on argument validation failures | feature | low | unknown | no | enhancement, area:tools, area:cli |

## #990 — `AgentOutputValidationError` drops the turn's `stats`, `run_id` and `session_id`

AgentOutputValidationError is raised from Agent._run_once before AgentRunResult is built, so the validated turn's stats, run_id, session_id, and metadata are discarded even though the provider already billed the work; the exception only carries raw_text and validation_error.

- severity: **high** / category: bug / area: unknown / confidence: 0.50
- suspected duplicates: none

_run cost: 3 model calls, 0 tool calls, 7141+546 tokens, 43255 ms, 1 TPM retries_

## #979 — tools: show the schema command on argument validation failures

Enhancement to print the existing `openminion tools schema <tool>` command in human-facing output (tools run stderr, TUI tool row, and openminion run text) only when the reason is tool_arg_validation_failed, leaving model-facing errors and public schemas unchanged.

- severity: **low** / category: feature / area: unknown / confidence: 0.90
- suspected duplicates: none

_run cost: 2 model calls, 0 tool calls, 5636+451 tokens, 42672 ms, 1 TPM retries_

