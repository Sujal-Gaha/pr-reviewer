"""Schemas and target parser for GitHub Pull Request review operations."""

import re
from typing import Self

from pydantic import BaseModel, Field, model_validator

GITHUB_PR_URL_REGEX = re.compile(
    r"(?:https?://)?github\.com/(?P<owner>[^/]+)/(?P<repo>[^/]+)/pull/(?P<pull_number>\d+)",
    re.IGNORECASE,
)
GITHUB_SHORT_TARGET_REGEX = re.compile(
    r"^(?P<owner>[^/#\s]+)/(?P<repo>[^/#\s]+)#(?P<pull_number>\d+)$"
)


def parse_github_target(target: str) -> tuple[str, str, int]:
    """Parse GitHub target from URL or short format 'owner/repo#pull'.

    Returns (owner, repo, pull_number).
    Raises ValueError if format does not match.
    """
    cleaned = target.strip()
    match = GITHUB_PR_URL_REGEX.search(cleaned)
    if match:
        return (
            match.group("owner"),
            match.group("repo"),
            int(match.group("pull_number")),
        )

    match = GITHUB_SHORT_TARGET_REGEX.match(cleaned)
    if match:
        return (
            match.group("owner"),
            match.group("repo"),
            int(match.group("pull_number")),
        )

    raise ValueError(
        f"Invalid GitHub PR target format: {target}. Expected 'https://github.com/owner/repo/pull/123' or 'owner/repo#123'"
    )


class GitHubReviewCreate(BaseModel):
    """Payload to initiate a review from a GitHub Pull Request."""

    owner: str | None = Field(
        default=None, description="Repository owner or organization"
    )
    repo: str | None = Field(default=None, description="Repository name")
    pull_number: int | None = Field(
        default=None, ge=1, description="Pull request number"
    )
    pr_url: str | None = Field(
        default=None,
        description="Full GitHub PR URL (e.g. 'https://github.com/owner/repo/pull/123') or short reference ('owner/repo#123')",
    )
    guidelines: list[str] = Field(
        default_factory=list,
        description="Optional list of guideline rule texts to enforce during review",
    )

    @model_validator(mode="after")
    def validate_target(self) -> Self:
        if self.pr_url and self.pr_url.strip():
            try:
                parse_github_target(self.pr_url)
            except ValueError as e:
                raise ValueError(str(e)) from e
            return self

        if self.owner and self.repo and self.pull_number:
            return self

        raise ValueError(
            "Either 'pr_url' or all of ('owner', 'repo', and 'pull_number') must be provided."
        )

    def resolve_target(self) -> tuple[str, str, int]:
        """Resolve (owner, repo, pull_number) from payload fields."""
        if self.pr_url and self.pr_url.strip():
            return parse_github_target(self.pr_url)
        assert self.owner and self.repo and self.pull_number
        return self.owner.strip(), self.repo.strip(), self.pull_number
