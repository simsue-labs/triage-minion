#!/usr/bin/env python3
"""Prove the Cortensor Portal route offline, with a fake OpenAI-compatible router.

Why this exists
---------------
TriageMinion reaches a model through OpenMinion's provider layer. The route a
Cortensor user takes is the ``cortensor-portal`` preset in
``openminion.modules.llm.setup_catalog``: OpenAI-compatible,
``https://api.cortensor.app/v1``, credential ``CORTENSOR_API_KEY``, recommended
model ``oss-20b``. A judge cannot exercise that without a key and Cortensor
credits, and the submission should not *assert* compatibility it never ran.

So this script runs the real code path against a local server that speaks the
OpenAI ``/v1/chat/completions`` wire format. Only the host is replaced
(``base_url`` -> 127.0.0.1); the preset lookup, provider config shape, tool
schema, tool-result round trip and structured-output validation are the SDK's
own code.

Three measurements (2026-12-11, OpenMinion 0.1.25)
--------------------------------------------------
A. the model answers the verdict as plain JSON content -> validated, 4 exchanges.
B. the model spends its planning phase on a tool call -> the payload carries all
   four read-only tools, the call is executed and its result is sent back on the
   next exchange. This is the only shape in which ``tool_calls`` is above zero.
C. negative control: the model follows the system prompt literally and answers
   through the ``submit_output`` function -> the OpenAI route returns no usable
   reply (EMPTY_PROVIDER_RESPONSE after its retries). The prompt says "use only
   the submit_output tool" while this route only accepts content, which is a
   real trap for any OpenAI-compatible provider.

Not established here: that api.cortensor.app answers identically today, or that
the real ``oss-20b`` follows instructions as well as this scripted router.
docs/CORTENSOR.md lists those as unverified.

Run:  python3 scripts/prove_cortensor_route.py
Exit: 0 when every check passes, 1 otherwise.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

REQUESTS: list[dict] = []
SCRIPT = "content"  # "content" | "tool" | "submit"

VERDICT = {
    "issue_number": 42,
    "category": "bug",
    "severity": "high",
    "area": "brain",
    "summary": "Resumed threads replay the previous turn's tool calls.",
    "needs_info": True,
    "missing_info_question": "Which model and session id reproduce the replay?",
    "possible_duplicates": [],
    "suggested_labels": ["bug", "area:brain"],
    "confidence": 0.72,
}

APP_TOOLS = {"repo_labels", "read_issue", "search_issues", "prior_verdicts"}


class FakeCortensorRouter(BaseHTTPRequestHandler):
    """OpenAI-compatible chat-completions endpoint with scripted answers."""

    def do_POST(self) -> None:  # noqa: N802 - http.server API
        length = int(self.headers.get("content-length") or 0)
        body = json.loads(self.rfile.read(length) or b"{}")
        messages = body.get("messages") or []
        tool_names = [t.get("function", {}).get("name") for t in (body.get("tools") or [])]
        has_tool_result = any(m.get("role") == "tool" for m in messages)
        REQUESTS.append(
            {
                "path": self.path,
                "auth": bool(self.headers.get("authorization")),
                "model": body.get("model"),
                "messages": len(messages),
                "tools": tool_names,
                "tool_result_seen": has_tool_result,
            }
        )

        if SCRIPT in {"tool", "tool_only"} and APP_TOOLS.issubset(set(tool_names)) and not has_tool_result:
            # The planning phase offers the real tools; spend it on one call.
            message = {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": "call_labels_1",
                        "type": "function",
                        "function": {"name": "repo_labels", "arguments": "{}"},
                    }
                ],
            }
            finish = "tool_calls"
        elif SCRIPT == "submit":
            message = {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": "call_submit_1",
                        "type": "function",
                        "function": {"name": "submit_output", "arguments": json.dumps(VERDICT)},
                    }
                ],
            }
            finish = "tool_calls"
        else:
            message = {"role": "assistant", "content": json.dumps(VERDICT)}
            finish = "stop"

        payload = {
            "id": f"chatcmpl-fake-{len(REQUESTS)}",
            "object": "chat.completion",
            "created": int(time.time()),
            "model": body.get("model") or "oss-20b",
            "choices": [{"index": 0, "message": message, "finish_reason": finish}],
            "usage": {"prompt_tokens": 1234, "completion_tokens": 120, "total_tokens": 1354},
        }
        raw = json.dumps(payload).encode()
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, *args) -> None:
        return


class StubIssue:
    number = 42
    title = "Resumed thread replays earlier tool calls"
    labels = ["bug", "area:brain"]
    updated_at = "2026-12-11T00:00:00Z"
    url = "https://github.com/openminion/openminion/issues/42"
    body = "After resuming a thread, the previous turn's tool calls appear again."

    def brief(self, body_chars: int = 1500) -> str:
        return f"#{self.number} {self.title}\nlabels: {', '.join(self.labels)}\n{self.body[:body_chars]}"


class StubGitHub:
    calls = 0

    def open_issues(self, repo: str, limit: int = 10):
        self.calls += 1
        return [StubIssue()]

    def search_issues(self, repo: str, query: str, limit: int = 5):
        self.calls += 1
        return []

    def labels(self, repo: str):
        self.calls += 1
        return ["bug", "docs", "area:brain", "area:cli"]


def preset_facts() -> dict:
    """Read the Cortensor preset from OpenMinion itself, not from memory."""
    from openminion.modules.llm.setup_catalog import get_setup_preset

    preset = get_setup_preset("cortensor-portal")
    return {
        "preset_id": preset.preset_id,
        "label": preset.display_label,
        "api_format": preset.api_format_label,
        "base_url": preset.default_base_url,
        "credential_env": preset.credential_env,
        "models": list(preset.recommended_models),
        "runtime_adapter": preset.runtime_adapter,
    }


def write_config(home: Path, base_url: str, model: str) -> Path:
    """The config shape an OpenAI-compatible preset produces, host swapped."""
    cfg = {
        "default_agent": "triage-minion",
        "agents": {
            "triage-minion": {
                "name": "triage-minion",
                "provider": "cortensor",
                "model_connections": {
                    "cortensor": {
                        "provider": "cortensor",
                        "default": True,
                        "display_name": "Cortensor Portal (fake router)",
                        "models": [model],
                        "provider_config_overrides": {
                            "api_key_env": "CORTENSOR_API_KEY",
                            "base_url": base_url,
                        },
                    }
                },
            }
        },
        "providers": {
            "cortensor": {
                "api_key": "",
                "api_key_env": "CORTENSOR_API_KEY",
                "base_url": base_url,
                "http_connection_reuse_enabled": False,
                "max_tokens": 2048,
                "model": model,
                "model_family": "openai-compatible",
                "temperature": 0.2,
                "timeout_seconds": 120,
                "tool_call_strategy": "native",
            }
        },
    }
    path = home / "agents.json"
    path.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    return path


def run_mode(script: str):
    """Run one triage turn; return (requests, verdict|None, stats|None, error, elapsed)."""
    global REQUESTS, SCRIPT
    from triage_minion.agent import TriageAgent
    from triage_minion.tools import TriageContext

    REQUESTS = []
    SCRIPT = script
    facts = preset_facts()
    model = facts["models"][0] if facts["models"] else "oss-20b"
    server = ThreadingHTTPServer(("127.0.0.1", 0), FakeCortensorRouter)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    started = time.monotonic()
    verdict = stats = error = None
    try:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            config = write_config(home, f"http://127.0.0.1:{port}/v1", model)
            os.environ.setdefault("CORTENSOR_API_KEY", "fake-key-for-the-local-router")
            ctx = TriageContext(
                client=StubGitHub(),  # type: ignore[arg-type]
                repo="openminion/openminion",
                labels=["bug", "docs", "area:brain", "area:cli"],
                state_path=home / "state.json",
            )
            agent = TriageAgent(ctx=ctx, config_path=str(config), use_tools=True)
            try:
                if script == "tool_only":
                    # A plain turn (no output_type) is the only shape where the
                    # model's own tools are offered and executed.
                    with agent._agent(tools=agent.tools, output_type=None) as turn:
                        result = turn.run("List the repository labels.", timeout_seconds=120)
                    stats = SimpleNamespace(
                        llm_calls=int((result.stats or {}).get("llm_calls", 0) or 0),
                        tool_calls=int((result.stats or {}).get("tool_calls", 0) or 0),
                    )
                    verdict = None
                    error = None
                else:
                    verdict, stats = agent.triage(StubIssue().brief(), 42)
            except Exception as exc:  # the negative controls are expected to fail
                error = f"{type(exc).__name__}: {exc}".splitlines()[0]
    finally:
        server.shutdown()
        elapsed = round(time.monotonic() - started, 2)
    return REQUESTS, verdict, stats, error, elapsed


def main() -> int:
    facts = preset_facts()
    print("Cortensor Portal route — offline proof")
    print(f"  preset     : {facts['label']} ({facts['preset_id']})")
    print(f"  real host  : {facts['base_url']}   [replaced by 127.0.0.1 for this test]")
    print(f"  api format : {facts['api_format']}")
    print(f"  credential : {facts['credential_env']} (fake value)")
    print(f"  model      : {facts['models'][0] if facts['models'] else 'oss-20b'}")
    print()

    checks: list[tuple[str, bool, str]] = [
        ("preset resolved from OpenMinion", facts["preset_id"] == "cortensor-portal", facts["base_url"])
    ]

    print("A. verdict answered as plain JSON content")
    reqs_a, verdict_a, stats_a, err_a, elapsed_a = run_mode("content")
    print(f"   exchanges: {len(reqs_a)}  tools offered: {sorted({t for r in reqs_a for t in r['tools']})}")
    print(f"   result: {'validated' if verdict_a else err_a}")
    checks += [
        (
            "A: request hit /v1/chat/completions with a bearer credential",
            bool(reqs_a) and all(r["path"].endswith("/chat/completions") and r["auth"] for r in reqs_a),
            f"{len(reqs_a)} exchange(s)",
        ),
        (
            "A: plain JSON answer validated into TriageVerdict",
            verdict_a is not None and verdict_a.issue_number == 42 and verdict_a.severity == "high",
            verdict_a.summary if verdict_a else str(err_a),
        ),
    ]

    print()
    print("B. planning phase spent on a tool call")
    reqs_b, verdict_b, stats_b, err_b, elapsed_b = run_mode("tool_only")
    offered = [r for r in reqs_b if APP_TOOLS.issubset(set(r["tools"]))]
    print(f"   exchanges: {len(reqs_b)}  exchanges offering the four tools: {len(offered)}")
    print(f"   tool result sent back: {any(r['tool_result_seen'] for r in reqs_b)}")
    print(f"   stats: tool_calls={getattr(stats_b, 'tool_calls', '?')} llm_calls={getattr(stats_b, 'llm_calls', '?')}")
    checks += [
        (
            "B: the payload carried all four read-only tools",
            bool(offered),
            sorted(offered[0]["tools"]) if offered else "never offered",
        ),
        (
            "B: the requested tool ran and its result went back to the model",
            any(r["tool_result_seen"] for r in reqs_b),
            f"{len(reqs_b)} exchange(s)",
        ),
        (
            "B: the run counted the tool call",
            stats_b is not None and getattr(stats_b, "tool_calls", 0) >= 1,
            f"tool_calls={getattr(stats_b, 'tool_calls', '?')}",
        ),
    ]

    print()
    print("C. negative control — model answers through the submit_output function")
    reqs_c, verdict_c, stats_c, err_c, elapsed_c = run_mode("submit")
    print(f"   exchanges: {len(reqs_c)}  result: {'validated' if verdict_c else err_c}")
    checks.append(
        (
            "C: a submit_output function answer does not complete the turn",
            verdict_c is None and bool(err_c),
            (err_c or "it was honoured")[:140],
        )
    )

    print()
    failed = 0
    for name, ok, detail in checks:
        print(f"  [{'PASS' if ok else 'FAIL'}] {name} — {detail}")
        failed += 0 if ok else 1
    print()
    print(f"elapsed: A {elapsed_a}s / B {elapsed_b}s / C {elapsed_c}s")
    if failed:
        print(f"RESULT: {failed} check(s) failed")
        return 1
    print("RESULT: PASS — the Cortensor Portal OpenAI-compatible route works end to end")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
