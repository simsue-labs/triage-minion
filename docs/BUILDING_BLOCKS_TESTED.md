# Building Blocks Tested

Project: **TriageMinion** — GitHub issue-triage agent
SDK: `openminion` **0.1.25** (PyPI wheel), Python 3.12, Linux (2 vCPU, 2 GB)
Models: Groq free tier (`qwen/qwen3.8-27b`, `openai/gpt-oss-20b`, `openai/gpt-oss-120b`), `echo` provider for credential-free checks
Date: 2026-12-05

Each block lists what we exercised, what worked, and what did not. Exact
messages and repros are in [`WHAT_WE_LEARNED.md`](WHAT_WE_LEARNED.md) and
[`FINDINGS_RAW.md`](FINDINGS_RAW.md).

## 1. Agent execution (Python SDK)

**Used:** `Agent(...)` as a context manager, `agent.run(message, timeout_seconds=…)`,
`AgentRunResult` (`.text`, `.output`, `.run_id`, `.session_id`, `.stats`).

**Worked:** the turn loop is genuinely usable from a plain script — no daemon, no
server. `result.stats` gave us per-turn `llm_calls`, `tool_calls`,
`input_tokens`, `output_tokens` and `duration_ms`, which is what the report's
cost line is built from. Timeouts are honoured, and `ProviderError` /
`AgentOutputValidationError` are typed and catchable.

**Rough:** the agent's reply is delivered with a speaker prefix baked in —
`Agent.run().text` returns `"openminion: hello"` with the **echo** provider (see
§7). A three-call turn against a small model also spends ~2.4k prompt tokens per
call before the user's own content, so a free-tier provider runs out of TPM
quickly.

## 2. Structured output

**Used:** `Agent(output_type=TriageVerdict)` with a pydantic schema (10 fields,
aliases, defaults).

**Worked:** when the model answered with a JSON object, validation and
`result.output` behaved as documented; the schema was a good forcing function
for "one verdict per issue".

