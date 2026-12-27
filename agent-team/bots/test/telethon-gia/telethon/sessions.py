"""A session file like the one of Telethon: it keeps the login, how far the updates went, and every person it was told about."""
import os
import sqlite3
from types import SimpleNamespace


class SQLiteSession:
    def __init__(self, session_id):
        self.filename = session_id + ".session"
        self._conn = None
        self._cursor().executescript("""
            CREATE TABLE IF NOT EXISTS sessions (auth_key TEXT);
            CREATE TABLE IF NOT EXISTS entities (id INTEGER PRIMARY KEY, hash INTEGER, username TEXT, phone TEXT, name TEXT);
            CREATE TABLE IF NOT EXISTS update_state (id INTEGER PRIMARY KEY, pts INTEGER);""")

    def _cursor(self):
        if self._conn is None:
            self._conn = sqlite3.connect(self.filename, check_same_thread=False)
        return self._conn

    @property
    def auth_key(self):
        row = self._cursor().execute("SELECT auth_key FROM sessions").fetchone()
        return row and row[0]

    @auth_key.setter
    def auth_key(self, value):
        self._cursor().execute("DELETE FROM sessions")
        self._cursor().execute("INSERT INTO sessions VALUES (?)", (value,))
        self.save()

    def _entities_to_rows(self, tlo):
        return [(one.id, 7, one.username, getattr(one, "phone", None), one.first_name or one.title) for one in tlo]

    def process_entities(self, tlo):
        self._cursor().executemany("INSERT OR REPLACE INTO entities VALUES (?, ?, ?, ?, ?)", self._entities_to_rows(tlo))

    def set_update_state(self, entity_id, state):
        self._cursor().execute("INSERT OR REPLACE INTO update_state VALUES (?, ?)", (entity_id, state.pts))

    def get_update_state(self, entity_id):
        row = self._cursor().execute("SELECT pts FROM update_state WHERE id = ?", (entity_id,)).fetchone()
        return row and SimpleNamespace(pts=row[0])

    def knows(self, entity_id):
        return bool(self._cursor().execute("SELECT 1 FROM entities WHERE id = ?", (entity_id,)).fetchone())

    def save(self):
        if self._conn:
            self._conn.commit()

    def close(self):
        if self._conn:
            self._conn.commit()
            self._conn.close()
            self._conn = None

    def delete(self):
        os.remove(self.filename)
