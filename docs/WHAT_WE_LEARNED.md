# What We Learned — actionable feedback for OpenMinion 0.1

From building **TriageMinion** on `openminion==0.1.25` (2026-12-05).
Every item below is reproducible with the commands shown. Nothing here needs a
paid key; the first one needs no model at all.

---

## If you fix five things (summary)

Reading order for a maintainer with ten minutes. Each line is a section below with a reproduction
and a suggested fix.

1. **Memory loses context silently when a session id falls outside the scope grammar** — a `/` or
   `:` in a natural `app:repo` id turns memory off with one WARNING and no error (§5, upstream #999).
   Either accept the id, or fail visibly.
2. **Skills cannot be reached by a paraphrase** — without `applies_to.intents` in front matter a
   skill is selectable only by its own name, and an unmatched intent returns `matches: []` with no
   reason (§13 in `ADDENDUM-2026-12-11.md`). Say why a match was empty; warn when a skill declares
   no intents.
3. **First admission needs an undocumented `none`** — every other value returns
   `SKILL_ACTIVE_VERSION_CONFLICT` claiming a concurrent change that never happened (§12 of the same
   addendum). Accept empty, name the sentinel in `admit --help`.
4. **A 413 is a rate limit reported as a request-size error** — the TPM message is truncated away
   and the turn retries (§7, upstream #1074). Keep the provider's status and the numbers.
5. **A one-shot `--at` in the past is created active and never fires** (§16 of the same addendum).
   Reject it, or create it expired with a note.

Everything else in this file is the same kind of finding: observed while building, with the
command that shows it.

---

## 1. `Agent.run().text` comes back with a speaker prefix, so `output_type` can never validate the raw text

**Repro (no API key):**

```bash
mkdir /tmp/echo && cd /tmp/echo
openminion config init --provider echo
python - <<'PY'
from openminion import Agent
with Agent(name="probe") as a:
    r = a.run("hello")
print(repr(r.text))      # -> 'openminion: hello'
PY
```

**Expected:** `r.text == 'hello'` (or `'probe: hello'` if a speaker prefix is
intended for an API caller).
**Actual:** `'openminion: hello'` — always the *default agent id from config*,
even when the `Agent` was constructed with `name="probe"`.

**Where:** `openminion/services/brain/post_execution/postprocess_response.py:276`.
Already tracked upstream as
[openminion/openminion#567](https://github.com/openminion/openminion/issues/567),
where the maintainers asked for a proposal before a fix, so this build did not
file a duplicate.

```python
default_agent_id = resolve_default_agent_id(self._config)
agent_name = self._config.agents[default_agent_id].name or default_agent_id
response_envelope_text = f"{agent_name}: {response_text}"
```

`openminion/api/agent.py:364` then reads that body into `AgentRunResult.text`.

**Impact**

1. `output_type=` validation calls `model_validate_json(reply_text)` first
   (`api/agent.py:260`); it can never succeed, so every structured call takes the
   extraction-fallback path. If a provider's answer is not a clean object, the
   prefix is the first thing that makes it "not JSON".
2. Multi-agent apps mislabel output: an `Agent(name="reviewer")` or
   `agent_id="reviewer"` still reports as the default agent.
3. Plain-text consumers (eval harnesses, loggers, our report writer) must strip a
   presentation artifact that they did not ask for.

**Suggested fix:** keep the body clean in the API envelope and carry the speaker
in `metadata`; the console/channel formatter already renders `sender:` at
delivery (`base/channel/console.py:25`). If the prefix must stay for channels,
strip it in `api/agent.py` before `_coerce_output` and expose the speaker name as
`result.metadata["agent_name"]`.

---

## 2. `/` in a `session_id` silently disables memory

```
WARNING openminion.memory.openminion.v2_adapter: memory.build_context_with_metadata failed
  agent_id=openminion session_id=triage-minion:openminion/openminion
  error=invalid scope: 'session:triage-minion:openminion/openminion'
```

`Agent(session_id="triage-minion:owner/repo")` runs, but without memory context,
and says nothing except a log line. Only `/` (and whitespace, `@`, non-ASCII) is
rejected: `:` is legal in a scope value, so `app:thing` keeps its memory and
`app:owner/repo` loses it. `owner/repo` is the natural way to name a session for
a repository tool, so most first projects will hit this.

Filed upstream as
[openminion/openminion#999](https://github.com/openminion/openminion/issues/999)
and fixed by [PR #1000](https://github.com/openminion/openminion/pull/1000)
(one `session_scope()` mapping; ids the grammar accepts are unchanged).

**Ask:** validate the session id at `Agent(...)` construction (raise with the
allowed pattern), or escape it into a valid scope. At minimum, surface it in
`doctor` and in the run metadata.

---

## 3. Rate limits are reported inconsistently, and one of them is truncated

Same provider (Groq), same day, two shapes:

| Model | Error |
| --- | --- |
| `qwen/qwen3.8-27b` | `RATE_LIMITED: … on tokens per day (TPD): Limit 20000...` (typed, full text) |
| `openai/gpt-oss-120b` | `PROVIDER_ERROR: … HTTP 413: Request too large … on tokens per minu...` |

The 413 is a tokens-per-minute limit, not an oversized request. Because it is
not a typed `RATE_LIMITED` and carries no `retry_after`, the transport retry
layer (documented in `docs/retry-and-redispatch.md`) returns it immediately; and
the message is cut before the numbers, so the operator cannot tell what the
limit is.

**Ask:** classify HTTP 413/429 from OpenAI-compatible providers as
`RATE_LIMITED`, keep the provider's full message (or at least its limit fields)
in `ProviderError.message`, and let one bounded wait-and-retry cover it. Our app
had to sleep 62 s itself on `"413" in message`.

---

## 4. A one-shot SDK request can come back as the task-entry clarify question

For a self-contained message (`"Triage this issue and return the JSON verdict."`)
the entry stage sometimes answers with its own fallback:

```
openminion: I could not safely update the task conditions.
Please restate the current task and its required conditions.
```

(reason code `invalid_task_context_update`, `modules/brain/loop/context/task_entry.py:173`)

That text becomes the turn's final reply. With `output_type` it surfaces as
`AgentOutputValidationError`; without it, the caller silently receives a
question as the answer. Retrying with a slightly different message usually
succeeds, which makes it look random.

**Ask:** when the entry update is invalid but the request is a single,
self-contained instruction, fall back to treating it as a verbatim objective
(the doc already allows a `verbatim` objective for first turns) instead of
answering with clarify. At minimum, mark it in
`result.metadata` (e.g. `respond_kind == "policy_clarify"`) so SDK callers can
retry without parsing prose.

---

## 5. `AgentOutputValidationError` throws away the billed turn

Already tracked upstream as
[openminion/openminion#990](https://github.com/openminion/openminion/issues/990);
we hit it on every failed structured call. `stats`, `run_id`, `session_id` and
`metadata` are all lost exactly when a developer needs them to debug the
schema — so a retry cannot even attribute its cost.

**Ask:** build `AgentRunResult` before coercion, or attach `run_id` / `stats` to
the exception.

---

## 6. Provider-level tool-call failures kill the turn

`openai/gpt-oss-120b` on Groq occasionally emits a tool-call argument that
Groq's own parser rejects:

```
PROVIDER_ERROR: … HTTP 400: Failed to parse tool call arguments as JSON
```

The agent loop has redispatch for *repeated* read calls, but nothing for a
single malformed tool call — the turn dies and the app has to start over with a
fresh session. For small/open models this is common enough to design around.

**Ask:** treat a provider "failed to parse tool call" as a retryable tool error
for the *model* (feed the failure back once), rather than a fatal provider error.

---

## 7. `doctor --check-turn` with limited providers

`doctor --check-turn` sends OpenMinion's full default preamble plus tool
catalogue. On an 8k-TPM free tier that is over the limit before the user says
anything, so the smoke test fails for a configuration that works fine for real,
scoped agents. Consider a `--check-turn-light` that sends the configured agent's
own tools only, and report the token count of the probe request.

---

## 8. Small ergonomics

- `setup --provider … --no-chat` writes `./.openminion/agents.json` while
  `getting-started` describes `~/.openminion/agents.json`; the Python SDK reads
  the project-scoped default. (Matches upstream
  [#976](https://github.com/openminion/openminion/issues/976).) It cost us one
  confusing run.
- The wheel installs `openminion` module but no console script in a plain venv
  (`python -m openminion` works); `pipx`/`uv` users are fine, plain `venv` users
  are not told why.
- `ProviderError.message` truncation (`"on tokens per minu..."`) hides the only
  actionable numbers; keep the tail, not only the head, of provider messages.

---

## For Cortensor specifically

- **Portal + tool calling:** the hosted gateway documents `/v1/chat/completions`
  as OpenAI-compatible but states tool/function calling is not exposed. A
  builder who follows the "Hosted Portal" path with an OpenMinion agent will
  find the model cannot call the tools that make the agent useful. If Portal is
  the encouraged path for this hackathon, saying "text-only on the compatibility
  route" up front saves a wasted integration.
- **A 5-line "known rough edges" list** next to the quick start (prefix on
  `text`, session-id charset, 413 classification) would have saved us the first
  hour.

*All findings from a real build; logs and artifacts are in `runs/` and
`docs/FINDINGS_RAW.md`.*
