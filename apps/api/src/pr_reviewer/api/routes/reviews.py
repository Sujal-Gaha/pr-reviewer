"""Review session management REST endpoints."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from pr_reviewer.api.deps import get_service
from pr_reviewer.schemas.review import ReviewAdvanceCommand, ReviewCreate, ReviewView
from pr_reviewer.service import ReviewerService

router = APIRouter(prefix="/api/reviews", tags=["reviews"])


@router.post("", response_model=ReviewView, status_code=status.HTTP_201_CREATED)
async def create_review(
    payload: ReviewCreate,
    service: Annotated[ReviewerService, Depends(get_service)],
) -> ReviewView:
    """Initiate a new review session from a diff and start background analysis."""
    return await service.create_and_start_review(payload)


@router.get("", response_model=list[ReviewView])
async def list_reviews(
    service: Annotated[ReviewerService, Depends(get_service)],
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[ReviewView]:
    """List recent code review sessions."""
    return await service.list_reviews(limit=limit)


@router.get("/{id}", response_model=ReviewView)
async def get_review(
    id: str,
    service: Annotated[ReviewerService, Depends(get_service)],
) -> ReviewView:
    """Retrieve full details of a review session including findings and summary."""
    return await service.get_review(id)


@router.post("/{id}/advance", response_model=ReviewView)
async def advance_review(
    id: str,
    command: ReviewAdvanceCommand,
    service: Annotated[ReviewerService, Depends(get_service)],
) -> ReviewView:
    """Resume execution from human approval gate with human review decision."""
    return await service.advance_review(id, command)
