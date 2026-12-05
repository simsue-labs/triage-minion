"""Triage verdict schema used as OpenMinion structured output.

The model is asked for exact keys, but different models drift (``type`` instead
of ``category``, ``labels`` instead of ``suggested_labels``). Aliases and
defaults keep a sensible verdict instead of throwing the whole turn away; the
strict key list still lives in the agent instructions.
"""

from __future__ import annotations

from pydantic import AliasChoices, BaseModel, ConfigDict, Field


class TriageVerdict(BaseModel):
    """One triage decision for one GitHub issue."""

    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    issue_number: int = Field(default=0, description="The issue number this verdict is about.")
    category: str = Field(
        default="unknown",
        validation_alias=AliasChoices("category", "type", "kind"),
        description="One of: bug, feature, docs, question, chore.",
    )
    severity: str = Field(
        default="medium",
        validation_alias=AliasChoices("severity", "priority", "impact"),
        description="One of: blocker, high, medium, low.",
    )
    area: str = Field(
        default="unknown",
        validation_alias=AliasChoices("area", "component", "subsystem"),
        description="Short subsystem guess, one or two words.",
    )
    summary: str = Field(
        default="",
        validation_alias=AliasChoices("summary", "description", "one_line"),
        description="One sentence, at most 25 words, for a maintainer.",
    )
    needs_info: bool = Field(
        default=False,
        validation_alias=AliasChoices("needs_info", "needs_information", "needs_more_info"),
        description="True when the report lacks information a maintainer would need.",
    )
    missing_info_question: str = Field(
        default="",
        validation_alias=AliasChoices("missing_info_question", "question", "ask"),
        description="The single question to ask the reporter when needs_info is true, else an empty string.",
    )
    possible_duplicates: list[int] = Field(
        default_factory=list,
        validation_alias=AliasChoices("possible_duplicates", "duplicates", "duplicate_of"),
        description="Issue numbers that look like the same problem, judged only from the issue text given.",
    )
    suggested_labels: list[str] = Field(
        default_factory=list,
        validation_alias=AliasChoices("suggested_labels", "labels", "label_suggestions"),
        description="Labels from the repository vocabulary that fit this issue, at most three.",
    )
    confidence: float = Field(
        default=0.5,
        validation_alias=AliasChoices("confidence", "score"),
        description="0.0-1.0 confidence in this verdict.",
    )

    def model_post_init(self, __context: object) -> None:  # noqa: D401
        self.severity = _normalize_severity(self.severity)
        self.category = _normalize_category(self.category, self.suggested_labels)
        self.suggested_labels = [str(label) for label in self.suggested_labels][:3]
        if len(self.summary) > 280:
            self.summary = self.summary[:277].rstrip() + " …"


SEVERITY_MAP = {
    "blocker": "blocker",
    "critical": "blocker",
    "urgent": "blocker",
    "high": "high",
    "major": "high",
    "medium": "medium",
    "moderate": "medium",
    "normal": "medium",
    "low": "low",
    "minor": "low",
    "trivial": "low",
    "cosmetic": "low",
}


def _normalize_severity(value: str) -> str:
    return SEVERITY_MAP.get(str(value).strip().lower(), "medium")


def _normalize_category(value: str, labels: list[str]) -> str:
    text = str(value).strip().lower()
    mapped = _category_word(text)
    if mapped:
        return mapped
    for label in labels:
        mapped = _category_word(str(label).lower())
        if mapped:
            return mapped
    return "chore" if text in {"task", "refactor", "maintenance"} else "unknown"


def _category_word(text: str) -> str | None:
    for word, category in (
        ("bug", "bug"),
        ("error", "bug"),
        ("feature", "feature"),
        ("enhancement", "feature"),
        ("doc", "docs"),
        ("question", "question"),
        ("chore", "chore"),
    ):
        if word in text:
            return category
    return None


class DuplicateCheck(BaseModel):
    """Bounded second opinion from the duplicate-detective subagent."""

    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    issue_number: int = Field(description="Issue under review.")
    duplicate_of: list[int] = Field(
        default_factory=list,
        validation_alias=AliasChoices("duplicate_of", "duplicates", "same_as"),
        description="Issue numbers that are genuinely the same problem.",
    )
    reasoning: str = Field(
        default="",
        validation_alias=AliasChoices("reasoning", "reason", "explanation"),
        description="Two sentences at most.",
    )
