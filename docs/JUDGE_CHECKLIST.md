# Judge checklist — Cortensor Hackathon #5

The rubric is working functionality 25%, meaningful OpenMinion SDK usage 20%, reproducibility and
demo quality 20%, building-block findings and improvement feedback 25%, relevance to Cortensor
builder workflows 10%, plus a bonus for an original, reproducible bug report with a substantive fix
that the team acknowledged. This file maps each item to something in the repository you can run or
open, so nothing here has to be taken on trust. A frozen snapshot of the submission is tagged
[`v0.1.0`](https://github.com/simsue-labs/triage-minion/releases/tag/v0.1.0).

## Working functionality (25%)

| Claim | Where to check |
| --- | --- |
| One run triages the newest open issues of any public repository | `python -m triage_minion.cli --repo owner/name --limit 3` |
| One schema-validated verdict per issue | `src/triage_minion/models.py` (`TriageVerdict`), `agent.py` (`output_type=`) |
| Real model-backed runs, not fixtures | `runs/20261205T044624Z/` and `runs/20261205T044946Z/` — report, verdicts and manifest from openminion/openminion #990, #979, #976, #973 |
| Second runs skip unchanged issues | `runs/state.json`, `cli.py::already_triaged` |
| The run's cost is reported | `report.md` `cost:` line, `manifest.json` `totals` |
| Offline tests pass | `python -m unittest discover -s tests` → 24 tests |

## Meaningful OpenMinion SDK usage (20%)

| Surface | Where |
| --- | --- |
| `Agent(...)` as a context manager, `agent.run(...)`, `AgentRunResult` | `src/triage_minion/agent.py` |
| Structured output (`output_type=TriageVerdict`) | `agent.py`, `models.py` |
| `@tool(min_scope="READ_ONLY")` repository tools, and the measured limit of offering them with `output_type` | `src/triage_minion/tools.py`, [docs/CORTENSOR.md](CORTENSOR.md), `scripts/prove_cortensor_route.py` |
| `@tool(dangerous=True)` write-back behind `approval_callback` | `tools.py`, `cli.py` (`ask`/`allow`/`deny`) |
| `subagent(...)` duplicate detective with a deadline | `agent.py` |
| Per-turn stats (`llm_calls`, `tool_calls`, tokens, `duration_ms`) | `agent.py`, `report.py::sum_stats` |
| The same code on an OpenAI-compatible endpoint (Cortensor Portal preset) | `scripts/prove_cortensor_route.py` → PASS; output in `docs/evidence/cortensor-route-2026-12-11.txt` |

## Reproducibility and demo quality (20%)

| Claim | Where to check |
| --- | --- |
| One command reproduces every offline claim | `bash scripts/verify-offline.sh` (unit tests + the skills probe) |
| The skills findings reproduce from a clean clone | `scripts/probe_skill_admission.py` |
| The demo shows a real run | `demo/video/triage-minion-demo.mp4` (2 min 30 s) |
| Setup is documented | `README.md` (install, provider, first run) |

## Building-block findings and improvement feedback (25%)

| Document | Contents |
| --- | --- |
| `docs/BUILDING_BLOCKS_TESTED.md` | Ten blocks, each with what worked and what did not |
| `docs/WHAT_WE_LEARNED.md` | The full write-up, one section per finding |
| `docs/ADDENDUM-2026-12-10.md` | Configuration and retry-layer session (§9–12) |
| `docs/ADDENDUM-2026-12-11.md` | The skills block (§11–15) and the tasks block (§16), each with a repro |
| `docs/FINDINGS_RAW.md` | Raw messages and traces behind the findings |

Upstream reports, all with reproductions:
[#999](https://github.com/openminion/openminion/issues/999) (a `/` in a session id silently
disabled memory) with fix PR [#1000](https://github.com/openminion/openminion/pull/1000);
[#1074](https://github.com/openminion/openminion/issues/1074) (a one-line turn ships a ~45 KB
prompt and is retried); [#1075](https://github.com/openminion/openminion/issues/1075) (an
unsupported per-agent `model` key is dropped silently).

## Relevance to Cortensor builder workflows (10%)

- A subnet or app team that wants issue triage on its own repository runs one command; the
  verdicts carry the repository's own label vocabulary, so the output is usable as-is.
- The report is written for a maintainer: one table, then one section per issue with the single
  question to ask the reporter.
- The write-back path is approval-gated, which is what an organisation needs before an agent is
  allowed to comment in its tracker.
- `docs/WHAT_WE_LEARNED.md` §8 records what a builder would hit with Cortensor Portal today
  (tool/function calling is not exposed on the hosted compatibility routes), so a team planning
  around it knows before it starts.

## Honest limits

- Triaged verdicts are model output: the report says so, and the write-back is off unless an
  operator allows it.
- The client follows label pagination and rate-limit headers, but it is a small standard-library
  client, not a full GitHub SDK.
- The skills and tasks findings are authoring feedback for the SDK; TriageMinion does not use
  those blocks at runtime.
