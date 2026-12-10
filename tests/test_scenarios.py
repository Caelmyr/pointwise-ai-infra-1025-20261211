import random
from unittest import TestCase

from spantap.scenarios.contracts import Setting
from spantap.scenarios.fixtures import chunks, migration, normal
from spantap.scenarios.service import benchmark, compare_chunk_budget, diagnostics_windows, fault_grid
from spantap.scenarios.service import full_size_sample, inspect_two_migrations, probe_trials, sample_counts


class TestScenarios(TestCase):
    def test_unbalanced_worker_counts_keep_tail(self):
        spec = Setting(11, 3, True)
        self.assertEqual(spec.histogram(), {'w0': 4, 'w1': 4, 'w2': 3})
        result = sample_counts(11, 3, True)
        self.assertEqual(result['expected'], {'w0': 12, 'w1': 12, 'w2': 9})
        self.assertEqual(result['actual'], result['expected'])
        self.assertEqual(result['intervals'], 11)

    def test_reproducible_chunks_do_not_mutate_global_rng(self):
        before = random.getstate()
        raw = b''.join(normal())
        a = list(chunks(raw, 20, 1))
        self.assertEqual(a, list(chunks(raw, 20, 1)))
        self.assertNotEqual(a, list(chunks(raw, 20, 2)))
        self.assertEqual(b''.join(a), raw)
        self.assertEqual(random.getstate(), before)
        result = compare_chunk_budget(20, 1)
        self.assertEqual(result['bytes'], len(raw))
        self.assertEqual(result['chunks'], len(a))

    def test_two_transfers_have_equal_record_bytes(self):
        self.assertEqual(len(b''.join(migration())), len(b''.join(migration(stale=True))))
        observed = inspect_two_migrations()
        self.assertTrue(observed['equal_bytes'])
        self.assertTrue(observed['baseline_report_equal_except_bytes'])
        self.assertEqual(len(observed['missing_intervals']), 1)
        self.assertEqual(observed['rejections'], {})
        positive, wrong = observed['positive_migrations'], observed['wrong_transfer_migrations']
        self.assertEqual([proof['status'] for proof in positive], ['verified'])
        self.assertEqual(positive[0]['target']['run_ms'], 13)
        self.assertEqual(positive[0]['target']['done_at'], 115)
        self.assertEqual(positive[0]['origin']['stale_local_done_at'], 103)
        self.assertEqual([proof['status'] for proof in wrong], ['unverified'])
        self.assertIn('transfer_token_mismatch', wrong[0]['conflicts'])
        self.assertIsNone(wrong[0]['target']['run_ms'])
        self.assertIsNone(wrong[0]['target']['done_at'])

    def test_cut_grid_detects_incomplete_tail(self):
        length = full_size_sample()['ordinary_bytes']
        result = fault_grid((0, 3, length - 1, length))
        offsets = result['coordinates']
        self.assertEqual(offsets[0], {'stop': 0, 'events': 0, 'faults': {}})
        self.assertEqual(offsets[1]['faults'], {'truncated': 1})
        self.assertEqual(offsets[2]['events'], 2)
        self.assertEqual(offsets[3]['events'], 3)

    def test_bench_reports_actual_trace_work(self):
        sample = benchmark(19, 2)
        self.assertEqual(sample['spans'], 19)
        self.assertEqual(sample['events'], 57)
        self.assertGreater(sample['p95_ms'], 0)
        self.assertGreater(sample['peak_bytes'], 0)
        self.assertGreater(sample['spans_per_second'], 0)

    def test_chunk_probes_and_occupancy_boundaries(self):
        sample = probe_trials(4, 17)
        self.assertEqual(sample['runs'], 10)
        self.assertEqual(sample['seed'], 17)
        self.assertGreater(sample['bytes'], 200)
        edges = diagnostics_windows()
        self.assertEqual([row['largest_overlap'] for row in edges.values()], [0, 1, 0])
