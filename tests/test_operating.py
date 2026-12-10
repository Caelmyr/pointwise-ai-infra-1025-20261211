from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from spantap.__main__ import main
from spantap.archive.service import Archive
from spantap.scenarios.fixtures import migration, normal
from spantap.server import dispatch
from spantap.taps.service import TapPool
from spantap.workorders.service import WorkOrders


class TestOperating(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.state = Path(tmp.name)
        self.capture = self.state / 'sample.jsonseq'
        self.capture.write_bytes(b''.join(normal()))

    def command(self, *args, status=0):
        output, errors = StringIO(), StringIO()
        with redirect_stdout(output), redirect_stderr(errors):
            code = main(['--state', str(self.state), *map(str, args)])
        self.assertEqual(code, status, errors.getvalue())
        self.assertFalse(output.getvalue() if code else errors.getvalue())
        return json.loads(errors.getvalue() if code else output.getvalue())

    def web(self, method, route, value=None):
        origin = Archive(self.state / 'api-import.db')
        pool = TapPool(self.state / 'api-sampler.db')
        orders = WorkOrders(self.state / 'api-orders.db', origin, pool)
        body = value if isinstance(value, bytes) else json.dumps(value).encode()
        result, doc = dispatch(origin, orders, method, route, body)
        return result, json.loads(json.dumps(doc))

    def test_normal_case_accepts_one_dispatch_readback(self):
        saved = self.command('ingest', 'case', self.capture, '--chunk', 1)
        self.assertEqual(saved, self.command('report', 'case'))
        issued = self.command('dispatch', 'case', 'slow', 'origin', 1, 100, 120, 'elapsed')
        self.assertEqual(issued['archive_checksum'], saved['checksum'])
        self.assertEqual(self.command('tap', 'slow')['available'], 0)
        self.assertEqual(self.command('check-return', 'slow', 'origin', 1, 108, '12')['reference'], issued['reference'])
        returned = self.command('submit', 'slow', 'origin', 1, 108, '12')
        self.assertEqual(returned, self.command('order', 'slow'))
        self.assertEqual(returned['phase'], 'closed')
        self.assertEqual(self.command('diagnosis', 'slow')['run_ms'], 12)

    def test_wrong_worker_scope_denied_before_using_tap(self):
        self.command('ingest', 'case', self.capture)
        deny = self.command('dispatch', 'case', 'slow', 'other', 1, 100, 120, 'elapsed', status=1)
        self.assertEqual(deny, {'error': 'tap scope not observed in trace'})
        self.assertEqual(self.command('feed')['entries'], [])
        self.assertEqual(self.command('tap', 'slow'), {'incident': 'slow', 'available': 1})
        self.assertEqual(self.command('tap-usage', '--worker', 'other')['registered_taps'], 0)

    def test_wire_view_offsets_reconcile_saved_case(self):
        entire = self.command('wire', self.capture)
        tiny = self.command('wire', self.capture, '--chunk', 1)
        self.assertEqual(tiny, entire)
        self.assertEqual(entire[-1]['end'], self.capture.stat().st_size)
        indexes = self.command('wire', self.capture, '--bounds', entire[1]['begin'], entire[1]['end'])
        self.assertEqual(indexes, [entire[1]])
        self.assertEqual(entire[-1]['fields']['op'], 'done')
        self.assertIn('已结束', entire[-1]['fields']['note'])
        self.assertFalse((self.state / 'cases.db').exists())

    def test_migration_import_compares_timing_revisions_without_losing_old(self):
        first = self.command('ingest', 'case', self.capture)
        self.capture.write_bytes(b''.join(migration()))
        later = self.command('ingest', 'case', self.capture, '--chunk', 31)
        compared = self.command('compare', 'case', first['checksum'], later['checksum'])
        self.assertEqual(compared['changes'][0]['changes'], {'ended': [108, 103]})
        self.assertEqual(self.command('verify', 'case')['valid_snapshots'], 2)
        self.assertEqual(self.command('report', 'case', '--checksum', first['checksum']), first)
        self.assertEqual(self.command('worker-scope', 'case', 'target', 2)['event_count'], 2)
        self.assertEqual(self.command('summary', 'case')['unresolved'], 1)

    def test_offline_time_window_and_no_source_rebinding(self):
        base = self.command('ingest', 'case', self.capture)
        self.command('dispatch', 'case', 'slow', 'origin', 1, 100, 120, 'eviction')
        self.capture.write_bytes(b''.join(migration()))
        self.command('ingest', 'case', self.capture)
        self.assertEqual(self.command('window', 'case', 'origin', 103, 110)['shown'], [])
        self.assertEqual(self.command('occupancy', 'case', 'origin', 95, 103)['largest_overlap'], 1)
        self.assertEqual(self.command('evidence', 'slow')['checksum'], base['checksum'])
        match = self.command('match-proof', 'slow', 'case')
        self.assertTrue(match['same_capture'])
        self.assertFalse(match['same_revision'])

    def test_http_case_ingestion_dispatch_return(self):
        self.assertEqual(self.web('GET', '/healthz'), (200, {'status': 'ok'}))
        services = self.web('GET', '/routes')[1]['routes']
        self.assertTrue(all(link in services for link in ('POST /capture', 'POST /dispatch', 'POST /return')))
        code, capture = self.web('POST', '/capture?case=case', self.capture.read_bytes())
        self.assertEqual(code, 201)
        self.assertEqual(self.web('GET', '/case?case=case'), (200, capture))
        scope = {'incident': 'issue', 'worker': 'origin', 'epoch': 1, 'channel': 'elapsed', 'low': 96, 'high': 120}
        code, order = self.web('POST', '/dispatch?case=case', scope)
        self.assertEqual(code, 201)
        self.assertEqual(order['archive_checksum'], capture['checksum'])
        result = {'worker': 'origin', 'epoch': 1, 'timestamp': 108, 'value': 12}
        code, closed = self.web('POST', '/return?incident=issue', result)
        self.assertEqual(code, 200)
        self.assertEqual(closed['return'], result)
        self.assertEqual(self.web('GET', '/order?incident=issue'), (200, closed))

    def test_http_bad_requests_preserve_tap_inventory(self):
        self.assertEqual(self.web('POST', '/capture?case=a&case=b', self.capture.read_bytes())[0], 422)
        self.assertEqual(self.web('GET', '/order?incident=no')[0], 404)
        self.assertEqual(self.web('GET', '/unknown')[0], 404)
        self.assertEqual(self.web('POST', '/return?incident=no', {'worker': 'origin'})[0], 422)
        self.assertEqual(self.web('GET', '/tap?incident=no'), (200, {'incident': 'no', 'available': 1}))

    def test_http_migration_routes_and_rejected_return_audit(self):
        from spantap.scenarios.fixtures import migration as handover

        self.capture.write_bytes(b''.join(handover()))
        self.web('POST', '/capture?case=case', self.capture.read_bytes())
        code, proof_page = self.web('GET', '/migration?case=case')
        self.assertEqual(code, 200)
        self.assertEqual(proof_page['migrations'][0]['status'], 'verified')
        scope = {'incident': 'move', 'worker': 'target', 'epoch': 2, 'channel': 'elapsed', 'low': 100, 'high': 120}
        self.assertEqual(self.web('POST', '/dispatch?case=case', scope)[0], 201)
        bad = {'worker': 'target', 'epoch': 5, 'timestamp': 110, 'value': 7}
        code, rejected = self.web('POST', '/return?incident=move', bad)
        self.assertEqual(code, 422)
        self.assertEqual(rejected['attempt'], 1)
        code, audit = self.web('GET', '/returns?incident=move')
        self.assertEqual(code, 200)
        self.assertEqual(audit['attempts'][0]['reason'], 'return came from different worker generation')
        good = {'worker': 'target', 'epoch': 2, 'timestamp': 115, 'value': 13}
        self.assertEqual(self.web('POST', '/return?incident=move', good)[1]['phase'], 'closed')
        self.assertEqual(self.web('GET', '/order?incident=move')[1]['migration_leg'], 'target')

    def test_http_original_snapshot_can_be_addressed_after_second_import(self):
        original = self.web('POST', '/capture?case=case', self.capture.read_bytes())[1]
        next_version = self.web('POST', '/capture?case=case', b''.join(migration()))[1]
        self.assertNotEqual(original['checksum'], next_version['checksum'])
        query = '/case?case=case&checksum=' + original['checksum']
        self.assertEqual(self.web('GET', query), (200, original))
        self.assertEqual(self.web('GET', '/case?case=case'), (200, next_version))
        trace = original['trace']['intervals'][0]
        self.assertEqual(trace['run_ms'], 12)
        self.assertEqual(trace['source'][-1][1], self.capture.stat().st_size)

    def test_capture_verification_recovers_missing_lf_then_complete_object(self):
        raw = self.capture.read_bytes()
        self.capture.write_bytes(raw[:-1] + raw)
        doc = self.command('ingest', 'corrupt', self.capture, '--chunk', 1)
        self.assertEqual(doc['trace']['input']['rejected'], {'missing_lf': 1})
        self.assertEqual(doc['trace']['input']['replayed'], 2)
        self.assertEqual(len(doc['trace']['events']), 3)
        [span] = doc['trace']['intervals']
        self.assertEqual(span['run_ms'], 12)
        self.assertEqual(span['source'][2][1], self.capture.stat().st_size)

    def test_missing_case_and_unbound_span_read_returns_clear_json(self):
        self.assertIn('absent', self.command('report', 'absent', status=1)['error'])
        self.command('ingest', 'case', self.capture)
        state = self.command('span', 'case', 'wrong', 'decode')
        self.assertEqual(state, {'case': 'case', 'batch': 'wrong', 'span': 'decode', 'intervals': [],
                                 'migrations': []})
        want = self.command('span', 'case', 'prefill', 'decode')
        self.assertEqual(want['intervals'][0]['run_ms'], 12)
        self.assertEqual(self.command('cases')['cases'], [{'name': 'case', 'imports': 1}])

    def test_http_duplicate_valid_return_leaves_closed_order_single(self):
        self.web('POST', '/capture?case=case', self.capture.read_bytes())
        scope = {'incident': 'spike', 'worker': 'origin', 'epoch': 1, 'channel': 'elapsed', 'low': 96, 'high': 120}
        created = self.web('POST', '/dispatch?case=case', scope)[1]
        result = {'worker': 'origin', 'epoch': 1, 'timestamp': 108, 'value': 12}
        j = self.web('POST', '/return?incident=spike', result)
        self.assertEqual(j[1]['reference'], created['reference'])
        self.assertEqual(self.web('POST', '/return?incident=spike', result), j)
        self.assertEqual(self.web('POST', '/return?incident=spike', {**result, 'value': 22})[0], 422)
        self.assertEqual(self.web('GET', '/order?incident=spike'), j)
        self.assertEqual(self.web('GET', '/tap?incident=spike')[1]['reservation'], created['reservation'])

    def test_submitting_a_different_case_does_not_spend_a_second_tap(self):
        self.command('ingest', 'one', self.capture)
        self.command('ingest', 'two', self.capture)
        first = self.command('dispatch', 'one', 'slow', 'origin', 1, 100, 120, 'elapsed')
        blocked = self.command('dispatch', 'two', 'slow', 'origin', 1, 100, 120, 'elapsed', status=1)
        self.assertEqual(blocked['error'], 'incident already has an order')
        self.assertEqual(self.command('order', 'slow'), first)
        self.assertEqual(self.command('feed')['entries'][0]['reservation'], first['reservation'])
        self.assertEqual(len(self.command('feed')['entries']), 1)

    def test_migration_fixtures_are_equal_under_baseline_and_tail_probe(self):
        snapshot = self.command('migration-probe')
        self.assertTrue(snapshot['equal_bytes'])
        self.assertTrue(snapshot['baseline_report_equal_except_bytes'])
        self.assertEqual(snapshot['missing_intervals'][0]['reason'], 'missing_queue')
        self.assertEqual(snapshot['rejections'], {})
        self.assertEqual(snapshot['positive_migrations'][0]['status'], 'verified')
        self.assertEqual(snapshot['wrong_transfer_migrations'][0]['status'], 'unverified')
        offset = self.capture.stat().st_size
        endings = self.command('fault-replay', offset - 1, offset)
        self.assertEqual(endings['coordinates'][0]['events'], 2)
        self.assertEqual(endings['coordinates'][1]['events'], 3)
