"""Shared pytest fixtures: each test gets a fresh database.

SQLite in a temp file by default. With TEST_DATABASE_URL (a throwaway MariaDB database, whose
tables are dropped), the same tests run against MariaDB.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest
import pytest_asyncio

from daddy_bot.core import db as db_module


@pytest.fixture(autouse=True)
def _no_real_database(monkeypatch: pytest.MonkeyPatch):
    """Never let a DATABASE_URL from the environment or .env reach the tests."""
    monkeypatch.setenv("DATABASE_URL", "")


@pytest_asyncio.fixture
async def temp_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Reset the global connection to an empty database and run migrations."""
    monkeypatch.setenv("DATABASE_URL", os.getenv("TEST_DATABASE_URL", ""))
    # Reset module-level singletons so set_db_path is allowed.
    await db_module.close_connection()
    db_module._connection = None  # type: ignore[attr-defined]
    db_path = tmp_path / "test.db"
    db_module.set_db_path(db_path)
    if os.getenv("TEST_DATABASE_URL"):
        conn = await db_module.get_connection()
        for table in await db_module.list_tables():
            await conn.execute(f"DROP TABLE `{table}`")
    await db_module.run_migrations()
    try:
        yield db_path
    finally:
        await db_module.close_connection()
        db_module._connection = None  # type: ignore[attr-defined]
        db_module._db_path = db_module._DEFAULT_DB_PATH  # type: ignore[attr-defined]
