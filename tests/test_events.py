from unittest import TestCase

from spantap.events.contracts import Key
from spantap.events.service import details, find_event, key_timeline, parse, window_count
from spantap.jsonseq.service import encode
from spantap.scenarios.fixtures import event


class TestEvents(TestCase):
    def test_replay_identical_data_counts_once(self):
        start = encode(event('w', 'span', 1, 'queued', 7))
        book, findings = parse([start + start])
        self.assertEqual(findings['replayed'], 1)
        self.assertEqual(findings['by_op'], {'queued': 1})
        self.assertEqual(findings['workers'], {'w': 1})
        proof = find_event(book, Key('prefill', 'w', 'span', 1), 'queued')
        self.assertEqual(proof['provenance'], [0, len(start)])

    def test_changed_replay_quarantined_by_original_time(self):
        before = encode(event('w', 'span', 1, 'done', 8, note='unchanged'))
        after = encode(event('w', 'span', 1, 'done', 9, note='edited'))
        book, findings = parse([before, after])
        self.assertEqual(findings['rejected'], {'conflicting_event': 1})
        self.assertEqual(findings['sampled'][0]['begin'], len(before))
        self.assertEqual(details(book, 'w')[0]['note'], 'unchanged')
        self.assertEqual(findings['replayed'], 0)

    def test_same_span_can_be_reused_by_another_worker(self):
        both = [encode(event('a', 'span', 1, 'queued', 4)), encode(event('b', 'span', 1, 'queued', 7))]
        book, findings = parse(both)
        self.assertEqual(findings['by_op']['queued'], 2)
        self.assertEqual(findings['workers'], {'a': 1, 'b': 1})
        self.assertEqual(key_timeline(book, Key('prefill', 'b', 'span', 1))[0]['at'], 7)
        self.assertEqual(window_count(book, 'b', 7, 8), 1)

    def test_ancestry_stays_with_same_worker_generation(self):
        rows = [event('w', 'child', 1, 'queued', 4, parent='parent'),
                event('w', 'parent', 1, 'queued', 2),
                event('w', 'parent', 2, 'queued', 6, parent='new')]
        book, stats = parse(map(encode, rows))
        self.assertEqual(stats['rejected'], {})
        self.assertEqual(book.lineage(Key('prefill', 'w', 'child', 1)), ['parent'])
        self.assertEqual(book.lineage(Key('prefill', 'w', 'parent', 2)), ['new'])
        with self.assertRaises(KeyError):
            find_event(book, Key('prefill', 'w', 'child', 2), 'queued')

    def test_event_rejections_obey_size_cap(self):
        broken = encode({'op': 'queued'})
        basic = encode(event('w', 'span', 1, 'queued', 6))
        _, result = parse([broken * 7, basic], sample_size=2)
        self.assertEqual(result['rejected'], {'missing field batch': 7})
        self.assertEqual(len(result['sampled']), 2)
        self.assertEqual(result['sampled'][-1]['end'], len(broken) * 7)
        self.assertEqual(result['by_op'], {'queued': 1})

    def test_raw_event_time_must_be_integer(self):
        a = event('w', 'span', 1, 'queued', True)
        b = event('w', 'span', 1, 'queued', 2**53)
        c = event('w', 'span', 1, 'queued', 10)
        _, output = parse(map(encode, [a, b, c]))
        self.assertEqual(output['rejected'], {'invalid event time': 2})
        self.assertEqual(output['by_op'], {'queued': 1})
