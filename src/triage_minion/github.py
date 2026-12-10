"""Minimal GitHub REST client for issue triage.

Uses only the standard library so the demo runs anywhere Python runs.
An optional GITHUB_TOKEN raises the rate limit; public read access
works without one.
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field

API = "https://api.github.com"


@dataclass
class Issue:
    number: int
    title: str
    body: str
    labels: list[str]
    comments: int
    state: str
    created_at: str
    updated_at: str
    url: str
    author: str

    def brief(self, body_chars: int = 700) -> str:
        body = " ".join((self.body or "").split())
        if len(body) > body_chars:
            body = body[:body_chars] + " …"
        labels = ", ".join(self.labels) if self.labels else "(none)"
        return (
            f"#{self.number} [{labels}] by {self.author} ({self.updated_at[:10]})\n"
            f"title: {self.title}\nbody: {body or '(empty)'}"
        )


@dataclass
class RepoSnapshot:
    repo: str
    labels: list[str]
    open_issues: list[Issue] = field(default_factory=list)
    fetched_at: float = 0.0


class GitHubError(RuntimeError):
    pass


DEFAULT_MAX_RETRY_WAIT = 60.0


def _next_link(header: str | None) -> str | None:
    """Return the rel="next" URL from a GitHub Link header, if there is one."""
    if not header:
        return None
    for part in header.split(","):
        section = part.split(";")
        if len(section) < 2:
            continue
        url = section[0].strip()
        if not (url.startswith("<") and url.endswith(">")):
            continue
        rel = [s.strip() for s in section[1:]]
        if any(r == 'rel="next"' for r in rel):
            return url[1:-1]
    return None


class GitHubClient:
    def __init__(
        self,
        token: str | None = None,
        cache_dir: str | None = None,
        max_retry_wait: float = DEFAULT_MAX_RETRY_WAIT,
    ) -> None:
        self.token = token
        self.cache_dir = cache_dir
        self.calls = 0
        # A rate-limited API can ask for a long wait. We honour the header up to
        # this many seconds and then fail with the server's own message, so a run
        # cannot hang for an hour on a shared quota.
        self.max_retry_wait = max_retry_wait

    def _get(self, path: str, params: dict[str, object] | None = None) -> object:
        url = f"{API}{path}"
        if params:
            url += "?" + urllib.parse.urlencode(params)
        payload, _headers = self._request(url, path)
        return payload

    def _retry_delay(self, exc: urllib.error.HTTPError, attempt: int) -> float | None:
        """Seconds to wait before retrying, or None when the error is final.

        `Retry-After` (secondary rate limits) and `X-RateLimit-Reset` (primary
        limit) are the server's own instruction; the fixed backoff is only the
        fallback for a 403/429 that carries neither.
        """
        if exc.code not in (403, 429) or attempt >= 2:
            return None
        headers = exc.headers or {}
        retry_after = headers.get("Retry-After")
        if retry_after:
            try:
                return max(0.0, min(float(retry_after), self.max_retry_wait))
            except (TypeError, ValueError):
                pass
        if str(headers.get("X-RateLimit-Remaining", "")).strip() == "0":
            reset = headers.get("X-RateLimit-Reset")
            try:
                wait = float(reset) - time.time() if reset else None
            except (TypeError, ValueError):
                wait = None
            if wait is not None:
                return max(0.0, min(wait, self.max_retry_wait))
        return min(5.0 * (attempt + 1), self.max_retry_wait)

    def _request(self, url: str, label: str) -> tuple[object, dict[str, str]]:
        headers = {
            "Accept": "application/vnd.github+json",
            "User-Agent": "triage-minion/0.1",
        }
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        req = urllib.request.Request(url, headers=headers)
        for attempt in range(3):
            try:
                # Count the request, not just the response: the manifest's
                # github_calls is the budget the run spent, and a retried or
                # paginated request is still a request.
                self.calls += 1
                with urllib.request.urlopen(req, timeout=30) as resp:
                    body = json.loads(resp.read().decode("utf-8"))
                    return body, {k: v for k, v in resp.headers.items()}
            except urllib.error.HTTPError as exc:
                body = exc.read().decode("utf-8", "replace")[:300]
                delay = self._retry_delay(exc, attempt)
                if delay is not None:
                    time.sleep(delay)
                    continue
                raise GitHubError(f"GET {label} -> HTTP {exc.code}: {body}") from exc
            except urllib.error.URLError as exc:
                if attempt < 2:
                    time.sleep(2)
                    continue
                raise GitHubError(f"GET {label} failed: {exc}") from exc
        raise GitHubError(f"GET {label} failed after retries")

    def _post(self, path: str, payload: dict[str, object]) -> object:
        if not self.token:
            raise GitHubError("write-back needs GITHUB_TOKEN")
        req = urllib.request.Request(
            f"{API}{path}",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Accept": "application/vnd.github+json",
                "Authorization": f"Bearer {self.token}",
                "Content-Type": "application/json",
                "User-Agent": "triage-minion/0.1",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                self.calls += 1
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", "replace")[:300]
            raise GitHubError(f"POST {path} -> HTTP {exc.code}: {body}") from exc

    def labels(self, repo: str, max_pages: int = 10) -> list[str]:
        """Every label name in the repository's own vocabulary.

        The endpoint paginates at 100 rows; a repository with more labels than
        that used to be truncated to its first page, so the model was given a
        vocabulary that was missing real labels. Follow the Link header, bounded
        so a pathological repository cannot spin the run.
        """
        url: str | None = f"{API}/repos/{repo}/labels?" + urllib.parse.urlencode({"per_page": 100})
        names: list[str] = []
        for _ in range(max_pages):
            if not url:
                break
            rows, headers = self._request(url, f"/repos/{repo}/labels")
            if not isinstance(rows, list):
                break
            names.extend(str(r.get("name", "")) for r in rows if r.get("name"))
            url = _next_link(headers.get("Link"))
        return names

    def open_issues(self, repo: str, limit: int = 30) -> list[Issue]:
        # The issues endpoint interleaves pull requests, so ask for a wider page
        # and trim after filtering. Asking for exactly ``limit`` rows returned an
        # empty set whenever the newest rows were all PRs.
        page = max(limit * 3, 30)
        rows = self._get(
            f"/repos/{repo}/issues",
            {"state": "open", "per_page": min(page, 100), "sort": "created", "direction": "desc"},
        )
        assert isinstance(rows, list)
        issues: list[Issue] = []
        for row in rows:
            if "pull_request" in row:  # the issues endpoint also lists PRs
                continue
            issues.append(
                Issue(
                    number=int(row["number"]),
                    title=str(row.get("title", "")),
                    body=str(row.get("body") or ""),
                    labels=[str(l.get("name", "")) for l in row.get("labels", [])],
                    comments=int(row.get("comments", 0)),
                    state=str(row.get("state", "open")),
                    created_at=str(row.get("created_at", "")),
                    updated_at=str(row.get("updated_at", "")),
                    url=str(row.get("html_url", "")),
                    author=str((row.get("user") or {}).get("login", "unknown")),
                )
            )
        return issues[:limit]

    def search_issues(self, repo: str, query: str, limit: int = 5) -> list[Issue]:
        data = self._get(
            "/search/issues",
            {"q": f"repo:{repo} is:issue {query}", "per_page": limit},
        )
        items = data.get("items", []) if isinstance(data, dict) else []
        return [
            Issue(
                number=int(row["number"]),
                title=str(row.get("title", "")),
                body=str(row.get("body") or ""),
                labels=[str(l.get("name", "")) for l in row.get("labels", [])],
                comments=int(row.get("comments", 0)),
                state=str(row.get("state", "open")),
                created_at=str(row.get("created_at", "")),
                updated_at=str(row.get("updated_at", "")),
                url=str(row.get("html_url", "")),
                author=str((row.get("user") or {}).get("login", "unknown")),
            )
            for row in items
        ]

    def comment(self, repo: str, number: int, body: str) -> object:
        return self._post(f"/repos/{repo}/issues/{number}/comments", {"body": body})

    def add_labels(self, repo: str, number: int, labels: list[str]) -> object:
        return self._post(f"/repos/{repo}/issues/{number}/labels", {"labels": labels})


def token_from_env() -> str | None:
    """Plain public reads work without a token; GITHUB_TOKEN raises the limit.

    Only ``GITHUB_TOKEN`` is read on purpose: the demo environment exports a
    short-lived ``GH_TOKEN`` for the ``gh`` CLI, and that value is rejected by
    api.github.com, which made a silent 401 look like a credential problem.
    """
    return os.environ.get("GITHUB_TOKEN") or None
