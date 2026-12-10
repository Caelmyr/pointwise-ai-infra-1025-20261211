from unittest import TestCase

from spantap.intervals.service import compare_windows, durations, occupancy, overlaps, phases, reconstruct
from spantap.jsonseq.service import encode
from spantap.scenarios.fixtures import event, normal


def events(*records):
    return reconstruct(map(encode, records))


class TestIntervals(TestCase):
    def test_normal_span_has_wait_and_run_with_provenance(self):
        baseline = reconstruct(normal())
        [row] = baseline['intervals']
        self.assertEqual((row['wait_ms'], row['run_ms']), (4, 12))
        self.assertEqual(row['status'], 'done')
        self.assertEqual(len(row['source']), 3)
        self.assertEqual(row['source'][0][0], 0)
        self.assertEqual(durations(baseline), [{'worker': 'origin', 'observations': 1, 'wait_ms': 4, 'run_ms': 12}])

    def test_multiple_terminal_roles_are_conflicting(self):
        trace = events(event('w', 'r', 1, 'queued', 0), event('w', 'r', 1, 'started', 1),
                       event('w', 'r', 1, 'done', 2), event('w', 'r', 1, 'dropped', 3))
        self.assertEqual(trace['intervals'], [])
        [rejected] = trace['unresolved']
        self.assertEqual(rejected['reason'], 'two_terminal_events')
        self.assertEqual(len(rejected['source']), 4)

    def test_earlier_close_does_not_produce_negative_duration(self):
        trace = events(event('w', 'r', 1, 'queued', 5), event('w', 'r', 1, 'started', 8),
                       event('w', 'r', 1, 'done', 7))
        self.assertEqual(trace['unresolved'][0]['reason'], 'early close')
        self.assertFalse(trace['intervals'])
        self.assertEqual(durations(trace), [])

    def test_parent_cycle_is_reported_per_affected_span(self):
        trace = events(event('w', 'one', 1, 'queued', 2, parent='two'),
                       event('w', 'two', 1, 'queued', 1, parent='one'))
        self.assertEqual([item['reason'] for item in trace['unresolved']], ['cyclic_parent'] * 2)
        self.assertFalse(trace['intervals'])
        self.assertEqual(trace['input']['by_op']['queued'], 2)

    def test_logical_order_is_independent_of_delivery_order(self):
        rows = [event('w', 'r', 1, 'queued', 4), event('w', 'r', 1, 'started', 6), event('w', 'r', 1, 'done', 9)]
        original = events(*rows)['intervals']
        altered = events(*reversed(rows))['intervals']
        self.assertEqual(compare_windows(original, altered), [])
        self.assertEqual(original[0]['wait_ms'], 2)
        self.assertEqual(altered[0]['run_ms'], 3)
        self.assertNotEqual(original[0]['source'], altered[0]['source'])

    def test_execution_overlap_treats_adjacent_edges_exclusively(self):
        trace = reconstruct(normal())
        self.assertEqual(overlaps(trace, 'origin', 108, 110), [])
        self.assertEqual(len(overlaps(trace, 'origin', 107, 108)), 1)
        self.assertEqual(occupancy(trace['intervals'], 92, 96)['largest_overlap'], 0)
        self.assertEqual(occupancy(trace['intervals'], 96, 108)['largest_overlap'], 1)
        self.assertEqual(occupancy(trace['intervals'], 108, 109)['largest_overlap'], 0)
        self.assertEqual(phases(trace['intervals'])['longest_run_ms'], 12)
