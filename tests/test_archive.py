import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from spantap.archive.service import Archive
from spantap.scenarios.fixtures import migration, normal


class TestArchive(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / 'case.db'
        self.archive = Archive(self.path)

    def test_ingest_same_bytes_reopens_by_checksum(self):
        whole = self.archive.add('incident', normal())
        raw = b''.join(normal())
        split = self.archive.add('incident', (bytes([bit]) for bit in raw))
        self.assertEqual(whole, split)
        reader = Archive(self.path)
        self.assertEqual(reader.history('incident')['snapshots'], [whole['checksum']])
        self.assertEqual(reader.read('incident', whole['checksum']), whole)
        self.assertEqual(json.loads(reader.download('incident', whole['checksum']))['name'], 'incident')

    def test_later_snapshot_keeps_original_intervals(self):
        old = self.archive.add('incident', normal())
        new = self.archive.add('incident', migration())
        self.assertNotEqual(old['checksum'], new['checksum'])
        self.assertEqual(self.archive.read('incident'), new)
        self.assertEqual(self.archive.read('incident', old['checksum']), old)
        changes = self.archive.compare('incident', old['checksum'], new['checksum'])
        [delta] = changes['changes']
        self.assertEqual(delta['changes'], {'ended': [108, 103]})

    def test_occupancy_and_exact_source_scope(self):
        direct = self.archive.add('incident', normal())
        span = self.archive.resolve_unique('incident', 'origin', 'decode', 1)
        self.assertEqual(span['checksum'], direct['checksum'])
        self.assertEqual(span['run_ms'], 12)
        self.assertEqual(self.archive.occupancy('incident', 'origin', 96, 108)['largest_overlap'], 1)
        self.assertEqual(self.archive.occupancy('incident', 'origin', 108, 109)['largest_overlap'], 0)
        self.assertEqual(self.archive.scope_times('incident', 'origin', 1)['max_time'], 108)

    def test_bad_history_does_not_obscure_good_snapshot(self):
        first = self.archive.add('alpha', normal())
        second = self.archive.add('alpha', migration())
        with self.archive.log.connection() as conn, conn:
            conn.execute('UPDATE imports SET data=? WHERE checksum=?', (b'{}', first['checksum']))
        self.assertEqual(self.archive.verify_history('alpha'), {'case': 'alpha', 'valid_snapshots': 1,
                                                               'broken': [first['checksum']]})
        self.assertEqual(self.archive.read('alpha'), second)
        with self.assertRaisesRegex(ValueError, 'checksum'):
            self.archive.read('alpha', first['checksum'])

    def test_list_counts_imports_and_preserves_cursor(self):
        self.archive.add('a', normal())
        self.archive.add('b', normal())
        self.archive.add('a', migration())
        page = self.archive.list_cases(limit=1)
        self.assertEqual(page, {'cases': [{'name': 'a', 'imports': 2}], 'after': 'a'})
        self.assertEqual(self.archive.list_cases(page['after'])['cases'], [{'name': 'b', 'imports': 1}])
        self.assertEqual(self.archive.list_cases('b'), {'cases': [], 'after': 'b'})

    def test_window_labels_worker_and_intervals(self):
        self.archive.add('a', normal())
        a = self.archive.window('a', 'origin', 95, 97)
        self.assertEqual(a['worker'], 'origin')
        self.assertEqual(a['shown'][0]['queued'], 92)
        self.assertEqual(a['shown'][0]['ended'], 108)
        self.assertEqual(self.archive.window('a', 'target', 95, 97)['shown'], [])
        self.assertEqual(self.archive.scope_times('a', 'target', 2)['empty'], True)
