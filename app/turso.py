"""Expose named SQLite rows for the native libSQL driver's tuple results."""

import libsql


class NamedRow(tuple):
    def __new__(cls, values, columns):
        row = super().__new__(cls, values)
        row.columns = columns
        return row

    def keys(self):
        return self.columns.keys()

    def __getitem__(self, key):
        return super().__getitem__(self.columns[key] if isinstance(key, str) else key)


class Cursor:
    def __init__(self, cursor):
        self.cursor = cursor
        self.columns = {c[0]: i for i, c in enumerate(cursor.description or ())}

    @property
    def rowcount(self):
        return self.cursor.rowcount

    @property
    def lastrowid(self):
        return self.cursor.lastrowid

    def fetchone(self):
        row = self.cursor.fetchone()
        return None if row is None else NamedRow(row, self.columns)

    def fetchall(self):
        return [NamedRow(row, self.columns) for row in self.cursor.fetchall()]

    def __iter__(self):
        return iter(self.fetchone, None)


class Database:
    def __init__(self, url, token):
        self.connection = libsql.connect(url, auth_token=token)

    def execute(self, sql, params=()):
        return Cursor(self.connection.execute(sql, params))

    def executemany(self, sql, params):
        return self.connection.executemany(sql, params)

    def executescript(self, sql):
        return self.connection.executescript(sql)

    def __enter__(self):
        self.connection.__enter__()
        return self

    def __exit__(self, *exc):
        return self.connection.__exit__(*exc)

    def close(self):
        self.connection.close()
