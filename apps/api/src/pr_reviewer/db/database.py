"""Database connection manager and schema initialization backed by aiosqlite."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import aiosqlite

from pr_reviewer.config import get_settings

SCHEMA_PATH = Path(__file__).parent / "schema.sql"


async def configure_connection(conn: aiosqlite.Connection) -> None:
    """Enforce strict referential integrity and WAL performance pragmas."""
    await conn.execute("PRAGMA foreign_keys = ON;")
    await conn.execute("PRAGMA journal_mode = WAL;")
    await conn.execute("PRAGMA busy_timeout = 5000;")
    await conn.execute("PRAGMA synchronous = NORMAL;")
    conn.row_factory = aiosqlite.Row


def resolve_db_path(db_path: str | Path | None = None) -> str:
    """Resolve database path, ensuring parent directory exists if referencing a filesystem path."""
    resolved = str(db_path) if db_path is not None else get_settings().database_path
    if resolved != ":memory:" and not resolved.startswith("file:"):
        path_obj = Path(resolved)
        path_obj.parent.mkdir(parents=True, exist_ok=True)
    return resolved


@asynccontextmanager
async def get_db_connection(
    db_path: str | Path | None = None,
) -> AsyncIterator[aiosqlite.Connection]:
    """Provide an async SQLite connection with foreign keys and WAL enabled."""
    target_path = resolve_db_path(db_path)
    async with aiosqlite.connect(target_path) as conn:
        await configure_connection(conn)
        yield conn


async def init_db(
    db_path: str | Path | None = None,
    schema_path: str | Path | None = None,
) -> None:
    """Execute schema DDL to create tables and indices."""
    target_schema = Path(schema_path) if schema_path is not None else SCHEMA_PATH
    ddl = target_schema.read_text(encoding="utf-8")

    async with get_db_connection(db_path) as conn:
        await conn.executescript(ddl)
        await conn.commit()


class DatabaseManager:
    """Convenience wrapper for database connection lifecycles and transactions."""

    def __init__(self, db_path: str | Path | None = None) -> None:
        self.db_path = resolve_db_path(db_path)

    async def initialize(self) -> None:
        await init_db(self.db_path)

    @asynccontextmanager
    async def connect(self) -> AsyncIterator[aiosqlite.Connection]:
        async with get_db_connection(self.db_path) as conn:
            yield conn
