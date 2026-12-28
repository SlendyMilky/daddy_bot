"""Copy the SQLite database into the MariaDB database designated by `DATABASE_URL`.

    DATABASE_URL=mysql://... python -m daddy_bot.db.sqlite_to_mariadb [data/daddy_bot.db]

Stop the bot first, and keep the `-wal` file next to the database: it may hold the latest writes.
The source is never modified. Everything happens in one transaction, committed only if every table
ends up with the same number of rows as the source.

Can be run again: rows already copied are not duplicated. If MariaDB holds rows that differ from the
source (the bot has already written there, or the source has changed since the last copy), nothing is
written unless `--replace` is given, which discards the MariaDB rows in favour of the source.
"""

from __future__ import annotations

import argparse
import asyncio
import shutil
import sqlite3
import tempfile
from pathlib import Path

from daddy_bot.core import db
from daddy_bot.core.mariadb import MariaDBConnection

# schema_migrations is left out: each engine tracks its own schema.
TABLES = (
    "json_imports",
    "chats",
    "bibine_subscribers",
    "bibine_state",
    "bibine_polls",
    "bibine_place_state",
    "princesse_pool",
    "princesse_state",
    "princesse_history",
    "admin_sessions",
    "broadcast_log",
)


def read_sqlite(path: Path) -> dict[str, tuple[list[str], list[tuple]]]:
    """Return {table: (columns, rows)}, read from a temporary copy that includes the WAL."""
    if not path.is_file():
        raise SystemExit(f"SQLite database not found: {path}")
    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp) / "source.db"
        shutil.copyfile(path, copy)
        wal = path.with_name(path.name + "-wal")
        if wal.is_file():
            shutil.copyfile(wal, copy.with_name("source.db-wal"))
        conn = sqlite3.connect(copy)
        try:
            out = {}
            for table in TABLES:
                cur = conn.execute(f"SELECT * FROM {table}")
                out[table] = ([d[0] for d in cur.description], cur.fetchall())
            return out
        finally:
            conn.close()


async def migrate(source: Path, *, replace: bool = False) -> dict[str, int]:
    data = read_sqlite(source)
    await db.run_migrations()
    conn = await db.get_connection()
    if not isinstance(conn, MariaDBConnection):
        raise SystemExit("DATABASE_URL is not set: nothing to migrate to.")

    await conn.execute("BEGIN")
    try:
        counts: dict[str, int] = {}
        for table, (columns, rows) in data.items():
            names = ", ".join(f"`{c}`" for c in columns)
            cur = await conn.execute(f"SELECT {names} FROM {table} FOR UPDATE")
            foreign = set(await cur.fetchall()) - set(rows)
            if foreign and not replace:
                raise SystemExit(
                    f"{table}: {len(foreign)} row(s) in MariaDB differ from the source. Nothing was written. "
                    "Use --replace to discard them."
                )
            await conn.execute(f"DELETE FROM {table}")
            marks = ", ".join("?" for _ in columns)
            for row in rows:
                await conn.execute(f"INSERT INTO {table}({names}) VALUES ({marks})", row)
            cur = await conn.execute(f"SELECT COUNT(*) FROM {table}")
            counts[table] = (await cur.fetchone())[0]
            if counts[table] != len(rows):
                raise SystemExit(
                    f"{table}: {len(rows)} rows in SQLite, {counts[table]} in MariaDB. Cancelled."
                )
        await conn.commit()
    except BaseException:
        await conn.rollback()
        raise
    return counts


async def _amain(args: argparse.Namespace) -> None:
    try:
        counts = await migrate(args.source, replace=args.replace)
    finally:
        await db.close_connection()
    for table, count in counts.items():
        print(f"{table}: {count} rows")
    print(f"OK: {sum(counts.values())} rows, same counts in SQLite and MariaDB.")


def main() -> None:
    parser = argparse.ArgumentParser(description="SQLite -> MariaDB migration")
    parser.add_argument("source", nargs="?", type=Path, default=db.get_db_path())
    parser.add_argument("--replace", action="store_true", help="Discard the rows already in MariaDB")
    asyncio.run(_amain(parser.parse_args()))


if __name__ == "__main__":
    main()
