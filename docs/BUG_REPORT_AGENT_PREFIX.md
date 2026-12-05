# Bug report draft — `Agent.run().text` carries a speaker prefix (not yet filed)

> Prepared for filing at https://github.com/openminion/openminion/issues/new once the
> maintainers/hackathon submission owner approve posting from this account.
> Title: **`Agent.run().text` returns `<default agent name>: ` prefix — structured output can never validate raw text, and agent names are mislabelled**

**Version / environment**

- `openminion==0.1.25` (PyPI wheel), Python 3.12, Linux
- Provider: `echo` (no model, no API key) — reproduces without a credential

**Steps to reproduce**

```bash
mkdir /tmp/echo && cd /tmp/echo
openminion config init --provider echo
python - <<'PY'
from openminion import Agent
with Agent(name="probe") as a:
    r = a.run("hello")
print(repr(r.text))
PY
```

**Expected**
`'hello'` — or `'probe: hello'` if the API is meant to expose a speaker.

**Actual**
`'openminion: hello'` — the **default agent id from config**, whatever `name=` the
`Agent` was constructed with.

**Where**

`openminion/services/brain/post_execution/postprocess_response.py:276`

```python
default_agent_id = resolve_default_agent_id(self._config)
agent_name = self._config.agents[default_agent_id].name or default_agent_id
response_envelope_text = f"{agent_name}: {response_text}"
```

`openminion/api/agent.py:364` reads that body into `AgentRunResult.text`.

**Impact**

1. `output_type=` calls `model_validate_json(reply_text)` first
   (`api/agent.py:260`) and can never succeed; every structured call depends on the
   JSON-extraction fallback, and a clean JSON answer with a non-object wrapper fails.
2. Multi-agent applications mislabel output: `Agent(name="reviewer")` still reports as
   the default agent.
3. Plain-text consumers (loggers, eval harnesses, report writers) must strip a
   presentation artifact.

**Suggested fix**

Keep the message body clean in the API reply and carry the speaker in
`metadata["agent_name"]`; the console/channel formatter already renders `sender:` at
delivery (`base/channel/console.py:25`). If the prefix must stay for channel
delivery, strip it in `api/agent.py` before `_coerce_output`.

**Evidence**

- `docs/WHAT_WE_LEARNED.md` §1 (this repository) with the same repro
- The demo run in `runs/20261205T042622Z/` where every structured verdict needed the
  extraction fallback
