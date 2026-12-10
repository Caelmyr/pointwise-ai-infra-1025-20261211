from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from spantap.taps.contracts import Observation, Scope
from spantap.taps.service import TapPool, validate


class TestTaps(TestCase):
    def setUp(self):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.file = Path(root.name) / 'tap.db'
        self.pool = TapPool(self.file)
        self.scope = Scope('incident', 'origin', 1, 100, 120, 'elapsed')

    def test_once_with_identical_retries(self):
        first = self.pool.ask(self.scope)
        self.assertEqual(self.pool.status('incident')['available'], 0)
        reopened = TapPool(self.file)
        self.assertEqual(reopened.ask(self.scope), first)
        self.assertTrue(reopened.same_window('incident', self.scope))
        self.assertEqual(reopened.feed()['entries'], [first])

    def test_second_channel_does_not_get_same_tap(self):
        prior = self.pool.ask(self.scope)
        with self.assertRaisesRegex(ValueError, 'already spent'):
            self.pool.ask(Scope('incident', 'target', 2, 100, 120, 'eviction'))
        found = self.pool.status('incident')
        self.assertEqual(found['reservation'], prior['reservation'])
        self.assertEqual(self.pool.window('incident'), {'incident': 'incident', 'window': [100, 120], 'duration': 20,
                                                        'worker_epoch': ['origin', 1], 'channel': 'elapsed'})

    def test_worker_or_epoch_never_substitutes(self):
        ticket = self.pool.ask(self.scope)
        for worker, epoch in (('origin', 2), ('target', 1)):
            with self.subTest(worker=worker, epoch=epoch), self.assertRaisesRegex(ValueError, 'different worker'):
                self.pool.verify('incident', ticket['reservation'], Observation(worker, epoch, 100, 12))
        self.assertTrue(self.pool.verify('incident', ticket['reservation'], Observation('origin', 1, 100, 12)))
        self.assertEqual(self.pool.status('incident')['reservation'], ticket['reservation'])

    def test_excludes_end_of_capture_window(self):
        self.assertTrue(validate(self.scope, Observation('origin', 1, 100, 0)))
        self.assertTrue(validate(self.scope, Observation('origin', 1, 119, 0)))
        for at in (99, 120):
            with self.subTest(at=at), self.assertRaisesRegex(ValueError, 'outside reserved window'):
                validate(self.scope, Observation('origin', 1, at, 4))
        with self.assertRaisesRegex(ValueError, 'nonnegative'):
            validate(self.scope, Observation('origin', 1, 101, -5))

    def test_routed_eviction_reason_needs_nonblank_string(self):
        scope = Scope('incident', 'origin', 1, 100, 120, 'eviction')
        self.assertTrue(validate(scope, Observation('origin', 1, 108, 'gpu-kv-pressure')))
        for raw in (12, '  '):
            with self.subTest(raw=raw), self.assertRaisesRegex(ValueError, 'needs a reason'):
                validate(scope, Observation('origin', 1, 108, raw))
        self.assertEqual(self.pool.status('incident'), {'incident': 'incident', 'available': 1})

    def test_usage_and_paging_query_by_worker(self):
        a = self.pool.ask(self.scope)
        b = self.pool.ask(Scope('second', 'target', 2, 104, 119, 'elapsed'))
        c = self.pool.ask(Scope('third', 'origin', 1, 99, 133, 'eviction'))
        self.assertEqual(self.pool.feed(a['reservation'], 1)['entries'], [b])
        self.assertEqual(self.pool.feed(b['reservation'], 1)['entries'], [c])
        self.assertEqual(self.pool.usage_envelope('origin'), {'worker': 'origin', 'registered_taps': 2,
                                                            'min_time': 99, 'max_time': 133})
