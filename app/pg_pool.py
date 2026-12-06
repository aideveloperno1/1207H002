"""Reuse idle Neon connections; callers still open a fresh transaction per operation."""

from threading import Lock

from psycopg_pool import ConnectionPool

_pools = {}
_lock = Lock()


def connection_pool(url, row_factory):
    # Account and read-only catalog connections may have different credentials.
    key = (url, row_factory)
    with _lock:
        if key not in _pools:
            _pools[key] = ConnectionPool(
                url, kwargs={"row_factory": row_factory, "prepare_threshold": None, "connect_timeout": 8},
                min_size=0, max_size=4, max_idle=45, max_lifetime=300, timeout=10,
                check=ConnectionPool.check_connection, open=True,
            )
        return _pools[key]
