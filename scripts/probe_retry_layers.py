#!/usr/bin/env python3
"""Measure how many times one turn re-sends a request a provider rejects with HTTP 413.

The point is not to talk to a real provider: it is to watch OpenMinion's retry layers from the
outside, at zero cost, with a deterministic answer. A local OpenAI-compatible endpoint replies to
every call with Groq's 413 shape (`type: tokens`, `code: rate_limit_exceeded`) and a fresh
`x-request-id`, and we count the requests that arrive inside one `openminion run`.

Usage (openminion 0.1.25 installed, no API key needed):

    python scripts/probe_retry_layers.py            # prints a table and a summary
    python scripts/probe_retry_layers.py --keep     # keeps the temp project dir for inspection

What it showed on 2026-12-10 (Linux, Python 3.12, openminion==0.1.25):

    attempt  t(s)   bytes   response
    1        0.00   44795   413
    2        0.30   44795   413
    3        0.61   44795   413
    4        0.25   45207   413
    5-9      0.30-0.61 apart, 45207   413

Nine transport attempts for one turn: `modules/llm` RetryConfig (max_retries=2, backoff_ms=300)
gives three attempts per provider call, and `runtime.provider_retry_max_attempts=3` retries the
provider call itself. The request is never resized (the 412 extra bytes from attempt 4 are the
retry's failure note inside the same four-message shape). Reported in openminion/openminion#1074.
"""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import http.server
import socketserver

MOCK_ERROR = {
    "error": {
        "message": (
            "Request too large for model `openai/gpt-oss-120b` in organization `org_probe` "
            "service tier `on_demand` on tokens per minute (TPM): Limit 8000, Requested 11234, "
            "please reduce your message size and try again."
        ),
        "type": "tokens",
        "code": "rate_limit_exceeded",
    }
}


class _Handler(http.server.BaseHTTPRequestHandler):
    seen: list[dict] = []

    def do_POST(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
        length = int(self.headers.get("content-length") or 0)
        raw = self.rfile.read(length)
        try:
            body = json.loads(raw)
        except ValueError:
            body = {}
        self.seen.append(
            {
                "at": round(time.monotonic() - T0, 3),
                "path": self.path,
                "model": body.get("model"),
                "messages": len(body.get("messages") or []),
                "bytes": len(raw),
            }
        )
        payload = json.dumps(MOCK_ERROR).encode()
        self.send_response(413)
        self.send_header("content-type", "application/json")
        self.send_header("x-request-id", f"req_probe_{len(self.seen):04d}")
        self.send_header("content-length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *_args) -> None:
        pass


class _Server(socketserver.TCPServer):
    allow_reuse_address = True


def main() -> int:
    global T0
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--keep", action="store_true", help="keep the temporary project dir")
    parser.add_argument("--port", type=int, default=8766)
    args = parser.parse_args()

    server = _Server(("127.0.0.1", args.port), _Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    work = pathlib.Path(tempfile.mkdtemp(prefix="om-retry-probe-"))
    home = work / "home"
    project = work / "project"
    (project / ".openminion").mkdir(parents=True)
    home.mkdir()
    config = {
        "providers": {
            "groq": {
                "model": "openai/gpt-oss-120b",
                "api_key": "probe",
                "base_url": f"http://127.0.0.1:{args.port}/openai/v1",
            }
        },
        "agents": {"openminion": {"provider": "groq"}},
        "default_agent": "openminion",
    }
    (project / ".openminion" / "agents.json").write_text(json.dumps(config, indent=2))

    # Keep the interpreter's import path: HOME is redirected so the run uses a throwaway config.
    env = dict(os.environ, HOME=str(home), GROQ_API_KEY="probe")
    env["PYTHONPATH"] = os.pathsep.join(entry for entry in sys.path if entry)
    T0 = time.monotonic()
    try:
        result = subprocess.run(
            ["openminion", "run", "Say OK"],
            cwd=str(project),
            env=env,
            capture_output=True,
            text=True,
            timeout=300,
        )
        output = (result.stdout + result.stderr).strip().splitlines()
    except FileNotFoundError:
        print("`openminion` is not on PATH; install openminion==0.1.25 first.", file=sys.stderr)
        server.shutdown()
        return 2
    finally:
        server.shutdown()

    attempts = _Handler.seen
    print(f"{'attempt':>7} {'t(s)':>7} {'bytes':>7}  model")
    for index, attempt in enumerate(attempts, start=1):
        print(
            f"{index:>7} {attempt['at']:>7.2f} {attempt['bytes']:>7}  "
            f"{attempt['model']} ({attempt['messages']} messages)"
        )
    print()
    sizes = {attempt["bytes"] for attempt in attempts}
    models = {attempt["model"] for attempt in attempts}
    print(f"transport attempts in one turn: {len(attempts)}")
    print(f"distinct body sizes: {sorted(sizes)}")
    print(f"distinct models: {sorted(models)}")
    if output:
        print(f"final line: {output[-1][:400]}")

    if args.keep:
        print(f"project kept at {project}")
    else:
        shutil.rmtree(work, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
