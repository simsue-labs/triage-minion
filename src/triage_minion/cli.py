"""TriageMinion CLI: one repeatable triage run over a GitHub repository.

    python -m triage_minion.cli --repo openminion/openminion --limit 3

Every run is idempotent: issues whose ``updated_at`` has not changed since the
last verdict are skipped, so running it on a schedule triages only what is new.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from openminion import Agent

from . import __version__
from .agent import TriageAgent
from .github import GitHubClient, token_from_env
from .models import TriageVerdict
from .report import render_report, sum_stats, write_jsonl, write_manifest
from .tools import TriageContext


def load_dotenv(path: Path) -> None:
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip())


def load_state(path: Path) -> dict[str, Any]:
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return {}


def save_state(path: Path, state: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8")


def already_triaged(state: dict[str, Any], repo: str, number: int, updated_at: str) -> bool:
    row = state.get(f"{repo}#{number}")
    return bool(row and row.get("updated_at") == updated_at)


def make_approval(decision: str):
    """Return an OpenMinion approval callback.

    This is the operator gate in front of anything that leaves the machine.
    ``allow`` approves the exact call it is shown, ``deny`` refuses it, and
    ``ask`` reads the answer from the terminal.
    """

    def decide(tool_name: str, args: dict[str, Any], approval_id: str) -> bool:
        print("\n  ── approval requested ─────────────────────────────")
        print(f"  tool: {tool_name} ({approval_id})")
        for key, value in args.items():
            print(f"  {key}: {str(value)[:400]}")
        if decision == "allow":
            print("  operator: allow")
            return True
        if decision == "deny":
            print("  operator: deny — nothing was sent to GitHub")
            return False
        answer = input("  allow this call? [y/N] ").strip().lower()
        return answer in {"y", "yes"}

    return decide


def publish_turn(
    *,
    repo: str,
    verdict: TriageVerdict,
    client: GitHubClient,
    config_path: str | None,
    model: str | None,
    approval: str,
) -> bool:
    """Ask the agent to post the prepared question through a guarded write tool.

    The return value says whether the comment actually went out. It is set by the
    tool itself, not inferred from the model's closing text: a denied approval or
    a tool that never ran must not be reported as posted, and a comment that did
    go out must not be hidden because the model phrased its summary differently.
    """
    from openminion import tool

    sent: dict[str, int] = {}

    @tool(dangerous=True, name="post_triage_comment")
    def post_triage_comment(number: int, body: str) -> str:
        """Post a triage comment on one GitHub issue (external write)."""
        client.comment(repo, int(number), str(body))
        sent["issue"] = int(number)
        return f"posted comment on #{number}"

    kwargs: dict[str, Any] = {
        "name": "triage-publisher",
        "instructions": (
            "You publish a prepared triage question. Call post_triage_comment exactly once "
            "with the issue number and the comment body given to you. Do not rewrite the body."
        ),
        "tools": [post_triage_comment],
        "forced_tools": ["post_triage_comment"],
        "session_id": f"triage-minion:publish:{repo}",
    }
    if config_path:
        kwargs["config_path"] = config_path
    if model:
        kwargs["model"] = model

    with Agent(**kwargs) as publisher:
        result = publisher.run(
            f"issue: {verdict.issue_number}\ncomment body:\n{verdict.missing_info_question}",
            timeout_seconds=180,
            approval_callback=make_approval(approval),
        )
    return "issue" in sent


def _fill_gaps(verdict: TriageVerdict, issue: object, labels: list[str]) -> None:
    """Backfill what a small model often leaves out, using facts we already have."""
    if verdict.category == "unknown":
        text = f"{getattr(issue, 'title', '')} {' '.join(getattr(issue, 'labels', []))}".lower()
        for category, words in (
            ("bug", ("bug", "error", "crash", "broken", "fails", "exception")),
            ("docs", ("doc", "readme", "typo", "guide")),
            ("question", ("question", "how do", "how to", "why does")),
            ("feature", ("feature", "request", "enhancement", "add support", "proposal")),
        ):
            if any(word in text for word in words):
                verdict.category = category
                break
    if verdict.area in {"unknown", "", "n/a"}:
        for label in getattr(issue, "labels", []):
            if label.lower().startswith("area:"):
                verdict.area = label.split(":", 1)[1]
                break
    if not verdict.suggested_labels:
        for label in labels:
            if verdict.category != "unknown" and verdict.category in label.lower():
                verdict.suggested_labels = [label]
                break
    if not verdict.summary:
        verdict.summary = getattr(issue, "title", "")[:200]
    verdict.confidence = min(0.95, max(0.2, float(verdict.confidence)))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--repo", default="openminion/openminion", help="owner/name to triage")
    parser.add_argument("--limit", type=int, default=3, help="max open issues to consider")
    parser.add_argument("--config", default=None, help="OpenMinion agents.json (default: ./.openminion/agents.json)")
    parser.add_argument("--model", default=os.environ.get("TRIAGE_MODEL"), help="model id override")
    parser.add_argument("--session", default=None, help="OpenMinion session id (default: per repo)")
    parser.add_argument("--out", default="runs", help="artifact directory")
    parser.add_argument("--refresh", action="store_true", help="re-triage issues even if unchanged")
    parser.add_argument("--no-duplicates", action="store_true", help="skip the duplicate-detective subagent")
    parser.add_argument(
        "--no-tools",
        action="store_true",
        help="give the verdict turn no tools (one-shot; cheaper, but the model cannot check labels or search)",
    )
    parser.add_argument(
        "--apply-comments",
        action="store_true",
        help="post the prepared question on GitHub (approval-gated)",
    )
    parser.add_argument(
        "--approval",
        choices=("ask", "allow", "deny"),
        default="ask",
        help="operator answer for the write tool (default: ask on the terminal)",
    )
    parser.add_argument("--json", action="store_true", help="print a machine-readable summary")
    args = parser.parse_args(argv)

    root = Path(__file__).resolve().parents[2]
    load_dotenv(root / ".env")

    config_path = args.config or os.environ.get("OPENMINION_CONFIG")
    if config_path is None:
        candidate = root / ".openminion" / "agents.json"
        config_path = str(candidate) if candidate.exists() else None

    client = GitHubClient(token_from_env())
    state_path = Path(args.out) / "state.json"
    state = load_state(state_path)

    print(f"TriageMinion {__version__} — {args.repo}")
    labels = client.labels(args.repo)
    issues = client.open_issues(args.repo, limit=args.limit)
    print(f"  open issues fetched: {len(issues)} | labels in vocabulary: {len(labels)}")

    todo = [
        i
        for i in issues
        if args.refresh or not already_triaged(state, args.repo, i.number, i.updated_at)
    ]
    skipped = len(issues) - len(todo)
    if skipped:
        print(f"  skipped {skipped} issue(s) already triaged at the same revision")
    if not todo:
        print("  nothing new to triage — run is idempotent, exiting cleanly")
        return 0

    ctx = TriageContext(client=client, repo=args.repo, labels=labels, state_path=state_path)
    triage = TriageAgent(
        ctx=ctx,
        config_path=config_path,
        model=args.model,
        session_id=args.session,
        use_tools=not args.no_tools,
    )

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    run_dir = Path(args.out) / stamp
    run_dir.mkdir(parents=True, exist_ok=True)

    rows: list[dict] = []
    applied: list[str] = []
    started = time.monotonic()
    for index, issue in enumerate(todo, start=1):
        print(f"\n[{index}/{len(todo)}] #{issue.number} {issue.title[:70]}")
        verdict, stats = triage.triage(issue.brief(), issue.number)
        _fill_gaps(verdict, issue, labels)
        print(
            f"  -> {verdict.category}/{verdict.severity} area={verdict.area} "
            f"labels={verdict.suggested_labels} "
            f"({stats.llm_calls} calls, {stats.tool_calls} tools, {stats.duration_ms} ms)"
        )
        row: dict[str, Any] = {
            "issue_number": issue.number,
            "title": issue.title,
            "url": issue.url,
            "verdict": verdict,
            "stats": asdict(stats),
        }
        if not args.no_duplicates and verdict.possible_duplicates and verdict.severity in {"blocker", "high", "medium"}:
            try:
                check = triage.verify_duplicates(issue.brief(), verdict.possible_duplicates)
                row["duplicate_check"] = check
                if check:
                    print(f"  duplicate detective: {check.duplicate_of} — {check.reasoning[:120]}")
            except Exception as exc:  # delegation is a bonus, never a hard stop
                print(f"  duplicate detective unavailable: {type(exc).__name__}: {exc}")
        rows.append(row)
        state[f"{args.repo}#{issue.number}"] = {
            "updated_at": issue.updated_at,
            "verdict": verdict.model_dump(),
            "triaged_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        save_state(state_path, state)

        if args.apply_comments and verdict.needs_info and verdict.missing_info_question:
            try:
                if publish_turn(
                    repo=args.repo,
                    verdict=verdict,
                    client=client,
                    config_path=config_path,
                    model=args.model,
                    approval=args.approval,
                ):
                    applied.append(f"comment #{issue.number}")
            except Exception as exc:
                print(f"  write-back stopped: {type(exc).__name__}: {exc}")

    render_report(
        repo=args.repo,
        run_dir=run_dir,
        rows=rows,
        model=args.model or "(configured agent default)",
        applied=applied,
    )
    write_jsonl(run_dir / "verdicts.jsonl", rows)
    write_manifest(
        run_dir / "manifest.json",
        {
            "tool": f"triage-minion {__version__}",
            "openminion": _openminion_version(),
            "repo": args.repo,
            "model": args.model or "(configured agent default)",
            "issues": len(rows),
            "skipped": skipped,
            "github_calls": client.calls,
            "elapsed_s": round(time.monotonic() - started, 1),
            "applied": applied,
            "totals": sum_stats(rows),
            "stats": [row["stats"] for row in rows],
        },
    )
    print(f"\nreport: {run_dir / 'report.md'}")
    if args.json:
        print(json.dumps({"run_dir": str(run_dir), "rows": [
            {"issue": r["issue_number"], "verdict": r["verdict"].model_dump(), "stats": r["stats"]}
            for r in rows
        ]}, ensure_ascii=False))
    return 0


def _openminion_version() -> str:
    from openminion import __version__ as version

    return version


if __name__ == "__main__":
    raise SystemExit(main())
