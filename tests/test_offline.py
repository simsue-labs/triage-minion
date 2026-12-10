"""Offline tests — no model, no network. Run: python -m unittest discover -s tests"""

from __future__ import annotations

import io
import json
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

from triage_minion.agent import TriageAgent, _first_json_object
from triage_minion.cli import _fill_gaps, already_triaged
from triage_minion.github import GitHubClient, Issue
from triage_minion.models import TriageVerdict
from triage_minion.tools import TriageContext


def issue(number: int = 1, title: str = "Crash on start", labels=None, updated: str = "2026-12-05T00:00:00Z") -> Issue:
    return Issue(
        number=number,
        title=title,
        body="body",
        labels=labels or [],
        comments=0,
        state="open",
        created_at="2026-12-01T00:00:00Z",
        updated_at=updated,
        url="https://example.invalid",
        author="someone",
    )


class VerdictTests(unittest.TestCase):
    def test_alias_fields_are_accepted(self) -> None:
        verdict = TriageVerdict.model_validate({"type": "Bug", "labels": ["bug", "x", "y", "z"], "priority": "major"})
        self.assertEqual(verdict.category, "bug")
        self.assertEqual(verdict.suggested_labels, ["bug", "x", "y"])
        self.assertEqual(verdict.severity, "high")

    def test_severity_and_category_are_normalized(self) -> None:
        verdict = TriageVerdict.model_validate({"severity": "critical", "category": "documentation"})
        self.assertEqual(verdict.severity, "blocker")
        self.assertEqual(verdict.category, "docs")

    def test_unknown_values_fall_back(self) -> None:
        verdict = TriageVerdict.model_validate({"severity": "weird", "category": "mystery"})
        self.assertEqual(verdict.severity, "medium")
        self.assertEqual(verdict.category, "unknown")

    def test_json_object_is_extracted_from_a_prefixed_reply(self) -> None:
        text = 'openminion: here you go\n{"issue_number": 7, "category": "bug"}'
        parsed = _first_json_object(text)
        self.assertIsNotNone(parsed)
        self.assertEqual(TriageVerdict.model_validate(parsed).issue_number, 7)

    def test_first_json_object_returns_none_without_json(self) -> None:
        self.assertIsNone(_first_json_object("no json here"))


class GapFillTests(unittest.TestCase):
    def test_category_inferred_from_labels(self) -> None:
        verdict = TriageVerdict.model_validate({})
        _fill_gaps(verdict, issue(labels=["area:cli"]), ["bug", "area:cli"])
        self.assertEqual(verdict.category, "bug")  # from the title word "crash"

    def test_area_inferred_from_area_label(self) -> None:
        verdict = TriageVerdict.model_validate({"category": "bug"})
        _fill_gaps(verdict, issue(labels=["area:cli"]), ["bug"])
        self.assertEqual(verdict.area, "cli")

    def test_label_backfilled_from_vocabulary(self) -> None:
        verdict = TriageVerdict.model_validate({"category": "bug", "summary": "x"})
        _fill_gaps(verdict, issue(), ["bug", "enhancement"])
        self.assertEqual(verdict.suggested_labels, ["bug"])


class GithubParsingTests(unittest.TestCase):
    def test_pull_requests_are_filtered_and_limit_is_kept(self) -> None:
        client = GitHubClient()
        rows = [
            {"number": 10, "title": "PR", "pull_request": {}, "user": {"login": "x"}},
            {"number": 9, "title": "issue 9", "body": "", "labels": [], "comments": 0, "state": "open",
             "created_at": "", "updated_at": "", "html_url": "", "user": {"login": "x"}},
            {"number": 8, "title": "issue 8", "body": "", "labels": [], "comments": 0, "state": "open",
             "created_at": "", "updated_at": "", "html_url": "", "user": {"login": "x"}},
        ]
        client._get = lambda *a, **k: rows  # type: ignore[method-assign]
        issues = client.open_issues("owner/repo", limit=1)
        self.assertEqual([i.number for i in issues], [9])


class IdempotencyTests(unittest.TestCase):
    def test_unchanged_issue_is_skipped(self) -> None:
        state = {"owner/repo#1": {"updated_at": "2026-12-05T00:00:00Z"}}
        self.assertTrue(already_triaged(state, "owner/repo", 1, "2026-12-05T00:00:00Z"))
        self.assertFalse(already_triaged(state, "owner/repo", 1, "2026-12-06T00:00:00Z"))
        self.assertFalse(already_triaged(state, "owner/repo", 2, "2026-12-05T00:00:00Z"))


class SessionIdTests(unittest.TestCase):
    def test_session_ids_have_no_reserved_characters(self) -> None:
        class Ctx:
            repo = "openminion/openminion"
            labels: list[str] = []

        agent = TriageAgent(ctx=Ctx())  # type: ignore[arg-type]
        self.assertNotIn(":", agent.session_id)
        self.assertNotIn("/", agent.session_id)
        self.assertEqual(agent.session_id, "triage-minion-openminion-openminion")


