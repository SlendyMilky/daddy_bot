"""MariaDB connection exposing the small part of the aiosqlite API used by the repositories.

SQL is written once, in the SQLite dialect. Only the placeholders and the upsert clause
differ, and `to_mariadb` translates them.
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Generator, Sequence
from typing import Any
from urllib.parse import unquote, urlsplit

import aiomysql

_CONFLICT_RE = re.compile(r"ON CONFLICT\s*\([^)]*\)\s*DO UPDATE SET", re.IGNORECASE)
_EXCLUDED_RE = re.compile(r"\bexcluded\.(\w+)", re.IGNORECASE)
_QUERY_TIMEOUT = 30


def to_mariadb(sql: str) -> str:
    sql = _CONFLICT_RE.sub("ON DUPLICATE KEY UPDATE", sql)
    sql = _EXCLUDED_RE.sub(r"VALUES(\1)", sql)
    return sql.replace("?", "%s")


def parse_url(url: str) -> dict[str, Any]:
    """Split `mysql://user:password@host:3306/base` (special characters percent-encoded)."""
    parts = urlsplit(url)
    database = parts.path.lstrip("/")
    if parts.scheme not in ("mysql", "mariadb") or not parts.hostname or not parts.username or not database:
        # Never echo the URL: it contains the password.
        raise ValueError("DATABASE_URL must look like mysql://user:password@host:3306/database")
    return {
        "host": parts.hostname,
        "port": parts.port or 3306,
        "user": unquote(parts.username),
        # aiomysql sends it encoded as latin-1: decoding as latin-1 keeps the original bytes.
        "password": unquote(parts.password or "", encoding="latin-1"),
        "db": database,
    }


class _Query:
    """Result of `execute`: can be awaited or used with `async with`, like aiosqlite."""

    def __init__(self, conn: MariaDBConnection, sql: str, params: Sequence[Any]) -> None:
        self._run = lambda: conn._execute(sql, params)

    def __await__(self) -> Generator[Any, None, aiomysql.Cursor]:
        return self._run().__await__()

    async def __aenter__(self) -> aiomysql.Cursor:
        return await self._run()

    async def __aexit__(self, *_exc: object) -> None:
        return None


class MariaDBConnection:
    """One autocommit connection shared by the whole process.

    The lock is required: unlike aiosqlite, aiomysql does not queue concurrent queries.
    Cursors are buffered, so rows can be read after the lock is released.
    """

    def __init__(self, raw: aiomysql.Connection) -> None:
        self._raw = raw
        self._lock = asyncio.Lock()

    @classmethod
    async def connect(cls, url: str) -> MariaDBConnection:
        raw = await aiomysql.connect(**parse_url(url), charset="utf8mb4", autocommit=True, connect_timeout=10)
        return cls(raw)

    async def _execute(self, sql: str, params: Sequence[Any]) -> aiomysql.Cursor:
        async with self._lock, asyncio.timeout(_QUERY_TIMEOUT):
            # Reopens the connection after a server restart or `wait_timeout`, except inside a
            # transaction, which would silently lose its first statements.
            await self._raw.ping(reconnect=not self._raw.get_transaction_status())
            cur = await self._raw.cursor()
            await cur.execute(to_mariadb(sql), tuple(params) or None)
            return cur

    def execute(self, sql: str, params: Sequence[Any] = ()) -> _Query:
        return _Query(self, sql, params)

    async def executescript(self, script: str) -> None:
        for statement in script.split(";"):
            if statement.strip():
                await self.execute(statement)

    async def commit(self) -> None:
        # Only an explicit BEGIN needs it: everything else is autocommitted.
        async with self._lock:
            if self._raw.get_transaction_status():
                await self._raw.commit()

    async def rollback(self) -> None:
        async with self._lock:
            if self._raw.get_transaction_status():
                await self._raw.rollback()

    async def close(self) -> None:
        async with self._lock:
            await self._raw.ensure_closed()
