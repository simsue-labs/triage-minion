# Filed upstream — openminion/openminion#999

**Issue:** https://github.com/openminion/openminion/issues/999
**Fix PR:** https://github.com/openminion/openminion/pull/1000
**Filed:** 2026-12-05, from the account `simsue-labs`
**Version:** `openminion==0.1.25`, Python 3.12, `echo` provider (no model, no API key)

## Summary

A memory scope value may only contain `A-Za-z0-9._:-`, but a session id is chosen
by the application. A session named `owner/repo` or `app:owner/repo` cannot form
`session:<id>`: the scope parser raises, the capsule builder catches it, and the
turn completes with no memory and no error. `degraded` /
`memory_context_build_failed` in the turn metadata is indistinguishable from a
transient store error, and the cause appears only in a WARNING log line.

Only `/`, whitespace, `@` and non-ASCII are affected — `:` is legal in a scope
value, so `app:thing` keeps its memory and `owner/repo` loses it.

## Reproduction

```bash
mkdir /tmp/scope && cd /tmp/scope
openminion config init --provider echo
openminion run --session "triage:owner/repo" --runtime-source inproc --json "hello"
```

Turn metadata:

```json
{
  "memory_context_status": "degraded",
  "memory_context_reason": "memory_context_build_failed",
  "memory_context_spans": "[]"
}
```

WARNING: `memory.build_context_with_metadata failed ... error=invalid scope:
'session:triage:owner/repo'`.

## Fix (PR #1000)

One mapping, `openminion.base.memory_scope.session_scope`, used at the 30 places a
session scope is assembled. Ids the grammar accepts are unchanged, so existing
records keep their scope; any other id keeps a readable prefix plus a digest of
the original id (`owner/repo` -> `session:owner_repo.65e817eec8cd71ed`), which is
deterministic, idempotent and unique between ids.

Validated locally: `tests/memory` plus the related integration suites — 1000
passed, 48 skipped; both architecture validators pass; `memory_context_status`
goes from `degraded` to `healthy` for the repro above.