**Rough:** validation never succeeds on the raw text (`model_validate_json`
first, then a JSON-extraction fallback). In practice, every verdict came back
with a leading `openminion: ` so only the extractor saved it. When the model
answered with prose instead of JSON — or with the task-entry clarify text — the
turn failed with `AgentOutputValidationError`, **and that error carries neither
`stats` nor `run_id`**, so the tokens we had just paid for disappear from any
cost accounting (upstream issue
[#990](https://github.com/openminion/openminion/issues/990) describes the same
loss). Our app had to salvage JSON from `exc.raw_text` and re-ask.

## 3. Tools

**Used:** `@tool(min_scope="READ_ONLY", idempotent=True)` for `repo_labels`,
`read_issue`, `search_issues`, `prior_verdicts`, bound to one repository through
a closure.

**Worked:** decorating a closure works, the tool name/description reach the
model, and read-only tools run without a confirmation prompt. Tool call counts
appear in `result.stats["tool_calls"]`.

**Rough:** on Groq's `openai/gpt-oss-120b`, a single malformed tool-call
argument aborts the whole turn with
`PROVIDER_ERROR: ... HTTP 400: Failed to parse tool call arguments as JSON`.
There is no way for the app to catch the tool-level failure and let the model
retry — the turn is gone. We removed tools from the per-issue turn (the label
vocabulary is passed in the prompt instead) to keep the workflow reliable on a
small model, and kept tools where they earn their cost: the duplicate-detective
subagent.

## 4. Permissions and human approval

**Used:** a `@tool(dangerous=True)` write tool (`post_triage_comment`) plus
`agent.run(..., approval_callback=…)` with three operator modes
(`ask` / `allow` / `deny`).

**Worked:** the policy layer stops before the write and hands the exact tool
name, arguments and approval id to the callback; `deny` returns
"Confirmation denied. The action was not run." and nothing is sent. This is the
single most useful block for an agent that touches the outside world.

**Rough:** the callback receives a string-keyed dict, so an app that wants to
render a diff or a preview has to re-format it; and the pause only exists for
tools the model actually calls. If the model decides not to call the write tool,
the operator is never asked, so an application-level "apply" intent still needs
its own gate.

## 5. Sessions and memory

**Used:** `Agent(session_id=…)`, one durable session per repository/issue; the
runtime's own memory store (`memctl list`, `.openminion/memory`).

**Worked:** re-running with the same session id keeps context, which is how the
agent could answer "what did we decide about #990 last run".

**Rough (important):** a `session_id` containing `:` or `/` — e.g.
`triage-minion:owner/repo` — makes the memory adapter reject the scope:

```
WARNING openminion.memory.openminion.v2_adapter: memory.build_context_with_metadata failed
agent_id=openminion session_id=triage-minion:openminion/openminion
error=invalid scope: 'session:triage-minion:openminion/openminion'
```

The turn still runs, silently without memory context. There is no error, no
`doctor` finding, and no hint that the natural `app:repo` naming breaks memory.
We switched to flat dash-separated ids. Session history also accumulates: after
a few turns in one session, a small model started echoing earlier tool-call
shapes, so we now scope the session per issue.

## 6. Delegation (subagents and handoffs)

**Used:** `subagent(parent, name="duplicate-detective", tools=…,
output_type=DuplicateCheck, timeout_seconds=180)` for a bounded second opinion,
inside a `try/except` so delegation can never break the main run.

**Worked:** the child inherits the parent runtime, is deadline-bounded, and its
typed result comes back to the caller.

**Rough:** handoffs pause for confirmation by default (documented, and correct),
but the pause is only resolvable on the same thread, which is awkward in a batch
job. We deliberately used `subagent` rather than `Handoff` for a background
workflow.

## 7. Diagnostics

**Used:** `openminion doctor --check-turn` (with `--json`), `openminion setup
--list-providers`, `openminion --version`, per-run manifests.

**Worked:** `doctor` is a strong onboarding surface: 27 checks, PASS/WARN/FAIL,
remediation lines, and `--json` for CI. The `security.*` checks (gateway bind,
channel authenticity, world-writable config) are more than we expected.

**Rough:** the first `doctor --check-turn` failed with `HTTP 413: Request too
large … on tokens per minu...` — a Groq TPM limit reported as a 413, with the
numbers cut off by the SDK's own truncation. A fresh user reads that as "my
request is too big", not "you are rate limited for 60 seconds".

## 8. Providers (Cortensor Portal vs. OpenAI-compatible)
**Used:** `openminion setup --provider groq --model …`; `setup --list-providers`.

**Notes for Cortensor:** the provider catalogue has `cortensor-portal`
(OpenAI-compatible). We could not test it: Portal access is coordinated per
builder and, per Cortensor's own docs, tool/function calling is **not** exposed
on the hosted compatibility routes. An agent like this one needs tool calls, so
Portal would currently be a text-only model behind our tools rather than a
tool-calling model — worth knowing before a builder plans around it.

## 9. Skills (authoring, admission, selection)

**Used:** `openminion skill ingest / admit / list / show / validate / test`, the module CLI
`python -m openminion.modules.skill match|snippet`, and `SkillPackage.applies_to`. Full repro:
[`ADDENDUM-2026-12-11.md`](ADDENDUM-2026-12-11.md) and `scripts/probe_skill_admission.py`.

**Worked:** the authouring format is plain Markdown plus front matter, `ingest` reports what it
staged, and the admission record keeps who admitted what, with which check and which evidence —
governance we did not expect from a 0.1 SDK. `skill test` gives a portable-conformance verdict
and a `harness:<path>:n/n` ref that admission accepts as evidence.

**Rough:** five rough edges, all reproduced in one script run. A staged version is `NOT_FOUND`
to `show`/`validate` while `list` prints it; the first `admit` only accepts the undocumented
sentinel `none` and otherwise claims a concurrent change; selection is name-based unless
`applies_to.intents` is declared, and an unmatched intent returns `matches: []` with no reason;
`match` itself is missing from the documented `openminion skill` surface; and a container whose
uid has no passwd entry cannot write skills at all (`UNKNOWN: 'getpwuid(): uid not found'`).

## 10. Tasks (scheduled tasks)

**Used:** `openminion schedule create|status` with `--cron`, `--every-ms` and `--at`;
`openminion tasks list`; the `task.schedule` tool contract it resolves through.

**Worked:** the schedule is validated and the failure is typed ("Invalid schedule: cron expr must
have 5 or 6 fields", exit 1). A create reports the task id, schedule, dedup flag and the
scheduler's live state — `unreachable` with `reason: daemon_unreachable`, the check command and
"runs will only execute while the OpenMinion daemon is running" — which is the failure a scheduled
job usually hides until the first missed run.

**Rough:** a one-shot `--at` in the past is accepted as an **active** task (`next` six years
behind, `last=-`) and never fires; the `--cron` help says 5 fields while the parser accepts 5 or
6; `deduped: true` does not say what it adopted. Detail in
[`ADDENDUM-2026-12-11.md`](ADDENDUM-2026-12-11.md) §16.

## Summary

| Block | Exercised | Verdict |
| --- | --- | --- |
| Agent execution + stats | yes | solid |
| Structured output | yes | works, but prefix + no-retry + lost stats |
| Tools | yes | good API; provider-level tool-call failures are fatal |
| Permissions / approval | yes | excellent gate |
| Sessions / memory | yes | silent failure on `:`/`/` in session ids |
| Delegation | yes | usable, deadline-bounded |
| Diagnostics | yes | best-in-class onboarding, misleading on 413 |
| Providers | partly | Portal not testable without access |
| Skills | yes | strong governance model, hard to discover: sentinel `none`, name-based selection, two CLIs |
| Tasks (scheduled) | yes | honest scheduler-state reporting; past one-shot accepted as active |
