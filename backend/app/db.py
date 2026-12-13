"""One shared pool of database connections for the whole backend.

A pool reuses a few open connections instead of opening a new one per request, which matters under load.
"""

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
            max_size=10,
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
