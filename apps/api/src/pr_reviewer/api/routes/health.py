"""Health check and readiness route reporting database and model status."""

from typing import Annotated

import httpx
from fastapi import APIRouter, Depends
from pydantic import BaseModel

from pr_reviewer import __version__
from pr_reviewer.api.deps import get_current_settings
from pr_reviewer.config import Settings
from pr_reviewer.db.database import get_db_connection

router = APIRouter(tags=["health"])


class HealthResponse(BaseModel):
    status: str
    version: str
    model: str
    database: str
    ollama: str


@router.get("/api/health", response_model=HealthResponse)
async def get_health(
    settings: Annotated[Settings, Depends(get_current_settings)],
) -> HealthResponse:
    """Readiness endpoint verifying SQLite database and Ollama connectivity."""
    # 1. Check database connectivity
    db_status = "connected"
    try:
        async with get_db_connection(settings.database_path) as conn:
            await conn.execute("SELECT 1")
    except Exception:
        db_status = "unavailable"

    # 2. Check Ollama connectivity
    ollama_status = "reachable"
    try:
        async with httpx.AsyncClient(timeout=2.0) as http_client:
            resp = await http_client.get(f"{settings.ollama_base_url}/api/tags")
            if resp.status_code != 200:
                ollama_status = f"degraded (status {resp.status_code})"
    except Exception:
        ollama_status = "unavailable"

    overall_status = "ok" if db_status == "connected" else "degraded"

    return HealthResponse(
        status=overall_status,
        version=__version__,
        model=settings.ollama_model,
        database=db_status,
        ollama=ollama_status,
    )
