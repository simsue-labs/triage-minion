"""Markdown and JSON artifacts for one triage run."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from .github import Issue
from .models import DuplicateCheck, TriageVerdict


def render_report(
    *,
    repo: str,
    run_dir: Path,
    rows: list[dict],
    model: str,
    applied: list[str],
) -> str:
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    lines = [
        f"# Triage report — {repo}",
        "",
        f"- run: `{now}`",
        f"- model: `{model}`",
        f"- issues triaged: **{len(rows)}**",
        f"- write-backs: {', '.join(applied) if applied else 'none (dry run)'}",
        "",
        "| Issue | Category | Severity | Area | Needs info | Suggested labels |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for row in rows:
        v: TriageVerdict = row["verdict"]
        labels = ", ".join(v.suggested_labels) if v.suggested_labels else "—"
        lines.append(
            f"| #{v.issue_number} {row['title']} | {v.category} | {v.severity} | {v.area} | "
            f"{'yes' if v.needs_info else 'no'} | {labels} |"
        )
    lines.append("")
    for row in rows:
        v: TriageVerdict = row["verdict"]
        stats = row["stats"]
        lines += [
            f"## #{v.issue_number} — {row['title']}",
            "",
            f"{v.summary}",
            "",
            f"- severity: **{v.severity}** / category: {v.category} / area: {v.area} / confidence: {v.confidence:.2f}",
            f"- suspected duplicates: {', '.join(f'#{n}' for n in v.possible_duplicates) or 'none'}",
        ]
        dup: DuplicateCheck | None = row.get("duplicate_check")
        if dup is not None:
            lines.append(
                f"- duplicate detective: {', '.join(f'#{n}' for n in dup.duplicate_of) or 'none confirmed'} — {dup.reasoning}"
            )
        if v.needs_info and v.missing_info_question:
            lines += ["", f"**Ask the reporter:** {v.missing_info_question}"]
        lines += [
            "",
            f"_run cost: {stats['llm_calls']} model calls, {stats['tool_calls']} tool calls, "
            f"{stats['input_tokens']}+{stats['output_tokens']} tokens, {stats['duration_ms']} ms, "
            f"{stats['retries']} TPM retries_",
            "",
        ]
    text = "\n".join(lines) + "\n"
    (run_dir / "report.md").write_text(text, encoding="utf-8")
    return text


def write_jsonl(path: Path, rows: list[dict]) -> None:
    with path.open("w", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps(row["verdict"].model_dump(), ensure_ascii=False) + "\n")


def write_manifest(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
