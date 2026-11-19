"""Server-Sent Events (SSE) streaming endpoint for review progress."""

from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse

from pr_reviewer.api.deps import get_service
from pr_reviewer.schemas.events import format_sse
from pr_reviewer.service import ReviewerService

router = APIRouter(prefix="/api/reviews", tags=["stream"])


@router.get("/{id}/stream", response_class=StreamingResponse)
async def stream_review(
    id: str,
    service: Annotated[ReviewerService, Depends(get_service)],
) -> StreamingResponse:
    """Stream real-time analysis progress and discovered findings as Server-Sent Events."""

    async def event_generator() -> AsyncIterator[str]:
        async for event in service.subscribe_events(id):
            yield format_sse(event)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
