"""Domain exceptions for the AI Pull Request Reviewer."""


class AppError(Exception):
    """Base domain error with an HTTP status code and a machine-readable code."""

    def __init__(self, detail: str, code: str = "internal_error", status_code: int = 500) -> None:
        super().__init__(detail)
        self.detail = detail
        self.code = code
        self.status_code = status_code


class InvalidDiffError(AppError):
    def __init__(self, detail: str) -> None:
        super().__init__(detail, code="invalid_diff", status_code=422)


class ReviewNotFoundError(AppError):
    def __init__(self, review_id: str) -> None:
        super().__init__(f"Review not found: {review_id}", code="not_found", status_code=404)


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
    def __init__(self, detail: str) -> None:
        super().__init__(detail, code="github_rate_limit", status_code=429)
