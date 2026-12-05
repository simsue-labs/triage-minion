"""Build the TriageMinion demo video: PIL frames + edge-tts narration + ffmpeg.

    python demo/make_video.py

Produces demo/video/triage-minion-demo.mp4 (1920x1080, ~3 minutes).
All screen content is real output captured from runs/ on 2026-12-05.
"""
from __future__ import annotations

import asyncio
import shutil
import subprocess
import textwrap
from pathlib import Path

import edge_tts
import imageio_ffmpeg
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "demo" / "video"
AUDIO = ROOT / "demo" / "audio"
FRAMES = ROOT / "demo" / "frames"
FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()

W, H = 1920, 1080
BG = (13, 17, 23)
FG = (201, 209, 217)
DIM = (139, 148, 158)
ACCENT = (88, 166, 255)
GREEN = (63, 185, 80)
YELLOW = (210, 168, 62)
RED = (248, 81, 73)

MONO = "/usr/share/fonts/truetype/freefont/FreeMono.ttf"
MONO_B = "/usr/share/fonts/truetype/freefont/FreeMonoBold.ttf"
SANS_B = "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf"

VOICE = "en-US-AndrewNeural"


def font(path: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(path, size)


SCENES: list[dict] = [
    {
        "kind": "title",
        "title": "TriageMinion",
        "subtitle": "A repeatable GitHub issue-triage agent on the OpenMinion 0.1 Python SDK",
        "footer": "Cortensor Hackathon #5 (INC-016)  ·  openminion 0.1.25  ·  5 Dec 2026",
        "speak": "This is TriageMinion, a small agent that triages GitHub issues, built on the OpenMinion zero point one Python SDK for Cortensor Hackathon number five.",
    },
    {
        "kind": "slide",
        "title": "The job it takes off your hands",
        "bullets": [
            "An active repo gets new issues every day.",
            "Each one needs the same five judgements: bug or feature, how bad,",
            "   which subsystem, is it a duplicate, what do we ask the reporter.",
            "It is real work, it repeats, and small models are good enough at it.",
            "",
            "TriageMinion runs that loop end to end and leaves a triage report,",
            "so a maintainer reads verdicts instead of raw issues.",
        ],
        "speak": "An active repository gets new issues every day, and each one needs the same few judgements: bug or feature, how severe, which subsystem, whether it duplicates something, and what to ask the reporter. That is repeatable work, so the agent runs the whole loop and leaves a triage report behind.",
    },
    {
        "kind": "slide",
        "title": "What one run does",
        "bullets": [
            "1. GitHub REST        newest open issues + label vocabulary",
            "2. Agent turn         Agent(output_type=TriageVerdict)  ->  schema-validated verdict",
            "3. Duplicate check    subagent('duplicate-detective', timeout=180s)  ->  second opinion",
            "4. Write-back         @tool(dangerous=True) + approval_callback  ->  operator gate",
            "5. Artifacts          report.md, verdicts.jsonl, manifest.json (tokens, calls, ms)",
            "6. State              repo#issue -> updated_at, so the next run only sees what changed",
        ],
        "speak": "One run reads the repository over plain REST, asks the SDK for a schema validated verdict per issue, optionally sends a bounded subagent after suspected duplicates, and writes the result to a report, a jsonl file, and a manifest with the token cost. A second run skips everything whose updated timestamp has not changed.",
    },
    {
        "kind": "term",
        "title": "Install and configure (real session)",
        "lines": [
            "$ python3 -m venv .venv && source .venv/bin/activate",
            "$ pip install -e .",
            "Successfully installed openminion-0.1.25 triage-minion-0.1.0 ...",
            "",
            "$ openminion setup --provider groq --model openai/gpt-oss-20b --no-chat",
            "Configuration saved at .openminion/agents.json (provider: Groq)",
            "",
            "$ python -m triage_minion.cli --repo openminion/openminion --limit 3",
        ],
        "speak": "Setup is a virtual environment, an editable install, and one OpenMinion setup command that writes the agent configuration. Any OpenMinion provider works; this demo used a free tier key.",
    },
    {
        "kind": "term",
        "title": "A real run (model-backed, 5 Dec 2026)",
        "lines": [
            "TriageMinion 0.1.0 - openminion/openminion",
            "  open issues fetched: 2 | labels in vocabulary: 35",
            "",
            "[1/2] #990 `AgentOutputValidationError` drops the turn's `stats`, `run_id` and `s",
            "  -> bug/high area=unknown labels=['bug', 'area:sdk', 'area:sessions']",
            "     (3 model calls, 0 tool calls, 43255 ms)",
            "",
            "[2/2] #979 tools: show the schema command on argument validation failures",
            "  -> feature/low area=unknown labels=['enhancement', 'area:tools', 'area:cli']",
            "     (2 model calls, 0 tool calls, 42672 ms)",
            "",
            "report: runs/20261205T042622Z/report.md",
        ],
        "speak": "Here it is running for real. Two issues, two verdicts. The model picked the category, the severity, the area from the repository's own labels, and the labels to apply; the run cost is printed per issue, straight from the SDK's run stats.",
    },
    {
        "kind": "term",
        "title": "The artifact a maintainer reads",
        "lines": [
            "# Triage report - openminion/openminion",
            "",
            "| Issue | Category | Severity | Area | Needs info | Suggested labels |",
            "| --- | --- | --- | --- | --- | --- |",
            "| #990 AgentOutputValidationError drops ... | bug | high | sdk | no | bug, area:sdk, area:sessions |",
            "| #979 tools: show the schema command ...    | feature | low  | cli | no | enhancement, area:tools, area:cli |",
            "",
            "## #990 - AgentOutputValidationError drops the turn's stats, run_id and session_id",
            "",
            "AgentOutputValidationError is raised from Agent._run_once before AgentRunResult",
            "is built, so the billed turn's stats, run_id, session_id and metadata are",
            "discarded; the exception only carries raw_text and validation_error.",
            "",
            "- severity: high / category: bug / area: sdk / confidence: 0.50",
            "_run cost: 3 model calls, 7141+546 tokens, 43255 ms_",
        ],
        "speak": "The report is the product: a table a maintainer can scan, then one paragraph and one cost line per issue. The summary for issue 990 was written by the model from the issue text alone.",
    },
    {
        "kind": "term",
        "title": "Repeatable: the second run skips what did not change",
        "lines": [
            "$ python -m triage_minion.cli --repo openminion/openminion --limit 4",
            "",
            "TriageMinion 0.1.0 - openminion/openminion",
            "  open issues fetched: 4 | labels in vocabulary: 35",
            "  skipped 3 issue(s) already triaged at the same revision",
            "",
            "[1/1] #973 Agent shared-runtime Handoff/subagent fails with ToolRuntimeError",
            "  -> bug/blocker area=sdk labels=['bug', 'area:sdk']",
            "     (3 model calls, 39664 ms)",
            "",
            "report: runs/20261205T044946Z/report.md",
        ],
        "speak": "Because the state file records each issue's updated timestamp, the next run only spends tokens on what changed. Three issues were skipped, one new issue was triaged.",
    },
    {
        "kind": "term",
        "title": "Finding 1: Agent.run().text carries a speaker prefix",
        "lines": [
            "$ openminion config init --provider echo     # no model, no API key",
            "$ python - <<'PY'",
            "  from openminion import Agent",
            "  with Agent(name='probe') as a:",
            "      r = a.run('hello')",
            "  print(repr(r.text))",
            "  PY",
            "",
            "'openminion: hello'        <- expected 'hello'",
            "",
            "# postprocess_response.py:276",
            "#   agent_name = self._config.agents[default_agent_id].name",
            "#   response_envelope_text = f'{agent_name}: {response_text}'",
            "",
            "# -> output_type= never validates raw text;",
            "#    the default agent's name labels every Agent, whatever name you gave it.",
        ],
        "speak": "The most useful finding needs no API key to reproduce. With the echo provider, the SDK returns the reply with a speaker prefix, using the default agent's name even when you named your agent something else. That prefix is the first reason structured output never validates on the raw text, and it mislabels output in multi-agent apps.",
    },
    {
        "kind": "term",
        "title": "Finding 2 and 3: silent memory loss, and a 413 rate limit",
        "lines": [
            "# session id with ':' or '/' -> memory silently off",
            "WARNING memory.build_context_with_metadata failed",
            "  session_id=triage-minion:openminion/openminion",
            "  error=invalid scope: 'session:triage-minion:openminion/openminion'",
            "",
            "# tokens-per-minute limit arrives as HTTP 413, not RATE_LIMITED",
            "PROVIDER_ERROR: ... failed with HTTP 413: Request too large",
            "  ... on tokens per minu...        <- numbers cut off",
            "",
            "PROVIDER_ERROR -> RATE_LIMITED: ... on tokens per day (TPD): Limit 20000...",
            "                       ^ same provider, same day, different shape",
        ],
        "speak": "Two more, both cheap to fix. A session id containing a colon or a slash quietly disables memory, with only a log line. And a tokens-per-minute limit from the provider comes back as a plain 413 with the numbers truncated, so a fresh user cannot tell a rate limit from an oversized request.",
    },
    {
        "kind": "slide",
        "title": "What is in the repository",
        "bullets": [
            "src/triage_minion/     agent loop, tools, schema, GitHub client, report writer",
            "docs/BUILDING_BLOCKS_TESTED.md   eight SDK blocks, what worked and what did not",
            "docs/WHAT_WE_LEARNED.md          eight reproducible findings with file references",
            "runs/                  real run artifacts, including the two runs in this video",
            "",
            "Everything runs offline against a public repository with a free-tier key,",
            "and the whole workflow is one command.",
        ],
        "speak": "The repository carries the agent, two feedback notes with reproducible findings, and the real run artifacts you just saw. Everything runs against a public repository with a free tier key, and the whole workflow is one command.",
    },
]


def draw_title(d: ImageDraw.ImageDraw, scene: dict) -> None:
    d.text((140, 330), scene["title"], font=font(SANS_B, 132), fill=FG)
    d.text((140, 500), scene["subtitle"], font=font(MONO, 40), fill=ACCENT)
    d.text((140, 900), scene["footer"], font=font(MONO, 28), fill=DIM)
    d.line([(140, 620), (140 + 900, 620)], fill=GREEN, width=4)


def draw_slide(d: ImageDraw.ImageDraw, scene: dict) -> None:
    d.text((120, 110), scene["title"], font=font(SANS_B, 56), fill=FG)
    d.line([(120, 200), (1800, 200)], fill=(48, 54, 61), width=2)
    y = 260
    body = font(MONO, 38)
    for line in scene["bullets"]:
        color = FG
        if line.startswith(("1.", "2.", "3.", "4.", "5.", "6.")):
            color = GREEN
        d.text((120, y), line, font=body, fill=color)
        y += 62
    d.text((120, 1010), "TriageMinion  ·  OpenMinion 0.1.25  ·  Cortensor Hackathon #5", font=font(MONO, 22), fill=DIM)


def draw_term(d: ImageDraw.ImageDraw, scene: dict) -> None:
    d.text((120, 90), scene["title"], font=font(SANS_B, 48), fill=FG)
    # window
    d.rounded_rectangle([(80, 170), (1840, 1030)], radius=14, fill=(22, 27, 34), outline=(48, 54, 61))
    for i, color in enumerate([(255, 95, 86), (255, 189, 46), (39, 201, 63)]):
        d.ellipse([(110 + i * 34, 192), (132 + i * 34, 214)], fill=color)
    d.text((240, 192), "triage-minion — bash", font=font(MONO, 22), fill=DIM)
    y = 250
    body = font(MONO, 30)
    for line in scene["lines"]:
        color = FG
        if line.startswith("$"):
            color = GREEN
        elif line.startswith(("#", "WARNING", "PROVIDER_ERROR")):
            color = YELLOW
        elif line.strip().startswith("->"):
            color = ACCENT
        elif "'openminion: hello'" in line or "<- " in line:
            color = RED
        d.text((120, y), line, font=body, fill=color)
        y += 44


def render_frame(scene: dict, path: Path) -> None:
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    {"title": draw_title, "slide": draw_slide, "term": draw_term}[scene["kind"]](d, scene)
    img.save(path)


async def narrate(text: str, path: Path) -> None:
    communicate = edge_tts.Communicate(text, VOICE, rate="+4%")
    await communicate.save(str(path))


def duration_of(path: Path) -> float:
    out = subprocess.run([FFMPEG, "-i", str(path)], capture_output=True, text=True).stderr
    for line in out.splitlines():
        if "Duration:" in line:
            stamp = line.split("Duration:")[1].split(",")[0].strip()
            h, m, s = stamp.split(":")
            return int(h) * 3600 + int(m) * 60 + float(s)
    return 6.0


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    AUDIO.mkdir(parents=True, exist_ok=True)
    FRAMES.mkdir(parents=True, exist_ok=True)
    segments: list[Path] = []
    for index, scene in enumerate(SCENES, start=1):
        frame = FRAMES / f"{index:02d}.png"
        audio = AUDIO / f"{index:02d}.mp3"
        render_frame(scene, frame)
        asyncio.run(narrate(scene["speak"], audio))
        seconds = duration_of(audio) + 0.7
        segment = OUT / f"seg{index:02d}.mp4"
        subprocess.run(
            [
                FFMPEG, "-y", "-loop", "1", "-i", str(frame), "-i", str(audio),
                "-c:v", "libx264", "-tune", "stillimage", "-c:a", "aac", "-b:a", "160k",
                "-pix_fmt", "yuv420p", "-t", f"{seconds:.2f}", "-r", "30",
                "-vf", "scale=1920:1080", str(segment),
            ],
            capture_output=True, check=True,
        )
        segments.append(segment)
        print(f"scene {index}: {seconds:.1f}s")

    listing = OUT / "list.txt"
    listing.write_text("\n".join(f"file '{s.name}'" for s in segments))
    final = OUT / "triage-minion-demo.mp4"
    subprocess.run(
        [FFMPEG, "-y", "-f", "concat", "-safe", "0", "-i", str(listing), "-c", "copy", str(final)],
        cwd=OUT, capture_output=True, check=True,
    )
    total = duration_of(final)
    print(f"done: {final} ({total/60:.1f} min, {final.stat().st_size/1e6:.1f} MB)")
    for seg in segments:
        seg.unlink()
    listing.unlink()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
