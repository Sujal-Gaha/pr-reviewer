"""GitHub Pull Request review management REST endpoints."""

from typing import Annotated

from fastapi import APIRouter, Depends, status

from pr_reviewer.api.deps import get_service
from pr_reviewer.schemas.github import GitHubReviewCreate
from pr_reviewer.schemas.review import ReviewView
from pr_reviewer.service import ReviewerService

router = APIRouter(prefix="/api/github", tags=["github"])


@router.post("/reviews", response_model=ReviewView, status_code=status.HTTP_201_CREATED)
async def create_github_review(
    payload: GitHubReviewCreate,
    service: Annotated[ReviewerService, Depends(get_service)],
) -> ReviewView:
    """Ingest a GitHub pull request read-only, create review session, and launch background analysis."""
    return await service.create_and_start_github_review(payload)
