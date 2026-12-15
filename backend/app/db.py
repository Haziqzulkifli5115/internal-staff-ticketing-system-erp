"""One shared pool of database connections for the whole backend.

A pool reuses a few open connections instead of opening a new one per request, which matters under load.

Every query on protected data goes through user_db() or system_db(). They open a transaction and tell
PostgreSQL who is asking; row-level security (db/migrations/005_row_level_security.sql) does the rest.
The setting only lasts for that transaction, so it never leaks to the next request using the connection.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from uuid import UUID

from psycopg import Connection
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from app.config import get_settings

_pool: ConnectionPool | None = None


def open_pool() -> ConnectionPool:
    global _pool
    if _pool is None:
        _pool = ConnectionPool(
            get_settings().db_conninfo,
            min_size=1,
            max_size=get_settings().db_pool_size,
            kwargs={"row_factory": dict_row},
            open=False,
        )
        # wait=False: the API still starts if the database is down; /health then reports it.
        _pool.open(wait=False)
    return _pool


def get_pool() -> ConnectionPool:
    return _pool or open_pool()


def close_pool() -> None:
    global _pool
    if _pool is not None:
        _pool.close()
        _pool = None


@contextmanager
def user_db(user_id: UUID | str) -> Iterator[Connection]:
    """Run queries as a logged-in user: they see and change only what their role allows."""
    with get_pool().connection() as conn, conn.transaction():
        conn.execute(
            "SELECT set_config('app.user_id', %s::text, true), set_config('app.role', '', true)",
            (str(user_id),),
        )
        yield conn


@contextmanager
def system_db() -> Iterator[Connection]:
    """Run queries as the system (AI agent, e-mail worker, sign-up). Use only where no user is acting."""
    with get_pool().connection() as conn, conn.transaction():
        conn.execute("SELECT set_config('app.user_id', '', true), set_config('app.role', 'system', true)")
        yield conn
