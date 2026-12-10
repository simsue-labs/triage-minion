# What the demo video shows

`demo/video/triage-minion-demo.mp4` — 2 min 30 s, recorded 2026-12-05. The scenes run in this
order; each one is on screen long enough to read.

1. **Title** — TriageMinion, a repeatable GitHub issue-triage agent on the OpenMinion 0.1 SDK.
2. **The job it takes off your hands** — what a maintainer does with a new issue, and which parts
   the agent produces instead.
3. **What one run does** — the pipeline, with the SDK surface used at each step
   (`Agent(output_type=…)`, `@tool`, `subagent`, `approval_callback`).
4. **Install and configure** — a real terminal session: install, provider setup, first invocation.
5. **A real run** — a model-backed run against `openminion/openminion`, with the per-issue verdicts
   printed as they come back. The run shown is committed in `runs/20261205T044624Z/`.
6. **The artifact a maintainer reads** — `report.md`: one table, then one section per issue with the
   summary, the labels, and the single question to ask the reporter.
7. **Repeatable** — a second run against the same repository skips every issue it already triaged,
   which is what makes it safe to schedule.
8. **Findings** — the speaker prefix on `Agent.run().text`, and the silent memory loss from a `/` in
   a session id (upstream #999, fix PR #1000).
9. **What is in the repository** — the tests, the docs, and where the cost figures come from.

Numbers spoken in the video come from `runs/` and `reports/`; if a figure differs from the current
repository, the repository is right and the video is older.
