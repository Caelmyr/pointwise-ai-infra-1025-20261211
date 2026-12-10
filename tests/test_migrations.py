from unittest import TestCase

from spantap.intervals.service import reconstruct
from spantap.jsonseq.service import encode
from spantap.scenarios.fixtures import chunks, event, migration


def handover(*, transfer='sw-17', accept_token='sw-17', accept_epoch=2, origin_done=103, target_done=115,
             accept_at=102, migrate_at=100, started_target=None, destination='target', destination_epoch=2):
    rows = [event('origin', 'decode', 1, 'queued', 92),
            event('origin', 'decode', 1, 'started', 96),
            {**event('origin', 'decode', 1, 'migrate', migrate_at), 'transfer': transfer,
             'destination': destination, 'destination_epoch': destination_epoch},
            {**event('target', 'decode', accept_epoch, 'accept', accept_at), 'transfer': accept_token}]
    if origin_done is not None:
        rows.append({**event('origin', 'decode', 1, 'done', origin_done), 'transfer': transfer})
    if started_target is not None:
        rows.append(event('target', 'decode', accept_epoch, 'started', started_target))
    rows.append({**event('target', 'decode', accept_epoch, 'done', target_done), 'transfer': transfer})
    return reconstruct(map(encode, rows))


class TestMigrationProofs(TestCase):
    def test_verified_handover_keeps_real_ranges_and_rejects_stale_origin_done(self):
        trace = reconstruct(migration())
        [proof] = trace['migrations']
        self.assertEqual(proof['status'], 'verified')
        self.assertEqual(proof['transfer'], 'sw-17')
        self.assertEqual(proof['origin']['handoff_at'], 100)
        self.assertEqual(proof['origin']['stale_local_done_at'], 103)
        self.assertEqual(proof['target']['accept_at'], 102)
        self.assertEqual(proof['target']['done_at'], 115)
        self.assertEqual(proof['target']['run_ms'], 13)
        # every measured interval points at an actual record inside the capture
        spans = [tuple(span) for span in proof['source']]
        self.assertEqual(len(spans), 6)
        self.assertTrue(all(0 <= begin < end for begin, end in spans))
        self.assertNotIn(103, (proof['target']['done_at'],))

    def test_wrong_transfer_token_leaves_metrics_unknown_but_keeps_raw_ranges(self):
        trace = reconstruct(migration(stale=True))
        [proof] = trace['migrations']
        self.assertEqual(proof['status'], 'unverified')
        self.assertIn('transfer_token_mismatch', proof['conflicts'])
        self.assertIsNone(proof['target']['run_ms'])
        self.assertIsNone(proof['target']['done_at'])
        # the raw accept range is retained so the conflict can be re-checked
        self.assertTrue(proof['target']['source'])
        self.assertEqual(proof['target']['unverified_done_at'], [115])

    def test_accept_under_other_generation_is_cross_generation_conflict(self):
        trace = handover(accept_epoch=3)
        proof = next(row for row in trace['migrations'] if row['transfer'] == 'sw-17')
        self.assertEqual(proof['status'], 'unverified')
        self.assertIn('accept_generation_mismatch', proof['conflicts'])
        self.assertIsNone(proof['target']['run_ms'])

    def test_accept_before_handoff_breaks_causal_order(self):
        trace = handover(accept_at=99)
        [proof] = trace['migrations']
        self.assertEqual(proof['status'], 'unverified')
        self.assertIn('accept_before_handoff', proof['conflicts'])
        self.assertIsNone(proof['target']['done_at'])

    def test_target_done_before_accept_does_not_set_completion(self):
        trace = handover(target_done=101)
        [proof] = trace['migrations']
        self.assertIn('target_done_before_accept', proof['conflicts'])
        self.assertIsNone(proof['target']['run_ms'])

    def test_missing_target_done_keeps_end_unknown(self):
        trace = handover(target_done=None)
        [proof] = trace['migrations']
        self.assertIn('missing_target_done', proof['conflicts'])
        self.assertIsNone(proof['target']['done_at'])
        self.assertIsNone(proof['target']['run_ms'])

    def test_missing_origin_queue_reported_without_splicing_workers(self):
        rows = [{**event('origin', 'decode', 1, 'migrate', 100), 'transfer': 't',
                 'destination': 'target', 'destination_epoch': 2},
                {**event('target', 'decode', 2, 'accept', 102), 'transfer': 't'},
                {**event('target', 'decode', 2, 'done', 110), 'transfer': 't'}]
        trace = reconstruct(map(encode, rows))
        [proof] = trace['migrations']
        self.assertIn('missing_origin_queue', proof['conflicts'])
        self.assertEqual(proof['status'], 'unverified')
        self.assertIsNone(proof['origin']['wait_ms'])

    def test_evidence_is_invariant_under_every_split_width(self):
        raw = b''.join(migration())
        baseline = reconstruct([raw])
        for width in (1, 2, 3, 5, 13, 61):
            self.assertEqual(reconstruct(chunks(raw, width, width)), baseline)
        stale = b''.join(migration(stale=True))
        self.assertEqual(len(stale), len(raw))
        self.assertNotEqual(reconstruct([stale])['migrations'], baseline['migrations'])

    def test_migrate_requires_transfer_and_destination_fields(self):
        bad = encode(event('origin', 'decode', 1, 'migrate', 100))
        trace = reconstruct([bad])
        self.assertIn('migrate event requires', ''.join(trace['input']['rejected']))
        self.assertEqual(trace['migrations'], [])

    def test_duplicate_migrate_with_changed_token_is_conflict(self):
        first = {**event('origin', 'decode', 1, 'migrate', 100), 'transfer': 't1',
                 'destination': 'target', 'destination_epoch': 2}
        second = {**event('origin', 'decode', 1, 'migrate', 100), 'transfer': 't2',
                  'destination': 'target', 'destination_epoch': 2}
        trace = reconstruct(map(encode, [first, second]))
        self.assertEqual(trace['input']['rejected'], {'conflicting_event': 1})

    def test_multiple_spans_and_reversed_delivery_keep_independent_verdicts(self):
        def hand(span, token, accept_token):
            return [event('o', span, 1, 'queued', 1), event('o', span, 1, 'started', 2),
                    {**event('o', span, 1, 'migrate', 3), 'transfer': token,
                     'destination': 't', 'destination_epoch': 2},
                    {**event('t', span, 2, 'accept', 4), 'transfer': accept_token},
                    {**event('t', span, 2, 'done', 5), 'transfer': token}]

        trace = reconstruct(map(encode, hand('a', 'ta', 'ta') + hand('b', 'tb', 'WRONG')))
        verdicts = {proof['span']: proof['status'] for proof in trace['migrations']}
        self.assertEqual(verdicts, {'a': 'verified', 'b': 'unverified'})
        reversed_delivery = reconstruct(map(encode, list(reversed(hand('a', 'ta', 'ta')))))
        [proof] = reversed_delivery['migrations']
        self.assertEqual(proof['status'], 'verified')
        self.assertEqual(proof['target']['run_ms'], 1)
