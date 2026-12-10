from contextlib import closing
from pathlib import Path
import sqlite3

from .contracts import Case


class CaseLog:
    def __init__(self, path):
        self.db = Path(path)
        self.db.parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as conn, conn:
            conn.execute('''CREATE TABLE IF NOT EXISTS imports (
                ordinal INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL, checksum TEXT NOT NULL, data BLOB NOT NULL,
                UNIQUE(name, checksum)
            )''')

    def connection(self):
        return closing(sqlite3.connect(self.db))

    def append(self, case):
        with self.connection() as conn, conn:
            conn.execute('INSERT OR IGNORE INTO imports(name,checksum,data) VALUES(?,?,?)',
                         (case.name, case.checksum, case.data))

    def read(self, name, checksum=None):
        with self.connection() as conn:
            if checksum is None:
                row = conn.execute('SELECT checksum,data FROM imports WHERE name=? ORDER BY ordinal DESC LIMIT 1',
                                   (name,)).fetchone()
            else:
                row = conn.execute('SELECT checksum,data FROM imports WHERE name=? AND checksum=?',
                                   (name, checksum)).fetchone()
        if not row:
            raise KeyError(name)
        return Case(name, *row)

    def history(self, name):
        with self.connection() as conn:
            return [sha for (sha,) in conn.execute('SELECT checksum FROM imports WHERE name=? ORDER BY ordinal', (name,))]

    def inventory(self, after, limit):
        with self.connection() as conn:
            rows = conn.execute('SELECT name,count(*) FROM imports WHERE name>? GROUP BY name ORDER BY name LIMIT ?',
                                (after, limit))
            return [{'name': name, 'imports': total} for name, total in rows]
