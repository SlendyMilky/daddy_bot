"""MariaDB backend. Tests that need a server are skipped without TEST_DATABASE_URL."""

from __future__ import annotations

import asyncio
import os
import sqlite3
from pathlib import Path

import pytest

from daddy_bot.core import db
from daddy_bot.core.mariadb import parse_url, to_mariadb
from daddy_bot.db.repositories import bibine_repo, broadcast_repo, chats_repo, princesse_repo
from daddy_bot.db.sqlite_to_mariadb import TABLES, migrate
from daddy_bot.web import sessions

needs_mariadb = pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not set")


def test_upsert_translation():
    sql = "INSERT INTO t(a, b) VALUES (?, ?) ON CONFLICT(a) DO UPDATE SET b=COALESCE(excluded.b, t.b)"
    assert (
        to_mariadb(sql)
        == "INSERT INTO t(a, b) VALUES (%s, %s) ON DUPLICATE KEY UPDATE b=COALESCE(VALUES(b), t.b)"
    )


def test_parse_url_decodes_password_and_hides_it_on_error():
    assert parse_url("mysql://bot:p%40ss%2F@10.0.0.1/base") == {
        "host": "10.0.0.1",
        "port": 3306,
        "user": "bot",
        "password": "p@ss/",
        "db": "base",
    }
    with pytest.raises(ValueError) as exc:
        parse_url("postgres://bot:secret@host/base")
    assert "secret" not in str(exc.value)


def test_each_migration_exists_for_both_engines():
    sqlite = [version for version, _ in db._migration_files(db._MIGRATIONS_DIR)]
    assert sqlite == [version for version, _ in db._migration_files(db._MIGRATIONS_DIR / "mariadb")]


# The next three run on both engines.


async def test_chats_sessions_and_logs(temp_db):
    assert await chats_repo.upsert_chat(-1001234567890, "supergroup", "Été 🍺", None)
    before = (await chats_repo.list_chats())[0].last_seen_at
    assert await chats_repo.upsert_chat(-1001234567890, "supergroup", "Hiver", "h", touch_last_seen=False)
    chat = (await chats_repo.list_chats())[0]
    assert (chat.title, chat.last_seen_at) == ("Hiver", before)
    assert await chats_repo.count_chats() == 1

    sid = await sessions.create_session(user_id=8_000_000_000, ttl_hours=1)
    assert (await sessions.get_session(sid))["user_id"] == 8_000_000_000
    assert await sessions.get_session(sid.swapcase()) is None
    await sessions.create_session(user_id=1, ttl_hours=-1)
    assert await sessions.purge_expired_sessions() == 1

    for i in range(3):
        await broadcast_repo.record(1, -100, f"message {i}", True)
    assert [r["message_preview"] for r in await broadcast_repo.list_recent(2)] == ["message 2", "message 1"]


async def test_history_is_capped(temp_db):
    for i in range(203):
        await princesse_repo.record_send(-1, i, "voix.ogg")
    history = await princesse_repo.list_history(500)
    assert len(history) == 200
    assert history[0]["user_id"] == 202


async def test_concurrent_queries(temp_db):
    await asyncio.gather(
        *(bibine_repo.set_state(f"k{i}", str(i)) for i in range(50)),
        *(chats_repo.count_chats() for _ in range(50)),
    )
    assert await bibine_repo.all_state() == {f"k{i}": str(i) for i in range(50)}


async def test_crashed_scheduler_is_restarted(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "0:test")
    from daddy_bot import main

    monkeypatch.setattr(main, "_SCHEDULER_RETRY_SECONDS", 0)
    calls = []

    async def scheduler(bot):
        calls.append(bot)
        if len(calls) < 3:
            raise ConnectionError("database down")

    await main._keep_running(scheduler, "bot")
    assert calls == ["bot"] * 3


@needs_mariadb
async def test_reconnects_after_lost_connection(temp_db):
    conn = await db.get_connection()
    with pytest.raises(Exception):
        await conn.execute("KILL CONNECTION_ID()")
    await bibine_repo.set_state("k", "v")
    assert await bibine_repo.get_state("k") == "v"


@needs_mariadb
async def test_cancelled_query_does_not_shift_results(temp_db):
    conn = await db.get_connection()
    with pytest.raises(TimeoutError):
        await asyncio.wait_for(conn.execute("SELECT SLEEP(5)"), 0.2)
    async with conn.execute("SELECT 42") as cur:
        assert await cur.fetchone() == (42,)


@pytest.fixture
def source(tmp_path: Path):
    """SQLite database whose rows are still only in the WAL, as when the bot is killed."""
    path = tmp_path / "source.db"
    conn = sqlite3.connect(path, isolation_level=None)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.executescript((db._MIGRATIONS_DIR / "0001_init.sql").read_text())
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    conn.execute("PRAGMA wal_autocheckpoint=0")
    conn.execute("INSERT INTO chats VALUES (-1001234567890, 'supergroup', 'Été 🍺', NULL, NULL)")
    conn.execute("INSERT INTO json_imports VALUES ('chats.json', '2026-01-01', 'abc', 1)")
    conn.execute("INSERT INTO bibine_subscribers VALUES (8000000000, 'Zoé', 'zoe', '2026-01-01 10:00:00')")
    conn.executemany("INSERT INTO bibine_state VALUES (?, ?)", [("k", "1"), ("K", "2")])
    conn.execute("INSERT INTO bibine_polls VALUES (-100, 7, 'ping', '{\"a\": 1}', '2026-01-01 10:00:00')")
    conn.execute("INSERT INTO bibine_place_state VALUES (-100, '2026-W01', NULL, '[]')")
    conn.execute("INSERT INTO princesse_pool VALUES (-100, 5, 'Léa', NULL, '2026-01-01 10:00:00')")
    conn.execute("INSERT INTO princesse_state VALUES ('slot', '2026-01-01')")
    conn.executemany(
        "INSERT INTO princesse_history VALUES (?, '2026-01-01', -100, 5, 'a.ogg')", [(41,), (42,)]
    )
    conn.execute("INSERT INTO admin_sessions VALUES ('Sid', 1, '2026-01-01 10:00:00', '2027-01-01')")
    conn.execute("INSERT INTO broadcast_log VALUES (9, '2026-01-01', 1, -100, 'salut', 1)")
    yield path
    conn.close()


@needs_mariadb
async def test_migration(temp_db, source: Path):
    expected = dict.fromkeys(TABLES, 1) | {"bibine_state": 2, "princesse_history": 2}
    assert await migrate(source) == expected
    assert await migrate(source) == expected
    assert (await chats_repo.list_chats())[0].title == "Été 🍺"
    assert await bibine_repo.all_state() == {"k": "1", "K": "2"}

    # New rows continue after the copied ids.
    await princesse_repo.record_send(-100, 5, "b.ogg")
    assert (await princesse_repo.list_history())[0]["id"] == 43

    # The bot has written since: refused, and nothing is lost.
    with pytest.raises(SystemExit, match="princesse_history"):
        await migrate(source)
    assert len(await princesse_repo.list_history()) == 3
    assert await migrate(source, replace=True) == expected


async def test_migration_needs_database_url(tmp_path: Path, source: Path):
    await db.close_connection()
    db.set_db_path(tmp_path / "other.db")
    try:
        with pytest.raises(SystemExit, match="DATABASE_URL"):
            await migrate(source)
    finally:
        await db.close_connection()
        db._db_path = db._DEFAULT_DB_PATH
