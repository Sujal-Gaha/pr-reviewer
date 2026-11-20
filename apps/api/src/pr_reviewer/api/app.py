"""FastAPI application factory, lifespan management, CORS, and exception envelopes."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from pr_reviewer import __version__
from pr_reviewer.api.deps import get_current_settings
from pr_reviewer.api.routes.github import router as github_router
from pr_reviewer.api.routes.guidelines import router as guidelines_router
from pr_reviewer.api.routes.health import router as health_router
from pr_reviewer.api.routes.reviews import router as reviews_router
from pr_reviewer.api.routes.stream import router as stream_router
from pr_reviewer.config import Settings, get_settings
from pr_reviewer.errors import AppError
from pr_reviewer.logging_setup import configure_logging
from pr_reviewer.service import ReviewerService


def create_app(
    service: ReviewerService | None = None,
    settings: Settings | None = None,
) -> FastAPI:
    """Create and configure FastAPI application instance with lifespan and error handlers."""
    app_settings = settings or get_settings()
    effective_settings = (
        service.settings
        if service is not None and hasattr(service, "settings")
        else app_settings
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        configure_logging()
        # Initialize review orchestration service
        svc = service or ReviewerService(settings=effective_settings)
        await svc.initialize()
        app.state.service = svc
        app.state.settings = effective_settings

        yield

        # Graceful shutdown
        await svc.close()

    app = FastAPI(
        title="AI Pull Request Reviewer API",
        version=__version__,
        description="Production REST API, relational persistence, and SSE streaming for AI PR reviews.",
        lifespan=lifespan,
    )

    app.state.settings = effective_settings
    app.dependency_overrides[get_current_settings] = lambda: effective_settings

    # CORS Middleware
    app.add_middleware(
        CORSMiddleware,
        allow_origins=app_settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Global Exception Handlers ensuring {detail: str, code: str} envelope
    @app.exception_handler(AppError)
    async def app_error_handler(_request: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content=exc.to_dict(),
        )

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(
        _request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content={
                "detail": str(exc),
                "code": "validation_error",
            },
        )

    # Register Routers
    app.include_router(health_router)
    app.include_router(reviews_router)
    app.include_router(github_router)
    app.include_router(stream_router)
    app.include_router(guidelines_router)

    return app
