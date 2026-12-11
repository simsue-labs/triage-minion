# Submission — Cortensor Hackathon #5 (INC-016)

**Project:** TriageMinion — a repeatable GitHub issue-triage agent
**Repository:** https://github.com/simsue-labs/triage-minion
**DoraHacks submission:** https://dorahacks.io/build/53288 (submitted 2026-12-05, Under Review)
**Demo video (2 min 30 s):** `demo/video/triage-minion-demo.mp4` in the repository
**SDK:** `openminion==0.1.25` (Python 3.11+) · **License:** MIT
**Built:** 2026-12-05 · **Deadline:** 2026-12-19 07:59 UTC

## What it is

TriageMinion reads the newest open issues of a GitHub repository and produces one
structured triage verdict per issue: category, severity, subsystem, a one-line
summary a maintainer can paste into a weekly note, suggested labels from the
repository's own vocabulary, suspected duplicates, and the single question to ask
the reporter. It writes a Markdown report, a JSONL file, and a manifest with the
token cost of the run. A second run only triages what changed.

Run it:

```bash
pip install -e .
openminion setup --provider groq --model openai/gpt-oss-20b --no-chat
python -m triage_minion.cli --repo openminion/openminion --limit 3
```

## How the OpenMinion SDK is used

| Where | SDK surface |
| --- | --- |
| `agent.py` | `Agent(instructions=…, tools=…, output_type=TriageVerdict, session_id=…)` and `agent.run(…, timeout_seconds=…)` |
| `models.py` | pydantic schema handed to `output_type` for schema-validated verdicts |
| `tools.py` | `@tool(min_scope="READ_ONLY", idempotent=True)` functions bound to one repository |
| `agent.py::verify_duplicates` | `subagent(parent, name="duplicate-detective", timeout_seconds=180)` for a bounded second opinion |
| `cli.py::publish_turn` | `@tool(dangerous=True)` write tool + `agent.run(approval_callback=…)` operator gate |
| `cli.py` | `AgentRunResult.stats` for the per-issue cost line; durable state for idempotency |
| `docs/` | `openminion doctor --check-turn --json` used throughout for diagnostics |

## Working example and evidence

Real model-backed runs against `openminion/openminion`, 2026-12-05, free-tier
Groq provider (`qwen/qwen3.8-27b`, `openai/gpt-oss-20b`):

- `runs/20261205T042622Z/report.md` — issues #990 and #979 triaged, 2 and 3 model
  calls, ~43 s per issue, verdicts with real labels.
- `runs/20261205T044946Z/report.md` — idempotent re-run: 3 issues skipped, #973
  triaged (`bug/blocker`, `area:sdk`).
- `runs/state.json` — the `repo#issue → updated_at` map that makes the workflow
  repeatable.

The demo video walks through a real run, the report it produced, the idempotent
second run, and the three highest-value SDK findings.

## Submission checklist

