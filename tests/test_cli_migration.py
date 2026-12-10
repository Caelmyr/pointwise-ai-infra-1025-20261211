from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from spantap.__main__ import main

ROOT = Path(__file__).resolve().parent.parent
HAND = ROOT / 'examples' / 'handover.jsonseq'
WRONG = ROOT / 'examples' / 'wrong-transfer.jsonseq'
NORMAL = ROOT / 'examples' / 'normal.jsonseq'


class CliMigrationWorkflow(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.state = Path(tmp.name)

    def command(self, *args, status=0):
        output, errors = StringIO(), StringIO()
        with redirect_stdout(output), redirect_stderr(errors):
            code = main(['--state', str(self.state), *map(str, args)])
        self.assertEqual(code, status, errors.getvalue())
        self.assertFalse(output.getvalue() if code else errors.getvalue())
        return json.loads(errors.getvalue() if code else output.getvalue())

    def test_normal_sample_still_completes_full_diagnosis(self):
        self.command('ingest', 'cold', NORMAL, '--chunk', 1)
        self.command('dispatch', 'cold', 'delayed', 'origin', 1, 100, 120, 'elapsed')
        check = self.command('check-return', 'delayed', 'origin', 1, 108, 12)
        self.assertEqual(len(check['reference']), 64)
        self.assertEqual(len(check['return_reference']), 64)
        self.command('submit', 'delayed', 'origin', 1, 108, 12)
        diagnosis = self.command('diagnosis', 'delayed')
        self.assertEqual(diagnosis['run_ms'], 12)
        self.assertIsNone(diagnosis['migration'])
        self.assertEqual(diagnosis['return_reference'], check['return_reference'])

    def test_positive_and_negative_migrations_differ_under_every_split(self):
        for chunk in (1, 7, 64, 500):
            state = self.state / f'chunk-{chunk}'
            state.mkdir(exist_ok=True)
            with redirect_stdout(StringIO()):
                self.assertEqual(main(['--state', str(state), 'ingest', 'hand', str(HAND),
                                       '--chunk', str(chunk)]), 0)
            positive = StringIO()
            with redirect_stdout(positive):
                main(['--state', str(state), 'handover', 'hand'])
            proof = json.loads(positive.getvalue())['migrations'][0]
            self.assertEqual(proof['status'], 'verified')
            self.assertEqual(proof['target']['run_ms'], 13)
        self.command('ingest', 'wrong', WRONG, '--chunk', 3)
        bad = self.command('handover', 'wrong')['migrations'][0]
        self.assertEqual(bad['status'], 'unverified')
        self.assertIn('transfer_token_mismatch', bad['conflicts'])
        self.assertIsNone(bad['target']['run_ms'])
        self.assertEqual(bad['target']['unverified_done_at'], [115])
        # same byte length and ordinary event count, different causal verdict
        self.assertEqual(HAND.stat().st_size, WRONG.stat().st_size)

    def test_rejected_then_valid_return_across_restart_and_snapshot_reimport(self):
        self.command('ingest', 'hand', HAND)
        order = self.command('dispatch', 'hand', 'inc', 'target', 2, 100, 120, 'elapsed')
        # a newer generation return arrives first: rejected, eligibility preserved
        wrong_epoch = self.command('submit', 'inc', 'target', 9, 110, 13, status=1)
        self.assertIn('generation', wrong_epoch['error'])
        # re-import a same-name snapshot (wrong-transfer capture) between attempts
        self.command('ingest', 'hand', WRONG)
        # an out-of-window return is rejected as well
        outside = self.command('submit', 'inc', 'target', 2, 120, 13, status=1)
        self.assertIn('window', outside['error'])
        attempts = self.command('returns', 'inc')['attempts']
        self.assertEqual([row['attempt'] for row in attempts], [1, 2])
        # order remains pinned to the original verified snapshot
        evidence = self.command('evidence', 'inc')
        self.assertEqual(evidence['checksum'], order['archive_checksum'])
        self.assertEqual(evidence['migration']['proof']['status'], 'verified')
        # the one valid return closes the order
        closed = self.command('submit', 'inc', 'target', 2, 115, 13)
        self.assertEqual(closed['phase'], 'closed')
        # duplicate valid delivery is idempotent and keeps the original diagnosis
        self.command('submit', 'inc', 'target', 2, 115, 13)
        diagnosis = self.command('diagnosis', 'inc')
        self.assertEqual(diagnosis['run_ms'], 13)
        self.assertEqual(diagnosis['reference'], order['reference'])
        self.command('submit', 'inc', 'target', 2, 115, 99, status=1)
        self.assertEqual(self.command('diagnosis', 'inc'), diagnosis)

    def test_origin_eviction_order_explains_preemption(self):
        self.command('ingest', 'hand', HAND, '--chunk', 1)
        blocked = self.command('dispatch', 'hand', 'preempt', 'origin', 1, 100, 120, 'elapsed', status=1)
        self.assertIn('eviction', blocked['error'])
        order = self.command('dispatch', 'hand', 'preempt', 'origin', 1, 100, 120, 'eviction')
        self.assertEqual(order['migration_leg'], 'origin')
        self.command('submit', 'preempt', 'origin', 1, 105, '"kv-pressure"')
        diagnosis = self.command('diagnosis', 'preempt')
        self.assertEqual(diagnosis['eviction'], 'kv-pressure')
        self.assertIsNone(diagnosis['run_ms'])
        self.assertEqual(diagnosis['migration']['eviction'], 'delivered')
