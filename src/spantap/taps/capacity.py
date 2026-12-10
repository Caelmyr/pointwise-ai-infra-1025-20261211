from contextlib import closing
import sqlite3


class Sampler:
    def __init__(self, database):
        self.database = database
        with self.connect() as conn, conn:
            conn.execute('''CREATE TABLE IF NOT EXISTS tap_pool (
                incident TEXT PRIMARY KEY, reservation INTEGER UNIQUE NOT NULL, scope TEXT NOT NULL
            )''')
            conn.execute('CREATE TABLE IF NOT EXISTS epochs (reservation INTEGER PRIMARY KEY AUTOINCREMENT)')

    def connect(self):
        return closing(sqlite3.connect(self.database))

    def reserve(self, incident, scope):
        with self.connect() as conn, conn:
            conn.execute('BEGIN IMMEDIATE')
            found = conn.execute('SELECT reservation,scope FROM tap_pool WHERE incident=?', (incident,)).fetchone()
            if found:
                if found[1] != scope:
                    raise ValueError('incident tap already spent')
                return found[0]
            next_id = conn.execute('INSERT INTO epochs DEFAULT VALUES').lastrowid
            conn.execute('INSERT INTO tap_pool VALUES(?,?,?)', (incident, next_id, scope))
            return next_id

    def reservation(self, incident):
        with self.connect() as conn:
            return conn.execute('SELECT reservation,scope FROM tap_pool WHERE incident=?', (incident,)).fetchone()

    def reservations(self, after, limit):
        with self.connect() as conn:
            yield from conn.execute('SELECT reservation, scope FROM tap_pool WHERE reservation>? '
                                    'ORDER BY reservation LIMIT ?', (after, limit))
