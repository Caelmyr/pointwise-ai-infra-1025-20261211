from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from spantap.archive.service import Archive
from spantap.taps.contracts import Observation, Scope
from spantap.taps.service import TapPool
from spantap.workorders.service import RejectedReturn, WorkOrders

HAND = Path(__file__).resolve().parent.parent / 'examples' / 'handover.jsonseq'
WRONG = Path(__file__).resolve().parent.parent / 'examples' / 'wrong-transfer.jsonseq'


class MigrationOrders(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.archive = Archive(self.root / 'cases.db')
        self.pool = TapPool(self.root / 'taps.db')
        self.orders = WorkOrders(self.root / 'orders.db', self.archive, self.pool)
        self.archive.add('hand', self._chunks(HAND, 1))

    def _chunks(self, path, width):
        raw = path.read_bytes()
        return [raw[i:i + width] for i in range(0, len(raw), width)]

    def reopen(self):
        return WorkOrders(self.root / 'orders.db', Archive(self.root / 'cases.db'),
                          TapPool(self.root / 'taps.db'))

    def test_target_order_delivers_actual_run_time_and_keeps_eviction_unknown(self):
        order = self.orders.open('hand', Scope('inc', 'target', 2, 100, 120, 'elapsed'))
        self.assertEqual(order['transfer'], 'sw-17')
        self.assertEqual(order['migration_leg'], 'target')
        self.assertEqual(order['migration_status'], 'verified')
        receipt = self.orders.submit('inc', Observation('target', 2, 115, 13))
        self.assertEqual(receipt['phase'], 'closed')
        diagnosis = self.orders.diagnose('inc')
        self.assertEqual(diagnosis['run_ms'], 13)
        self.assertIsNone(diagnosis['eviction'])
        self.assertEqual(diagnosis['migration']['leg'], 'target')
        self.assertEqual(diagnosis['migration']['proof_status'], 'verified')
        self.assertEqual(diagnosis['migration']['run_ms'], 'delivered')
        self.assertTrue(diagnosis['return_reference'])

    def test_origin_order_only_takes_eviction_channel(self):
        with self.assertRaisesRegex(ValueError, 'eviction'):
            self.orders.open('hand', Scope('preempt', 'origin', 1, 100, 120, 'elapsed'))
        self.assertEqual(self.pool.status('preempt')['available'], 1)
        order = self.orders.open('hand', Scope('preempt', 'origin', 1, 100, 120, 'eviction'))
        self.assertEqual(order['migration_leg'], 'origin')
        self.orders.submit('preempt', Observation('origin', 1, 105, 'kv-pressure'))
        diagnosis = self.orders.diagnose('preempt')
        self.assertEqual(diagnosis['eviction'], 'kv-pressure')
        self.assertIsNone(diagnosis['run_ms'])

    def test_bad_generation_and_window_returns_are_audited_and_do_not_consume_tap(self):
        self.orders.open('hand', Scope('inc', 'target', 2, 100, 120, 'elapsed'))
        for bad in (Observation('target', 9, 110, 13), Observation('origin', 1, 110, 13),
                    Observation('target', 2, 120, 13)):
            with self.subTest(bad=bad):
                with self.assertRaises(RejectedReturn):
                    self.orders.submit('inc', bad)
        self.assertEqual(self.orders.get('inc')['phase'], 'waiting')
        attempts = self.orders.rejected_returns('inc')['attempts']
        self.assertEqual([row['attempt'] for row in attempts], [1, 2, 3])
        self.assertTrue(all(row['reason'] for row in attempts))
        # the one valid return still completes after the rejected attempts
        closed = self.orders.submit('inc', Observation('target', 2, 115, 13))
        self.assertEqual(closed['phase'], 'closed')

    def test_valid_return_completes_once_and_duplicate_returns_original_diagnosis(self):
        self.orders.open('hand', Scope('inc', 'target', 2, 100, 120, 'elapsed'))
        answer = Observation('target', 2, 115, 13)
        first = self.orders.submit('inc', answer)
        duplicate = self.orders.submit('inc', answer)
        self.assertEqual(duplicate, first)
        with self.assertRaisesRegex(ValueError, 'already has a return'):
            self.orders.submit('inc', Observation('target', 2, 116, 14))
        reopened = self.reopen()
        self.assertEqual(reopened.diagnose('inc'), self.orders.diagnose('inc'))
        self.assertEqual(reopened.get('inc')['return'], first['return'])

    def test_restart_between_bad_and_good_return_keeps_single_eligibility(self):
        self.orders.open('hand', Scope('inc', 'target', 2, 100, 120, 'elapsed'))
        with self.assertRaises(RejectedReturn):
            self.orders.submit('inc', Observation('target', 2, 99, 13))
        reopened = self.reopen()
        self.assertEqual(reopened.get('inc')['phase'], 'waiting')
        self.assertEqual(len(reopened.rejected_returns('inc')['attempts']), 1)
        reopened.submit('inc', Observation('target', 2, 115, 13))
        self.assertEqual(reopened.get('inc')['phase'], 'closed')

    def test_reimporting_same_case_name_keeps_order_bound_to_original_snapshot(self):
        order = self.orders.open('hand', Scope('inc', 'target', 2, 100, 120, 'elapsed'))
        self.archive.add('hand', self._chunks(WRONG, 7))
        evidence = self.orders.show_evidence('inc')
        self.assertEqual(evidence['checksum'], order['archive_checksum'])
        self.assertEqual(evidence['migration']['proof']['status'], 'verified')
        self.orders.submit('inc', Observation('target', 2, 115, 13))
        self.assertEqual(self.orders.proof_matches('inc', 'hand')['same_revision'], False)

    def test_unverified_proof_still_binds_order_but_keeps_diagnosis_dimensions_uncertain(self):
        self.archive.add('wrong', self._chunks(WRONG, 3))
        order = self.orders.open('wrong', Scope('broken', 'target', 2, 100, 120, 'elapsed'))
        self.assertEqual(order['migration_status'], 'unverified')
        self.assertEqual(order['transfer'], 'sw-18')
        self.orders.submit('broken', Observation('target', 2, 110, 8))
        diagnosis = self.orders.diagnose('broken')
        self.assertEqual(diagnosis['run_ms'], 8)
        self.assertIsNone(diagnosis['eviction'])
        self.assertEqual(diagnosis['migration']['proof_status'], 'unverified')

    def test_evidence_exposes_raw_ranges_for_each_leg(self):
        self.orders.open('hand', Scope('inc', 'target', 2, 100, 120, 'elapsed'))
        evidence = self.orders.show_evidence('inc')
        proof = evidence['migration']['proof']
        self.assertEqual([row['key']['worker'] for row in evidence['source_events']], ['target', 'target'])
        self.assertTrue(all(span[1] <= HAND.stat().st_size for span in proof['source']))
        self.assertEqual(proof['origin']['source'][0][0], 0)

    def test_ordinary_worker_orders_remain_without_migration_binding(self):
        normal = Path(__file__).resolve().parent.parent / 'examples' / 'normal.jsonseq'
        self.archive.add('plain', self._chunks(normal, 1))
        order = self.orders.open('plain', Scope('plain-inc', 'origin', 1, 100, 120, 'elapsed'))
        self.assertIsNone(order['transfer'])
        self.assertIsNone(order['migration_leg'])
        self.orders.submit('plain-inc', Observation('origin', 1, 108, 12))
        diagnosis = self.orders.diagnose('plain-inc')
        self.assertEqual(diagnosis['run_ms'], 12)
        self.assertIsNone(diagnosis['migration'])

    def test_framer_splits_inside_escape_quote_lf_and_utf8_keep_proof(self):
        raw = HAND.read_bytes()
        direct = self.archive.read('hand')['trace']
        for cut in range(0, len(raw), 37):
            book = Archive(self.root / f'recut-{cut}.db')
            report = book.add('hand', [raw[:cut], raw[cut:]])
            self.assertEqual(report['trace']['migrations'], direct['migrations'])
