from contextlib import closing, contextmanager
from dataclasses import asdict
import json
import sqlite3

from .contracts import Order


class DispatchBook:
    def __init__(self, location):
        self.location = location
        with self.edit() as conn:
            conn.execute('''CREATE TABLE IF NOT EXISTS orders(
                incident TEXT PRIMARY KEY,
                evidence TEXT NOT NULL,
                return_value TEXT
            )''')
            conn.execute('''CREATE TABLE IF NOT EXISTS rejected_returns(
                attempt INTEGER PRIMARY KEY AUTOINCREMENT,
                incident TEXT NOT NULL,
                payload TEXT NOT NULL,
                reason TEXT NOT NULL
            )''')

    @contextmanager
    def edit(self):
        with closing(sqlite3.connect(self.location)) as conn, conn:
            conn.execute('BEGIN IMMEDIATE')
            yield conn

    def dispatch(self, order):
        with self.edit() as conn:
            payload = json.dumps(asdict(order), sort_keys=True)
            conn.execute('INSERT OR IGNORE INTO orders VALUES (?, ?, NULL)', (order.incident, payload))
            stored, returned = self._fetch(conn, order.incident)
            if stored.reference() != order.reference():
                raise ValueError('work order belongs to another trace snapshot')
            return self._document(stored, returned)

    def reject(self, incident, observation, reason):
        payload = json.dumps(asdict(observation), sort_keys=True)
        with self.edit() as conn:
            cursor = conn.execute('INSERT INTO rejected_returns(incident,payload,reason) VALUES (?,?,?)',
                                  (incident, payload, reason))
            return cursor.lastrowid

    def rejected(self, incident):
        with closing(sqlite3.connect(self.location)) as conn:
            rows = conn.execute('SELECT attempt,payload,reason FROM rejected_returns WHERE incident=? '
                                'ORDER BY attempt', (incident,)).fetchall()
        return [{'attempt': attempt, 'observation': json.loads(payload), 'reason': reason}
                for attempt, payload, reason in rows]

    def submit(self, incident, observation):
        payload = json.dumps(asdict(observation), sort_keys=True)
        with self.edit() as conn:
            order, prior = self._fetch(conn, incident)
            if prior is not None:
                if prior != payload:
                    raise ValueError('work order already has a return')
                return self._document(order, prior)
            conn.execute('UPDATE orders SET return_value=? WHERE incident=?', (payload, incident))
            return self._document(order, payload)

    @staticmethod
    def _fetch(conn, incident):
        result = conn.execute('SELECT evidence,return_value FROM orders WHERE incident=?', (incident,)).fetchone()
        if result is None:
            raise KeyError(incident)
        return Order(**json.loads(result[0])), result[1]

    @staticmethod
    def _document(order, returned):
        return {**asdict(order), 'reference': order.reference(), 'phase': 'closed' if returned else 'waiting',
                'return': json.loads(returned) if returned is not None else None}

    def get(self, incident):
        with closing(sqlite3.connect(self.location)) as conn:
            return self._document(*self._fetch(conn, incident))
