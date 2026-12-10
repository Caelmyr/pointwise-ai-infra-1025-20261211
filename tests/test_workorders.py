from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from spantap.archive.service import Archive
from spantap.scenarios.fixtures import migration, normal
from spantap.taps.contracts import Observation, Scope
from spantap.taps.service import TapPool
from spantap.workorders.service import WorkOrders


class TestWorkOrders(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.archive = Archive(self.root / 'cases.db')
        self.baseline = self.archive.add('sample', normal())
        self.pool = TapPool(self.root / 'taps.db')
        self.service = self.open()
        self.scope = Scope('delay', 'origin', 1, 100, 120, 'elapsed')
        self.answer = Observation('origin', 1, 108, 12)

    def open(self):
        return WorkOrders(self.root / 'orders.db', self.archive, self.pool)

    def test_normal_submit_reopens_correct_operational_receipt(self):
        first = self.service.open('sample', self.scope)
        same = self.open().open('sample', self.scope)
        self.assertEqual(first, same)
        self.assertEqual(first['archive_checksum'], self.baseline['checksum'])
        self.assertEqual(self.open().preflight('delay', self.answer)['reference'], first['reference'])
        done = self.service.submit('delay', self.answer)
        self.assertEqual(done['phase'], 'closed')
        self.assertEqual(self.open().get('delay'), done)
        self.assertEqual(self.open().diagnose('delay')['run_ms'], 12)

    def test_source_kept_across_new_import(self):
        record = self.service.open('sample', self.scope)
        newest = self.archive.add('sample', migration())
        retry = self.open().open('sample', self.scope)
        self.assertEqual(retry, record)
        self.assertNotEqual(newest['checksum'], record['archive_checksum'])
        evidence = self.open().show_evidence('delay')
        self.assertEqual(evidence['checksum'], record['archive_checksum'])
        self.assertEqual(len(evidence['source_events']), 3)
        self.assertEqual(self.service.proof_matches('delay', 'sample'),
                         {'incident': 'delay', 'same_capture': True, 'same_revision': False})

    def test_retry_wrong_scope_does_not_replace_order(self):
        saved = self.service.open('sample', self.scope)
        with self.assertRaisesRegex(ValueError, 'spent'):
            self.service.open('sample', Scope('delay', 'target', 2, 100, 120, 'elapsed'))
        self.assertEqual(self.service.get('delay'), saved)
        self.assertEqual(self.pool.feed()['after'], saved['reservation'])
        self.assertEqual(self.service.diagnose('delay')['phase'], 'waiting')

    def test_missing_worker_cannot_spend_tap(self):
        scope = Scope('cold', 'target', 2, 100, 120, 'elapsed')
        with self.assertRaisesRegex(ValueError, 'not observed'):
            self.service.open('sample', scope)
        self.assertEqual(self.pool.status('cold'), {'incident': 'cold', 'available': 1})
        with self.assertRaises(KeyError):
            self.service.get('cold')
        self.assertEqual(self.pool.feed()['entries'], [])

    def test_return_caps_order_completions(self):
        self.service.open('sample', self.scope)
        first = self.service.submit('delay', self.answer)
        self.assertEqual(self.open().submit('delay', self.answer), first)
        alternate = Observation('origin', 1, 109, 13)
        with self.assertRaisesRegex(ValueError, 'already has'):
            self.open().submit('delay', alternate)
        self.assertEqual(self.service.get('delay'), first)
        self.assertEqual(self.service.diagnose('delay')['eviction'], None)

    def test_eviction_capture_is_actionable_and_elapsed_remains_unknown(self):
        self.service.open('sample', Scope('dropped', 'origin', 1, 100, 120, 'eviction'))
        fact = Observation('origin', 1, 105, 'kv-pressure')
        self.assertTrue(self.service.preflight('dropped', fact)['valid'])
        self.service.submit('dropped', fact)
        case = self.open().diagnose('dropped')
        self.assertEqual(case['eviction'], 'kv-pressure')
        self.assertIsNone(case['run_ms'])
        self.assertEqual(case['observed_at'], 105)
