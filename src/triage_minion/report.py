"""Markdown and JSON artifacts for one triage run."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from .github import Issue
from .models import DuplicateCheck, TriageVerdict

_COUNTERS = ("llm_calls", "tool_calls", "input_tokens", "output_tokens", "duration_ms", "retries")


def _cell(text: object) -> str:
    """One Markdown table cell: no newlines, pipes escaped.

    An issue title is free text and GitHub allows `|` in it; unescaped, one such
    title splits the row and shifts every later column.
    """
    return " ".join(str(text).split()).replace("|", "\\|")


def sum_stats(rows: list[dict]) -> dict[str, int]:
    """Per-run totals over the per-issue stat dicts.

    The manifest used to carry only a list of per-issue counters, so the cost of
    a run had to be summed by hand (or by a reader that guessed the keys). This
    is the one place that adds them up; missing keys count as 0.
    """
    totals = {key: 0 for key in _COUNTERS}
    for row in rows:
        stats = row.get("stats") or {}
        for key in _COUNTERS:
            value = stats.get(key, 0)
            if isinstance(value, (int, float)):
                totals[key] += int(value)
    return totals


def render_report(
    *,
    repo: str,
    run_dir: Path,
    rows: list[dict],
    model: str,
    applied: list[str],
) -> str:
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    totals = sum_stats(rows)
    lines = [
        f"# Triage report — {repo}",
        "",
        f"- run: `{now}`",
        f"- model: `{model}`",
        f"- issues triaged: **{len(rows)}**",
        f"- write-backs: {', '.join(applied) if applied else 'none (dry run)'}",
        (
            f"- cost: {totals['llm_calls']} LLM calls, "
            f"{totals['input_tokens']} in / {totals['output_tokens']} out tokens, "
            f"{totals['tool_calls']} tool calls"
        ),
        "",
        "| Issue | Category | Severity | Area | Needs info | Suggested labels |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for row in rows:
        v: TriageVerdict = row["verdict"]
        labels = ", ".join(v.suggested_labels) if v.suggested_labels else "—"
        lines.append(
            f"| #{v.issue_number} {_cell(row['title'])} | {_cell(v.category)} | {_cell(v.severity)} | "
            f"{_cell(v.area)} | {'yes' if v.needs_info else 'no'} | {_cell(labels)} |"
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
            f"_run cost: {stats.get('llm_calls', 0)} model calls, {stats.get('tool_calls', 0)} tool calls, "
            f"{stats.get('input_tokens', 0)}+{stats.get('output_tokens', 0)} tokens, "
            f"{stats.get('duration_ms', 0)} ms, {stats.get('retries', 0)} TPM retries_",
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
