"""Asynchronous GitHub REST API client with read-only diff ingestion and review publishing."""

from __future__ import annotations

import logging
from typing import Any, Self

import httpx

from pr_reviewer.config import get_settings
from pr_reviewer.errors import (
    AppError,
    GitHubAuthError,
    GitHubNotFoundError,
    GitHubRateLimitError,
)
from pr_reviewer.schemas.github import parse_github_target

logger = logging.getLogger(__name__)


def _sanitize_headers(headers: dict[str, str]) -> dict[str, str]:
    """Sanitize sensitive headers for debug logging."""
    sanitized = dict(headers)
    if "Authorization" in sanitized:
        sanitized["Authorization"] = "Bearer ***[REDACTED]***"
    return sanitized


class GitHubClient:
    """Async client for GitHub REST API v3 / v4 integration."""

    def __init__(
        self,
        token: str | None = None,
        base_url: str = "https://api.github.com",
        transport: httpx.AsyncBaseTransport | None = None,
        timeout: float = 30.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        if token is not None:
            self.token: str | None = token
        else:
            try:
                settings = get_settings()
                self.token = settings.github_token
            except Exception:
                self.token = None

        self._transport = transport
        self._timeout = timeout
        self._client: httpx.AsyncClient | None = None

    def _get_headers(
        self, accept: str = "application/vnd.github+json"
    ) -> dict[str, str]:
        headers = {
            "Accept": accept,
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "AI-PR-Reviewer",
        }
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        return headers

    def _ensure_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(
                base_url=self.base_url,
                transport=self._transport,
                timeout=self._timeout,
            )
        return self._client

    async def __aenter__(self) -> Self:
        self._ensure_client()
        return self

    async def __aexit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        await self.close()

    async def close(self) -> None:
        """Close underlying httpx.AsyncClient session."""
        if self._client is not None and not self._client.is_closed:
            await self._client.aclose()
            self._client = None

    def _handle_response_status(self, resp: httpx.Response) -> None:
        """Inspect response status and raise typed domain errors."""
        if resp.is_success:
            return

        status = resp.status_code
        url_path = resp.request.url.path

        # 1. Rate limiting check (429 or 403 with X-RateLimit-Remaining: 0 or message)
        if status == 429:
            raise GitHubRateLimitError(f"GitHub API rate limit exceeded on {url_path}")
        if status == 403:
            remaining = resp.headers.get("x-ratelimit-remaining", "")
            body_text = resp.text.lower()
            if (
                remaining == "0"
                or "rate limit" in body_text
                or "secondary rate limit" in body_text
            ):
                raise GitHubRateLimitError(
                    f"GitHub API rate limit exceeded on {url_path}"
                )
            raise AppError(
                detail=f"GitHub API access forbidden (403): {resp.text}",
                code="github_forbidden",
                status_code=403,
            )

        # 2. Authentication failure (401)
        if status == 401:
            raise GitHubAuthError(
                f"GitHub API authentication failed (401): {resp.text}"
            )

        # 3. Resource not found (404)
        if status == 404:
            raise GitHubNotFoundError(f"GitHub resource not found (404): {url_path}")

        # 4. Other API errors
        raise AppError(
            detail=f"GitHub API error ({status}): {resp.text}",
            code="github_api_error",
            status_code=status,
        )

    async def get_pull_request(
        self, owner: str, repo: str, pull_number: int
    ) -> dict[str, Any]:
        """Fetch pull request metadata read-only."""
        client = self._ensure_client()
        headers = self._get_headers("application/vnd.github+json")
        logger.debug(
            "Fetching GitHub PR metadata: %s/%s#%s with headers %s",
            owner,
            repo,
            pull_number,
            _sanitize_headers(headers),
        )

        resp = await client.get(
            f"/repos/{owner}/{repo}/pulls/{pull_number}",
            headers=headers,
        )
        self._handle_response_status(resp)
        data: dict[str, Any] = resp.json()
        return data

    async def get_pull_request_diff(
        self, owner: str, repo: str, pull_number: int
    ) -> str:
        """Fetch unified diff text for a pull request read-only."""
        client = self._ensure_client()
        headers = self._get_headers("application/vnd.github.v3.diff")
        logger.debug(
            "Fetching GitHub PR diff: %s/%s#%s with headers %s",
            owner,
            repo,
            pull_number,
            _sanitize_headers(headers),
        )

        resp = await client.get(
            f"/repos/{owner}/{repo}/pulls/{pull_number}",
            headers=headers,
        )
        self._handle_response_status(resp)
        return resp.text

    async def post_review(
        self,
        owner: str,
        repo: str,
        pull_number: int,
        body: str,
        commit_id: str | None = None,
        event: str = "COMMENT",
        comments: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Publish structured review summary and line-level comments to GitHub PR."""
        client = self._ensure_client()
        headers = self._get_headers("application/vnd.github+json")
        payload: dict[str, Any] = {
            "body": body,
            "event": event,
        }
        if commit_id:
            payload["commit_id"] = commit_id
        if comments:
            payload["comments"] = comments

        logger.info(
            "Publishing review to GitHub PR %s/%s#%s (commit: %s, comments: %d)",
            owner,
            repo,
            pull_number,
            commit_id,
            len(comments or []),
        )

        resp = await client.post(
            f"/repos/{owner}/{repo}/pulls/{pull_number}/reviews",
            headers=headers,
            json=payload,
        )
        self._handle_response_status(resp)
        data: dict[str, Any] = resp.json()
        return data

    @staticmethod
    def parse_target(target: str) -> tuple[str, str, int]:
        """Delegate target parsing helper."""
        return parse_github_target(target)
