"""SQLite connection, migration bootstrap, and write transactions."""

from __future__ import annotations

import sqlite3
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

MIGRATION_VERSION = "001_init"
MIGRATION_SQL = Path(__file__).resolve().parent / "migrations" / "001_init.sql"


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def connect(db_path: str) -> sqlite3.Connection:
    connection = sqlite3.connect(db_path, timeout=5.0, isolation_level=None)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA busy_timeout = 5000")
    connection.execute("PRAGMA journal_mode = WAL").fetchone()
    return connection


SCHEMA_MIGRATIONS_DDL = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    version TEXT PRIMARY KEY,
    applied_at TEXT NOT NULL
)
"""


def sql_statements(script: str) -> list[str]:
    """Split a migration script into statements. Skips full-line comments."""
    statements: list[str] = []
    buffer: list[str] = []
    for line in script.splitlines():
        stripped = line.strip()
        if stripped.startswith("--"):
            continue
        buffer.append(line)
        if stripped.endswith(";"):
            statement = "\n".join(buffer).strip()
            if statement.endswith(";"):
                statement = statement[:-1].strip()
            if statement:
                statements.append(statement)
            buffer = []
    trailing = "\n".join(buffer).strip().rstrip(";").strip()
    if trailing:
        statements.append(trailing)
    return statements


def apply_migration(
    connection: sqlite3.Connection,
    version: str,
    statements: list[str],
    applied_at: str,
) -> None:
    """Check, apply, and record one migration in a single write transaction.

    A second connection blocks on BEGIN IMMEDIATE until this commit, then sees
    the version row and does not insert it again. A failed statement rolls the
    version row and any new tables back together.
    """
    with transaction(connection):
        connection.execute(SCHEMA_MIGRATIONS_DDL)
        already = connection.execute(
            "SELECT 1 FROM schema_migrations WHERE version = ?",
            (version,),
        ).fetchone()
        if already is not None:
            return
        for statement in statements:
            connection.execute(statement)
        connection.execute(
            "INSERT INTO schema_migrations (version, applied_at) VALUES (?, ?)",
            (version, applied_at),
        )


def _is_locked(exc: BaseException) -> bool:
    return isinstance(exc, sqlite3.OperationalError) and "locked" in str(exc).lower()


def init_db(db_path: str) -> None:
    """Apply migration 001 if it has not been recorded. Safe to run again.

    Two processes can open the file together. The migration itself is one write
    transaction. A lock while the other process is still inside that transaction,
    or while journal mode is being set, is retried until the attempt succeeds.
    """
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    statements = sql_statements(MIGRATION_SQL.read_text(encoding="utf-8"))
    deadline = time.monotonic() + 5
    while True:
        try:
            connection = connect(db_path)
        except sqlite3.OperationalError as exc:
            if not _is_locked(exc) or time.monotonic() >= deadline:
                raise
            time.sleep(0.02)
            continue
        try:
            apply_migration(
                connection,
                MIGRATION_VERSION,
                statements,
                utc_now(),
            )
            return
        except sqlite3.OperationalError as exc:
            if not _is_locked(exc) or time.monotonic() >= deadline:
                raise
            time.sleep(0.02)
        finally:
            connection.close()


@contextmanager
def transaction(connection: sqlite3.Connection):
    connection.execute("BEGIN IMMEDIATE")
    try:
        yield
    except Exception:
        try:
            connection.execute("ROLLBACK")
        except sqlite3.Error:
            pass
        raise
    else:
        try:
            connection.execute("COMMIT")
        except Exception:
            try:
                connection.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise
