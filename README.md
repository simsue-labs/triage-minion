# TriageMinion

**Problem** — An open-source maintainer's triage queue is where reports rot: no severity, no
area, duplicates never noticed, and the one question that would unblock the reporter is never
asked. An LLM agent can draft that verdict, but an agent that reads issues, calls tools and posts
comments is exactly the one you cannot leave unsupervised.

**What it does** — TriageMinion runs on the OpenMinion 0.1 SDK and writes one schema-validated
verdict per issue (category, severity, area, summary, labels, suspected duplicates, the one
question to ask), a bounded duplicate-detective subagent, an approval gate before any comment is
posted, an idempotent state file so a schedule only triages what changed, and the cost of the run
in the manifest.

**Evidence** — 24 offline tests and CI green with no API key; a live run against
`openminion/openminion` checked in under `runs/`; and six numbered SDK defects (#11–#15 in the
skills block, #16 in the tasks/schedule block) reproduced by two probes and written up with
expected/actual in [`docs/ADDENDUM-2026-12-11.md`](docs/ADDENDUM-2026-12-11.md).

**60-second check** (needs Python 3.10+ and no key, no network beyond PyPI):

```bash
git clone https://github.com/simsue-labs/triage-minion && cd triage-minion
python3 -m venv .venv && . .venv/bin/activate
pip install -e . && bash scripts/verify-offline.sh
# -> ALL OFFLINE CHECKS PASSED   (24 tests + six reproductions + the Cortensor Portal route proof)
```

Activate the venv rather than calling `.venv/bin/python` directly: step 2 needs the
`openminion` console script on `PATH`, and without it the script prints `SKIP` for that step
(honest, but then the run is 4/5 rather than 5/5).

Forty seconds of that, on video: https://simsue-labs.github.io/triage-minion/demo/video/triage-minion-60s.mp4

![Six SDK defects, each reproduced by one probe script](docs/img/skills-defects.png)

*The six defects the offline check reproduces (#11–#16 in [`docs/ADDENDUM-2026-12-11.md`](docs/ADDENDUM-2026-12-11.md)). #11–#15 come from `scripts/probe_skill_admission.py`, #16 from `scripts/probe_tasks_schedule.py`; `verify-offline.sh` runs both.*

That check was re-run on 2026-12-11 from a **clean clone** into a fresh venv
(`python3 -m venv .venv && .venv/bin/pip install -e .`), with Python 3.12 and
`openminion==0.1.25`: **5/5 steps passed** — 24 unit tests, 9 transport attempts in one turn,
the five skills findings, the three tasks/schedule observations, and the Cortensor route proof.

A small, repeatable **GitHub issue-triage agent** built on the
[OpenMinion 0.1 Python SDK](https://github.com/openminion/openminion).

Point it at a repository and it reads the newest open issues, writes one
structured triage verdict per issue (category, severity, area, one-line summary,
suggested labels, suspected duplicates, the one question to ask the reporter),
optionally gets a second opinion from a bounded *duplicate-detective* subagent,
and produces a Markdown triage report plus a JSON manifest with the cost of the
run. A second run only triages what changed — the state file makes the workflow
idempotent, so it can sit on a schedule.

Built for **Cortensor Hackathon #5** (INC-016); CI runs the offline suite on every push (`24 tests`). See
[`docs/BUILDING_BLOCKS_TESTED.md`](docs/BUILDING_BLOCKS_TESTED.md) and
[`docs/WHAT_WE_LEARNED.md`](docs/WHAT_WE_LEARNED.md) for what the SDK did well
and where it hurt.

```
$ triage-minion --repo openminion/openminion --limit 2

TriageMinion 0.1.0 — openminion/openminion
  open issues fetched: 2 | labels in vocabulary: 35
  skipped 2 issue(s) already triaged at the same revision

[1/2] #976 `setup --provider ... --no-chat` writes `./.openminion/agents.json`; g
  -> bug/medium area=cli labels=['bug', 'documentation', 'area:cli'] (3 calls, 0 tools, 112799 ms)

report: runs/20261205T044624Z/report.md
```

## Demo

`demo/video/triage-minion-demo.mp4` (2 min 30 s); [`docs/DEMO.md`](docs/DEMO.md) lists the scenes in
order so you can jump to the part you care about.

## 60-second quickstart

```bash
git clone https://github.com/simsue-labs/triage-minion && cd triage-minion
pip install -e .
python -m unittest discover -s tests     # 24 offline tests, no key, no network
```

With a model (free-tier Groq works):

```bash
openminion setup --provider groq --model openai/gpt-oss-20b --no-chat
python -m triage_minion.cli --repo openminion/openminion --limit 3
open runs/<timestamp>/report.md
```

## Quick checks

```bash
make test      # offline unit tests
make verify    # unit tests + the skills probe
make probe     # the skills findings only
```

## Where to check the claims

[`docs/JUDGE_CHECKLIST.md`](docs/JUDGE_CHECKLIST.md) maps each part of the Cortensor Hackathon #5
rubric to a file or a command in this repository.

## What one run does

| Step | OpenMinion surface |
| --- | --- |
| Reads the repo's label vocabulary and newest open issues over plain REST | app code |
| One structured verdict per issue, schema-validated | `Agent(output_type=TriageVerdict)` |
| Repository tools offered on a normal turn: labels, issue search, earlier verdicts — see [docs/CORTENSOR.md](docs/CORTENSOR.md) for why a structured-output turn sees only `submit_output` | `@tool(min_scope="READ_ONLY")` |
| Second opinion on suspected duplicates, bounded by a deadline | `subagent(parent, timeout_seconds=…)` |
| Optional write-back of the "ask the reporter" comment, behind an operator gate | `agent.run(approval_callback=…)` |
| Durable per-issue context across runs | `Agent(session_id=…)`, `runs/state.json` |
| Run cost report (calls, tokens, wall time, retries) | `AgentRunResult.stats` |

The agent never writes to GitHub unless you pass `--apply-comments`, and even
then the write tool is `dangerous=True`, so OpenMinion's action policy stops and
shows you the exact call before anything leaves the machine.

## Install

Python 3.11+. OpenMinion 0.1.25 is the tested version.

```bash
git clone https://github.com/simsue-labs/triage-minion.git
cd triage-minion
python3 -m venv .venv && source .venv/bin/activate
pip install -e .

# 1. pick a model provider (any OpenMinion provider works)
export GROQ_API_KEY=...            # or OPENAI_API_KEY / ANTHROPIC_API_KEY / a local ollama
openminion setup --provider groq --model openai/gpt-oss-20b --no-chat

# 2. optional: a GitHub token raises the REST limit from 60 to 5,000 calls/hour
export GITHUB_TOKEN=...

# 3. run it
python -m triage_minion.cli --repo openminion/openminion --limit 3
```

`openminion setup` writes `.openminion/agents.json` in the current directory; the
CLI picks it up automatically. A `.env` file in the repository root is loaded if
present (see `.env.example`).

**Cortensor Portal** is one of OpenMinion's built-in presets (OpenAI-compatible,
`https://api.cortensor.app/v1`, model `oss-20b`), so no code change is needed:
[`docs/CORTENSOR.md`](docs/CORTENSOR.md) has the exact configuration, the two
provider traps we measured, and what is verified without a key.

## Usage

```bash
python -m triage_minion.cli --help
python -m triage_minion.cli --repo openminion/openminion --limit 5
python -m triage_minion.cli --repo owner/name --limit 10 --no-duplicates
python -m triage_minion.cli --repo owner/name --limit 3 --refresh     # re-triage everything
python -m triage_minion.cli --repo owner/name --limit 3 --apply-comments --approval ask
```

- `--repo owner/name` — repository to triage (default `openminion/openminion`).
- `--limit N` — how many of the newest open issues to consider.
- `--refresh` — re-triage issues whose `updated_at` did not change.
- `--no-duplicates` — skip the duplicate-detective subagent (saves tokens).
- `--apply-comments` — post the prepared question on GitHub; every write goes
  through `--approval ask|allow|deny`.
- `--model` — override the model id; `--config` — point at another `agents.json`.

Artifacts land in `runs/<UTC timestamp>/`:

```
report.md        human-readable triage note
verdicts.jsonl   one JSON verdict per line
manifest.json    model, issue count, GitHub calls, elapsed, per-issue token cost
../state.json    idempotency state (repo#issue -> updated_at + last verdict)
```

## Layout

```
src/triage_minion/
  cli.py       orchestration, idempotency, approval gate, artifacts
  agent.py     Agent construction, TPM-aware retry, duplicate subagent
  tools.py     read-only @tool functions bound to one repository
  models.py    TriageVerdict / DuplicateCheck (pydantic, alias-tolerant)
  github.py    standard-library GitHub REST client
  report.py    Markdown + JSON writers
scripts/
  probe_structured.py   minimal reproduction of the structured-output behaviour
  probe_turn.py         minimal one-turn SDK smoke test
  probe_retry_layers.py offline 413 mock: counts the transport attempts one turn makes
  prove_cortensor_route.py  the Cortensor Portal (OpenAI-compatible) route, local fake router
docs/
  BUILDING_BLOCKS_TESTED.md
  CORTENSOR.md
  WHAT_WE_LEARNED.md
  FINDINGS_RAW.md
```

## Tests

Twenty-two offline tests cover the parts that do not need a model: schema aliases and
severity normalisation, JSON extraction from a prefixed reply, gap-filling from
labels, PR filtering in the GitHub parser, idempotency, the session-id rule, label
pagination, Retry-After handling, request counting, run totals, Markdown table
escaping, the tool wiring of the verdict turn (`--no-tools` turns it off), and the write-back
result (it is reported from the tool that ran, not from the model's closing sentence).

```bash
python -m unittest discover -s tests        # 24 tests, no network, no key
bash scripts/verify-offline.sh              # four offline checks; exit 0 = all good
python scripts/prove_cortensor_route.py     # the Cortensor Portal route, against a local fake router
openminion doctor --check-turn              # one real model turn through your provider
```

## Notes

- The demo runs used Groq's free tier, which is tokens-per-minute limited; a
  three-call turn can exceed 8k TPM, so the app waits out the window and retries
  (`agent.py`). With a paid provider this path is rarely hit.
- Session ids are flat (`triage-minion-<owner>-<repo>-<issue>`): OpenMinion's
  memory layer rejects `:` and `/` in a scope and silently drops memory context.
- `Agent.run().text` carries an `"<default agent name>: "` prefix; the structured
  output extractor tolerates it, and this app strips it where it parses text.

MIT licensed.
