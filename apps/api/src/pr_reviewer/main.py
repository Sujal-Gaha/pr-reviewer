"""Main entrypoint for running the FastAPI application."""

import uvicorn

from pr_reviewer.api.app import create_app

__all__ = ["create_app", "run"]


def run() -> None:
    """Run API server via Uvicorn factory."""
    uvicorn.run(
        "pr_reviewer.main:create_app",
        factory=True,
        host="127.0.0.1",
        port=8000,
        reload=True,
    )


if __name__ == "__main__":
    run()
