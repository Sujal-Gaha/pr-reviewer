"""API route modules."""

from pr_reviewer.api.routes.health import router as health_router
from pr_reviewer.api.routes.reviews import router as reviews_router
from pr_reviewer.api.routes.stream import router as stream_router

__all__ = ["health_router", "reviews_router", "stream_router"]