if __name__ == "__main__":
    unittest.main()


class _FakeResponse:
    def __init__(self, payload, headers=None):
        self._body = json.dumps(payload).encode("utf-8")
        self.headers = headers or {}

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class GitHubClientTests(unittest.TestCase):
    """The two paths the external review called out: label pagination and Retry-After."""

    def test_labels_follow_link_pagination(self):
        from triage_minion import github

        pages = [
            _FakeResponse(
                [{"name": "bug"}, {"name": "area:cli"}],
                {"Link": '<https://api.github.com/repos/o/r/labels?per_page=100&page=2>; rel="next"'},
            ),
            _FakeResponse([{"name": "documentation"}], {}),
        ]
        seen = []

        def fake_urlopen(req, timeout=30):
            seen.append(req.full_url)
            return pages.pop(0)

        with mock.patch.object(github.urllib.request, "urlopen", fake_urlopen):
            names = github.GitHubClient().labels("o/r")

        self.assertEqual(names, ["bug", "area:cli", "documentation"])
        self.assertEqual(len(seen), 2)
        self.assertIn("page=2", seen[1])

    def test_retry_after_header_is_honoured(self):
        from triage_minion import github

        limited = urllib.error.HTTPError(
            "https://api.github.com/repos/o/r/labels",
            403,
            "rate limited",
            {"Retry-After": "0"},
            io.BytesIO(b'{"message":"You have exceeded a secondary rate limit"}'),
        )
        calls = []

        def fake_urlopen(req, timeout=30):
            calls.append(1)
            if len(calls) == 1:
                raise limited
            return _FakeResponse([{"name": "bug"}])

        slept = []
        with mock.patch.object(github.urllib.request, "urlopen", fake_urlopen), mock.patch.object(
            github.time, "sleep", lambda s: slept.append(s)
        ):
            names = github.GitHubClient().labels("o/r")

        self.assertEqual(names, ["bug"])
        self.assertEqual(slept, [0.0])
        self.assertEqual(len(calls), 2)

    def test_rate_limit_reset_is_capped(self):
        from triage_minion import github

        limited = urllib.error.HTTPError(
            "https://api.github.com/x",
            403,
            "rate limited",
            {"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": str(int(github.time.time()) + 3600)},
            io.BytesIO(b"{}"),
        )
        client = github.GitHubClient(max_retry_wait=30.0)
        self.assertEqual(client._retry_delay(limited, 0), 30.0)

    def test_github_calls_counts_attempts_not_only_successes(self):
        from triage_minion import github

        limited = urllib.error.HTTPError(
            "https://api.github.com/repos/o/r/labels",
            429,
            "slow down",
            {"Retry-After": "0"},
            io.BytesIO(b"{}"),
        )
        calls = []

        def fake_urlopen(req, timeout=30):
            calls.append(1)
            if len(calls) == 1:
                raise limited
            return _FakeResponse([{"name": "bug"}])

        with mock.patch.object(github.urllib.request, "urlopen", fake_urlopen), mock.patch.object(
            github.time, "sleep", lambda s: None
        ):
            client = github.GitHubClient()
            client.labels("o/r")

        self.assertEqual(client.calls, 2)

    def test_run_totals_sum_per_issue_stats(self):
        from triage_minion.report import sum_stats

        rows = [
            {"stats": {"llm_calls": 3, "tool_calls": 1, "input_tokens": 100, "output_tokens": 20, "duration_ms": 500, "retries": 1}},
            {"stats": {"llm_calls": 2, "tool_calls": 0, "input_tokens": 50, "output_tokens": 10, "duration_ms": 400}},
        ]
        totals = sum_stats(rows)
        self.assertEqual(totals["llm_calls"], 5)
        self.assertEqual(totals["input_tokens"], 150)
        self.assertEqual(totals["output_tokens"], 30)
        self.assertEqual(totals["tool_calls"], 1)
        self.assertEqual(totals["duration_ms"], 900)
        self.assertEqual(totals["retries"], 1)


