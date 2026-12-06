"""PostgreSQL account storage. Each database() block is one transaction."""

from contextlib import contextmanager

import psycopg
from psycopg.rows import no_result

from .sql_rows import NamedRow


def named_rows(cursor):
    if cursor.description is None:
        return no_result
    columns = {item.name: i for i, item in enumerate(cursor.description)}
    return lambda values: NamedRow(values, columns)


def parameters(values):
    # The existing schema represents user flags as 0 or 1.
    return tuple(int(value) if isinstance(value, bool) else value for value in values)


class PostgresSession:
    def __init__(self, connection):
        self.connection = connection
        self.write_locked = False

    def lock_writes(self):
        # Preserve the existing immediate write transactions across Vercel instances.
        if not self.write_locked:
            self.connection.execute("SELECT pg_advisory_xact_lock(1207002, 4463039)")
            self.write_locked = True

    def execute(self, statement, params=()):
        if statement == "BEGIN IMMEDIATE":
            self.lock_writes()
            return
        if not statement.lstrip().upper().startswith("SELECT"):
            self.lock_writes()
        return self.connection.execute(statement.replace("?", "%s"), parameters(params))

    def executemany(self, statement, rows):
        self.lock_writes()
        with self.connection.cursor() as cursor:
            cursor.executemany(statement.replace("?", "%s"), map(parameters, rows))


@contextmanager
def database(url):
    with psycopg.connect(url, row_factory=named_rows, connect_timeout=10,
                         prepare_threshold=None) as connection:
        connection.execute("SET LOCAL ROLE service03_career_preview_app")
        connection.execute("SET LOCAL search_path TO pg_catalog, service03_career_preview, public")
        yield PostgresSession(connection)
