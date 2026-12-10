# Running TriageMinion on Cortensor Portal

Cortensor's Portal is an OpenAI-compatible API, and OpenMinion ships a preset for
it, so TriageMinion needs no code change to run on Cortensor. This page gives the
exact configuration, what was verified without a key, and what was not.

## The preset, read from OpenMinion itself

`openminion/modules/llm/setup_catalog.py` defines `cortensor-portal`:

| field | value |
| --- | --- |
| preset id | `cortensor-portal` |
| API format | OpenAI-compatible Portal API |
| base URL | `https://api.cortensor.app/v1` |
| credential | `CORTENSOR_API_KEY` |
| recommended model | `oss-20b` |
| runtime adapter | `openai` |
| docs | https://docs-v2.cortensor.network/products/portal-and-api-gateway/ |

A second preset, `cortensor-router`, talks to a router node directly
(`http://127.0.0.1:8080/api/v2/completions`) and is **not** OpenAI-compatible;
TriageMinion has not been run against it and this page makes no claim about it.

## Setup

```bash
export CORTENSOR_API_KEY=...          # Portal key
openminion setup --provider cortensor-portal --model oss-20b --no-chat   # see note below
python -m triage_minion.cli --repo openminion/openminion --limit 3
```

`openminion setup` accepts the preset id `cortensor-portal` (the interactive menu
lists it as *Cortensor Portal*). It writes `.openminion/agents.json`; the CLI
picks that file up automatically. If you would rather write the file yourself,
this is the shape the app can read (verified by the proof script):

```json
{
  "default_agent": "triage-minion",
  "agents": {
    "triage-minion": {
      "name": "triage-minion",
      "provider": "cortensor",
      "model_connections": {
        "cortensor": {
          "provider": "cortensor",
          "default": true,
          "models": ["oss-20b"],
          "provider_config_overrides": {
            "api_key_env": "CORTENSOR_API_KEY",
            "base_url": "https://api.cortensor.app/v1"
          }
        }
      }
    }
  },
  "providers": {
    "cortensor": {
      "api_key": "",
      "api_key_env": "CORTENSOR_API_KEY",
      "base_url": "https://api.cortensor.app/v1",
      "model": "oss-20b",
      "model_family": "openai-compatible",
      "max_tokens": 2048,
      "temperature": 0.2,
      "timeout_seconds": 120,
      "tool_call_strategy": "native"
    }
  }
}
```

## What is verified, and how

`scripts/prove_cortensor_route.py` (also `make cortensor`, and step 4/4 of
`scripts/verify-offline.sh`) runs the real provider path against a local server
that speaks the OpenAI wire format. Only the host is replaced. It prints one
PASS/FAIL line per claim; the committed output is
`docs/evidence/cortensor-route-2026-12-11.txt`.

| claim | result |
| --- | --- |
| the preset resolves to `cortensor-portal` / `https://api.cortensor.app/v1` | PASS |
| requests go to `POST /v1/chat/completions` with a bearer credential | PASS (4 exchanges) |
| a plain-JSON verdict answer validates into `TriageVerdict` | PASS |
| a turn with no `output_type` offers all four read-only tools | PASS |
| the requested tool is executed and its result is sent back | PASS (`tool_calls=1`) |

## Two things that will bite you on any OpenAI-compatible provider

Both were measured on 2026-12-11 with OpenMinion 0.1.25 and are reproducible with
the script above.

1. **A verdict turn cannot call your tools.** With `output_type=TriageVerdict`,
   OpenMinion advertises a single function, `submit_output`, and its system
   message says "use only the submit_output tool". The four repository tools are
   never in that payload, which is why every live run in `runs/` reports
   `tool_calls: 0`. The tools are offered only on a turn without `output_type`.
   TriageMinion therefore keeps them for the duplicate-detective subagent and
   documents the limit instead of implying the verdict turn used them.
2. **The prompt asks for a function call the OpenAI route does not accept.**
   Answering *through* `submit_output` (a normal `tool_calls` response) ends with
   `ProviderError: EMPTY_PROVIDER_RESPONSE` after the provider layer's retries.
   What works is answering with the JSON object as plain content; OpenMinion then
   validates it. `agent.py` already retries with a "reply with the bare JSON"
   nudge, which is why the app is stable on this route.

## Not verified (needs a key and credits)

* that `api.cortensor.app` answers identically today (endpoint, model id, rate
  limits, error shape);
* that the real `oss-20b` follows the triage instructions as reliably as the
  scripted router in the proof;
* `cortensor-router` (the non-OpenAI completion format).

The honest summary: the route is exercised end to end against the SDK's own
preset and config, and the remaining risk is the remote service's behaviour, not
TriageMinion's integration code.
