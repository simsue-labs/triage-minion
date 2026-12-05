# Findings log (raw notes, folded into docs later)

Environment: openminion 0.1.25 from PyPI, Python 3.12, Linux container.
Providers tried: Groq (free tier, `qwen/qwen3.8-27b`, `openai/gpt-oss-120b`), echo (no model).

## F1 — `Agent.run().text` carries a speaker prefix, so `output_type` never validates raw text

Repro (no model key needed):

```python
openminion config init --provider echo
from openminion import Agent
with Agent(name="probe") as a:
    r = a.run("hello")
print(repr(r.text))     # 'openminion: hello'
```

Source: `services/brain/post_execution/postprocess_response.py:_agent_response_from_postprocess`
builds `response_envelope_text = f"{agent_name}: {response_text}"` using the **default agent id
from config**, not the Agent instance's `name`. `api/agent.py` then reads `raw["body"]` into
`AgentRunResult.text`.

Impact:
- `output_type=` validation first calls `model_validate_json(reply_text)` (api/agent.py:260),
  which can never succeed because of the prefix; only the JSON-extractor fallback saves it.
- A caller that sets `name="probe"` or `agent_id="reviewer"` gets the *default* agent's name
  in its payload — mislabels logs and multi-agent output.
- Plain-text consumers (CLI-less apps, eval harnesses) must strip a presentation artifact.

Suggested fix: keep the body clean and put the speaker in metadata; let the channel formatter
add `name:` at delivery (console.py already renders `sender:`).

## F2 — Session ids containing `:` or `/` silently disable memory context

`session_id="triage-minion:openminion/openminion"` logs:
`memory.build_context_with_metadata failed ... error=invalid scope: 'session:triage-minion:openminion/openminion'`
and the turn proceeds without memory. No exception, no doctor finding.

## F3 — Groq tokens-per-minute exhaustion arrives as HTTP 413 and is not retried

`doctor --check-turn` fails with
`groq request failed with HTTP 413: Request too large ... on tokens per minu...`
The provider transport retry layer (docs/retry-and-redispatch.md) waits only when the provider
sends a `retry_after` fact, so a TPM 413 fails immediately and the error text is truncated
before the numbers ("on tokens per minu...").

## F4 — Task-entry can answer a one-shot SDK request with its clarify text

Message: `RespondDecision(reason_code="invalid_task_context_update")` → text
"I could not safely update the task conditions. Please restate the current task and its required conditions."
It becomes the turn's final reply. With `output_type` set it surfaces as
`AgentOutputValidationError: Invalid JSON ... input_value='openminion: I could not ...'`;
without it, the caller silently receives the question as the answer. Retrying sometimes passes.

## F5 — `AgentOutputValidationError` drops stats/run_id/session_id (already filed as #990)

Confirmed ourselves: when validation fails, `AgentRunResult` is never built, so billed tokens
are lost from the error. Filed upstream by a maintainer as openminion/openminion#990.

## F6 — `setup --provider ... --no-chat` writes `./.openminion/agents.json` (upstream #976)

Matches what we observed; documented there.

## F7 — Groq `openai/gpt-oss-120b` returns HTTP 400 "Failed to parse tool call arguments as JSON"

Provider-side failure on a single tool call; the turn dies. Switched to `qwen/qwen3.8-27b`,
which is stable for this load.
