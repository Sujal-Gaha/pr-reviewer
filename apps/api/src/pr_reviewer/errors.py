"""Domain exceptions for the AI Pull Request Reviewer."""

from typing import Any


class AppError(Exception):
    """Base domain error with an HTTP status code and a machine-readable code."""

    def __init__(
        self, detail: str, code: str = "internal_error", status_code: int = 500
    ) -> None:
        super().__init__(detail)
        self.detail = detail
        self.code = code
        self.status_code = status_code

    def to_dict(self) -> dict[str, Any]:
        """Serialize error to standardized API error envelope."""
        return {
            "detail": self.detail,
            "code": self.code,
        }


class InvalidDiffError(AppError):
    def __init__(self, detail: str) -> None:
        super().__init__(detail, code="invalid_diff", status_code=422)


class ReviewNotFoundError(AppError):
    def __init__(self, review_id: str) -> None:
        detail = (
            review_id
            if review_id.startswith("Review not found")
            else f"Review not found: {review_id}"
        )
        super().__init__(detail, code="not_found", status_code=404)


class GuidelineNotFoundError(AppError):
    def __init__(self, guideline_id: str) -> None:
        detail = (
            guideline_id
            if guideline_id.startswith("Guideline not found")
            else f"Guideline not found: {guideline_id}"
        )
        super().__init__(detail, code="guideline_not_found", status_code=404)


class ReviewConflictError(AppError):
    def __init__(self, detail: str) -> None:
        super().__init__(detail, code="review_conflict", status_code=409)


class LLMOutputError(AppError):
    def __init__(self, detail: str) -> None:
        super().__init__(detail, code="llm_output_error", status_code=502)


class LLMUnavailableError(AppError):
    def __init__(self, detail: str) -> None:
        super().__init__(detail, code="llm_unavailable", status_code=503)


class GitHubRateLimitError(AppError):
    def __init__(self, detail: str = "GitHub API rate limit exceeded") -> None:
        super().__init__(detail, code="github_rate_limit", status_code=429)


class GitHubAuthError(AppError):
    def __init__(
        self, detail: str = "Invalid or missing GitHub authentication token"
    ) -> None:
        super().__init__(detail, code="github_unauthorized", status_code=401)


class GitHubNotFoundError(AppError):
    def __init__(self, detail: str = "GitHub PR or repository not found") -> None:
        super().__init__(detail, code="github_not_found", status_code=404)