- [x] Public source repository with README, setup and run instructions
- [x] Short explanation of the OpenMinion SDK workflow (above and in README)
- [x] One working example with real run artifacts in `runs/`
- [x] 1–5 minute demo video (`demo/video/triage-minion-demo.mp4`, 2:30)
- [x] `docs/BUILDING_BLOCKS_TESTED.md` — nine building blocks (the ninth is skills), what worked, what did not
- [x] `docs/WHAT_WE_LEARNED.md` — eight reproducible findings with file references
- [x] Pull request to the dedicated Hackathon #5 repository — the repository URL
      has not been published on the hackathon page as of 2026-12-05; the submission
      went in through DoraHacks (https://dorahacks.io/build/53288) and this document
      is written to be pasted into that PR unchanged once the repository exists.
- [x] Upstream bug report and fix PR — [openminion/openminion#999](https://github.com/openminion/openminion/issues/999)
      and [PR openminion/openminion#1000](https://github.com/openminion/openminion/pull/1000).
      The `Agent.run().text` prefix from finding 1 is already tracked upstream as
      [openminion/openminion#567](https://github.com/openminion/openminion/issues/567), so the
      filed report covers finding 2 (session ids that cannot form a memory scope).

## Findings summary (detail in `docs/WHAT_WE_LEARNED.md`)

1. `Agent.run().text` carries a `"<default agent name>: "` speaker prefix, so
   `output_type` can never validate the raw text and multi-agent output is
   mislabelled. Reproducible with the `echo` provider, no API key. Already
   tracked upstream as [openminion/openminion#567](https://github.com/openminion/openminion/issues/567).
2. A `session_id` containing `/` (only `/`; `:` is legal in a scope value)
   silently disables memory context (`invalid scope` warning only). Filed as
   [openminion/openminion#999](https://github.com/openminion/openminion/issues/999),
   fixed by [PR #1000](https://github.com/openminion/openminion/pull/1000).
3. Provider rate limits are inconsistent: a tokens-per-minute limit arrives as
   HTTP 413 with the numbers truncated, while a tokens-per-day limit is a typed
   `RATE_LIMITED`.
4. A self-contained SDK request can be answered with the task-entry clarify text
   ("I could not safely update the task conditions…"), which is fatal for
   structured output and silent for text callers.
5. Confirmed upstream #990: `AgentOutputValidationError` discards the billed
   turn's `stats`, `run_id` and `session_id`.
6. Groq `gpt-oss-120b` tool-call argument parse failures abort the turn with no
   model-visible retry.
7. `doctor --check-turn` uses the full default preamble, which exceeds an
   8k-TPM free tier before the user's prompt is even added.
8. Cortensor Portal's hosted compatibility routes do not expose tool calling,
   which limits the "encouraged hosted path" for tool-using agents.

## Follow-up session, 2026-12-10 (same wheel: configuration and retry layers)

9. `config init` writes a project-scoped config without saying so: it prints the path, never the
   scope word, while the README describes `~/.openminion/agents.json`.
10. An unsupported key under `agents.<id>` is dropped silently — no warning, and the effective
    state is identical to omitting the key. The supported per-agent model key is
    `provider_config_overrides.model`, and no documentation or shipped example promises the shorter
    `agents.<id>.model` spelling. Filed as
    [openminion/openminion#1075](https://github.com/openminion/openminion/issues/1075) and corrected
    there after maintainer triage: the first report framed it as a broken documented feature, which
    it is not. Two measured gaps remain — the silent drop, and a wrong value type on a supported key
    (`provider: 123`) escaping as `AttributeError: 'int' object has no attribute 'strip'` instead of
    `ConfigError`. No patch was opened: the maintainer asked for a bounded proposal through the
    existing parser owner first.
11. `OPENMINION_HOME` must be the project root, not the `.openminion` directory, or the manager
    looks for `.../.openminion/.openminion/agents.json`.
12. A structurally non-transient 413 is retried at two layers: three transport attempts
    (`modules/llm` `RetryConfig`) inside each of three provider-call attempts
    (`runtime.provider_retry_max_attempts`), nine identical over-budget requests measured for a
    single `run` ([openminion/openminion#1074](https://github.com/openminion/openminion/issues/1074)).
    The request is never resized, the final message keeps the provider request id but cuts the TPM
    numbers at ~180 characters, and no per-attempt record reaches the log.

Commands and tables for 9-12: `docs/ADDENDUM-2026-12-10.md`. The retry harness is
`scripts/probe_retry_layers.py` — no API key, nothing beyond a localhost endpoint.


## Follow-up session, 2026-12-11 (same wheel: the skills block)

The one block the first two sessions did not exercise — skills (authoring, ingest, admission,
selection) — was tested in a throwaway home root with no model and no network. Five rough edges
reproduce from one script, `scripts/probe_skill_admission.py`:

1. a staged version is `NOT_FOUND` to `skill show`/`validate` while `skill list` prints it;
2. the first `admit` accepts only the undocumented sentinel `--expected-active-version-hash none`
   and otherwise reports `SKILL_ACTIVE_VERSION_CONFLICT` — "the active version changed" — when no
   version ever existed;
3. selection is name-based: a paraphrase returns `matches: []`, and without `applies_to.intents`
   in front matter only an intent containing the skill's own name scores;
4. `match` (and `snippet`, `lint`) exist only in `python -m openminion.modules.skill`, not in the
   documented `openminion skill` surface;
5. in a container whose uid has no passwd entry, every skill write fails with
   `UNKNOWN: 'getpwuid(): uid not found: 1000'`.

Detail, commands and suggested fixes: `docs/ADDENDUM-2026-12-11.md`.

## Review-driven hardening, 2026-12-11

An independent static code review of the SIMSUE Labs repositories (2026-12-10) rated TriageMinion
7.7/10 and put "label pagination and statistics accuracy" on its P2 list. Two of those are real
defects in `src/triage_minion/github.py` and are fixed here:

1. **Label vocabulary was truncated at the first page.** `GET /repos/{repo}/labels` returns 100
   rows per page and the client read one page, so a repository with more labels handed the model
   a vocabulary that was missing real labels. `labels()` now follows the `Link: rel="next"`
   header, bounded to 10 pages. Live check on 2026-12-11:
   `openminion/openminion` → 35 labels in 1 call, `kubernetes/kubernetes` → **216 labels in 4
   calls** (the old client stopped at 100).
2. **Rate limits ignored the server's own wait.** A 403/429 retried with a fixed 5 s/10 s sleep
   and threw away `Retry-After` and `X-RateLimit-Reset`. `_retry_delay()` now honours both,
   capped by `max_retry_wait` (default 60 s) so a shared quota cannot hang a run; the fixed
   backoff remains the fallback when neither header is present.
3. **`github_calls` counted only successful responses.** The manifest's request budget now counts
   attempts, so a retried or paginated call is visible as the request it was.
4. **A `|` in an issue title broke the report table.** Titles are free text and GitHub allows `|`;
   unescaped, the row split and every later column shifted. Table cells are now flattened and pipes
   escaped, and a missing stat key no longer raises on the cost line.
5. **No run totals.** The manifest listed per-issue counters only, so the cost of a run had to be
   summed by hand. `sum_stats()` adds them once, the manifest carries `totals`, and the report
   prints a `cost:` line (LLM calls, in/out tokens, tool calls).

Tests: 11 → **18** (`python -m unittest discover -s tests`), with pagination, `Retry-After: 0`
and the rate-limit cap covered offline. `bash scripts/verify-offline.sh` still passes.

### Post-refactor live run, 2026-12-11

The refactored client was run against the live API and a free-tier model, not only against mocks:
`openminion/openminion` #1082, one verdict in 2 LLM calls / 52 s, `github_calls: 2`, and the new
`totals` block present in `runs/20261210T180858Z/manifest.json` (`retries: 1` — the run hit one
transient GitHub response and the new header-aware retry absorbed it). Report:
`runs/20261210T180858Z/report.md`.


### Cortensor Portal route and the tool wiring, 2026-12-11 (later the same day)

Two questions a judge can reasonably ask about this entry were open, so both were
measured rather than asserted.

1. **Does it run on Cortensor's own API?** OpenMinion already ships a
   `cortensor-portal` preset (OpenAI-compatible, `https://api.cortensor.app/v1`,
   `CORTENSOR_API_KEY`, model `oss-20b`), and TriageMinion uses the preset instead
   of a hand-rolled client. `scripts/prove_cortensor_route.py` runs that exact
   configuration against a local server that speaks the OpenAI wire format, with
   only the host replaced: 4 exchanges, bearer credential present, a plain-JSON
   verdict validated into `TriageVerdict`, and a normal turn in which
   `repo_labels` is executed and its result is sent back (`tool_calls=1`).
   Configuration and the unverified remainder: `docs/CORTENSOR.md`.
2. **Why does every live run report `tool_calls: 0` when the README lists repository
   tools?** Because a structured-output turn advertises exactly one function,
   `submit_output`; the four `@tool` functions are not in that payload at all. The
   verdict turn now passes them anyway (`--no-tools` disables), and the run where
   the model actually spends its planning phase on a tool call is captured above.
   A second trap: answering *through* `submit_output` on an OpenAI-compatible
   route ends in `EMPTY_PROVIDER_RESPONSE`; plain JSON content is what validates.
   Both are printed as PASS/FAIL lines by the same script, so none of this has to
   be believed.

Tests: 18 → **20** (the verdict turn's tool wiring in both directions).
`bash scripts/verify-offline.sh` now runs four checks (unit, retry probe, skills
probe, Cortensor route) and still ends in `ALL OFFLINE CHECKS PASSED`.


One more defect fixed on the same pass: `publish_turn` decided "the comment was posted" by looking
for the word *posted* in the model's closing text, so a comment that really went out was reported as
not applied when the model phrased its summary differently, and a denied approval could be recorded
as a post. The write tool now records that it ran, and the caller reads that. Tests 20 → **22**.

A live run on the new code path: `runs/20261210T210856Z/` (openminion/openminion #1084, free-tier Groq
model, 2 LLM calls, `github_calls: 2`, `totals` present). Passing the tools to the verdict turn did
not change the live behaviour, because the SDK filters them out while `output_type` is set — the
manifest is committed so that claim can be checked rather than assumed.

## 2026-12-11, final state before judging

Every numbered finding in `docs/ADDENDUM-2026-12-11.md` now has a script that prints it: the skills
block (five findings) from `scripts/probe_skill_admission.py` and the tasks block (three
observations under #16) from `scripts/probe_tasks_schedule.py`, which ends in `RESULT: PASS` while
the behaviour still stands. `tests/test_readme_claims.py` counts the suite the way `unittest` does
and fails when any "N tests" line in this README/repository disagrees — it caught a stale "18" on
its first run — and checks that each finding has a probe.

Tests: 22 → **24**. `bash scripts/verify-offline.sh` now runs **five** checks (unit, retry probe,
skills probe, Cortensor route, tasks probe) and still ends in `ALL OFFLINE CHECKS PASSED`. Verified
on 2026-12-11 from a clean clone into a fresh venv (`python3 -m venv .venv && . .venv/bin/activate
&& pip install -e .`) with `openminion==0.1.25` on Python 3.12: **5/5 steps**. Activate the venv
rather than calling `.venv/bin/python`, or step 2 prints `SKIP` for want of the `openminion`
console script.
