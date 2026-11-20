"""FastAPI dependency injection providers."""

from collections.abc import AsyncIterator
from typing import Annotated

import aiosqlite
from fastapi import Depends, Request

from pr_reviewer.config import Settings, get_settings
from pr_reviewer.db.database import get_db_connection
from pr_reviewer.db.repositories import (
    FindingRepository,
    GuidelineRepository,
    ReviewRepository,
)
from pr_reviewer.guidelines.store import GuidelineStore
from pr_reviewer.service import ReviewerService


def get_current_settings(request: Request) -> Settings:
    """Provide application settings, preferring app state if configured."""
    if hasattr(request.app.state, "settings"):
        settings: Settings = request.app.state.settings
        return settings
    if hasattr(request.app.state, "service") and hasattr(
        request.app.state.service, "settings"
    ):
        service_settings: Settings = request.app.state.service.settings
        return service_settings
    return get_settings()


async def get_db(
    settings: Annotated[Settings, Depends(get_current_settings)],
) -> AsyncIterator[aiosqlite.Connection]:
    """Provide an async SQLite database connection with referential integrity."""
    async with get_db_connection(settings.database_path) as conn:
        yield conn


async def get_review_repository(
    conn: Annotated[aiosqlite.Connection, Depends(get_db)],
) -> ReviewRepository:
    """Provide ReviewRepository bound to active request connection."""
    return ReviewRepository(conn)


async def get_finding_repository(
    conn: Annotated[aiosqlite.Connection, Depends(get_db)],
) -> FindingRepository:
    """Provide FindingRepository bound to active request connection."""
    return FindingRepository(conn)


def get_service(request: Request) -> ReviewerService:
    """Retrieve shared ReviewerService instance from FastAPI application state."""
    service: ReviewerService = request.app.state.service
    return service


async def get_guideline_repository(
    conn: Annotated[aiosqlite.Connection, Depends(get_db)],
) -> GuidelineRepository:
    """Provide GuidelineRepository bound to active request connection."""
    return GuidelineRepository(conn)


def get_guideline_store(request: Request) -> GuidelineStore:
    """Provide GuidelineStore from service or application state."""
    if hasattr(request.app.state, "service") and hasattr(
        request.app.state.service, "guideline_store"
    ):
        store: GuidelineStore = request.app.state.service.guideline_store
        return store
    if hasattr(request.app.state, "guideline_store"):
        store_app: GuidelineStore = request.app.state.guideline_store
        return store_app
    settings = get_current_settings(request)
    return GuidelineStore(persist_directory=settings.chroma_path)
