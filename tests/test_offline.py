"""Offline tests — no model, no network. Run: python -m unittest discover -s tests"""

from __future__ import annotations

import unittest

from triage_minion.agent import TriageAgent, _first_json_object
from triage_minion.cli import _fill_gaps, already_triaged
from triage_minion.github import GitHubClient, Issue
from triage_minion.models import TriageVerdict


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