class ReportTableTests(unittest.TestCase):
    def setUp(self):
        # render_report writes into run_dir, so the test must not use the cwd.
        import tempfile

        self._tmp = tempfile.TemporaryDirectory()
        self.run_dir = __import__("pathlib").Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()
    def test_pipes_and_newlines_do_not_break_the_table(self):
        from pathlib import Path

        from triage_minion.models import TriageVerdict
        from triage_minion.report import render_report

        verdict = TriageVerdict(
            issue_number=7,
            category="bug",
            severity="high",
            area="cli|core",
            summary="line1\nline2",
            suggested_labels=["bug", "area:cli|core"],
            possible_duplicates=[],
            confidence=0.5,
            needs_info=False,
            missing_info_question="",
        )
        rows = [
            {
                "issue_number": 7,
                "title": "crash | on start\nsecond line",
                "verdict": verdict,
                "stats": {"llm_calls": 1, "tool_calls": 0, "input_tokens": 1, "output_tokens": 1, "duration_ms": 1, "retries": 0},
            }
        ]
        text = render_report(repo="o/r", run_dir=self.run_dir, rows=rows, model="m", applied=[])
        row = [l for l in text.splitlines() if l.startswith("| #7")][0]
        self.assertEqual(row.count(" | "), 5)        # five column separators, so six cells
        self.assertIn("crash \\| on start second line", row)
        self.assertIn("cli\\|core", row)

    def test_missing_stat_keys_do_not_raise(self):
        from pathlib import Path

        from triage_minion.models import TriageVerdict
        from triage_minion.report import render_report

        verdict = TriageVerdict(
            issue_number=1, category="bug", severity="low", area="cli", summary="s",
            suggested_labels=[], possible_duplicates=[], confidence=0.4, needs_info=False,
            missing_info_question="",
        )
        rows = [{"issue_number": 1, "title": "t", "verdict": verdict, "stats": {"llm_calls": 1}}]
        text = render_report(repo="o/r", run_dir=self.run_dir, rows=rows, model="m", applied=[])
        self.assertIn("cost: 1 LLM calls", text)


class VerdictTurnToolTests(unittest.TestCase):
    """The verdict turn must actually hand the read-only tools to the agent.

    Until 2026-12-11 ``triage()`` passed ``tools=[]``, so a run reported
    ``0 tools`` while the README advertised repository tools. These two tests
    pin the wiring in both directions (default on, ``--no-tools`` off).
    """

    def _ctx(self):
        return TriageContext(
            client=GitHubClient(),
            repo="owner/repo",
            labels=["bug", "docs"],
            state_path=Path("/tmp/triage-minion-never-written.json"),
        )

    def _run(self, use_tools: bool):
        from triage_minion import agent as agent_module

        seen: dict = {}

        class FakeRun:
            output = TriageVerdict.model_validate({"category": "bug", "severity": "high", "summary": "s"})
            stats = {"llm_calls": 1, "tool_calls": 0}

        class FakeAgent:
            def __init__(self, **kwargs):
                seen.update(kwargs)
                self.kwargs = kwargs

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def run(self, *a, **k):
                return FakeRun()

        original = agent_module.Agent
        agent_module.Agent = FakeAgent  # type: ignore[assignment]
        try:
            triage = TriageAgent(ctx=self._ctx(), use_tools=use_tools)
            triage.triage("issue text", 7)
        finally:
            agent_module.Agent = original  # type: ignore[assignment]
        return seen

    def test_verdict_turn_receives_repository_tools(self) -> None:
        seen = self._run(use_tools=True)
        self.assertEqual(len(seen["tools"]), 4)
        names = [getattr(getattr(t, "tool_decl", None), "name", None) or getattr(t, "__name__", "") for t in seen["tools"]]
        self.assertEqual(names, ["repo_labels", "read_issue", "search_issues", "prior_verdicts"])

    def test_no_tools_flag_reproduces_the_one_shot_turn(self) -> None:
        seen = self._run(use_tools=False)
        self.assertEqual(seen["tools"], [])


class WriteBackResultTests(unittest.TestCase):
    """The write-back result must come from the tool, not from the model's prose."""

    def _run(self, *, executes: bool, text: str) -> bool:
        from triage_minion import cli as cli_module
        from triage_minion.models import TriageVerdict

        posted: list[tuple[int, str]] = []

        class FakeClient:
            def comment(self, repo, number, body):
                posted.append((number, body))

        class FakeAgent:
            def __init__(self, **kwargs):
                self.kwargs = kwargs

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def run(self, *a, **k):
                if executes:
                    self.kwargs["tools"][0](7, "which version?")
                return mock.Mock(text=text)

        verdict = TriageVerdict.model_validate(
            {"category": "bug", "summary": "s", "needs_info": True, "missing_info_question": "which version?"}
        )
        verdict.issue_number = 7
        original = cli_module.Agent
        cli_module.Agent = FakeAgent  # type: ignore[assignment]
        try:
            return cli_module.publish_turn(
                repo="owner/repo",
                verdict=verdict,
                client=FakeClient(),  # type: ignore[arg-type]
                config_path=None,
                model=None,
                approval="allow",
            )
        finally:
            cli_module.Agent = original  # type: ignore[assignment]

    def test_a_posted_comment_counts_even_when_the_summary_says_nothing(self) -> None:
        self.assertTrue(self._run(executes=True, text="Done."))

    def test_model_claiming_it_posted_does_not_count_when_the_tool_never_ran(self) -> None:
        self.assertFalse(self._run(executes=False, text="posted comment on #7"))
