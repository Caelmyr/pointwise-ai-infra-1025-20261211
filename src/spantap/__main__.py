import argparse
import json
from pathlib import Path
import sys

from .archive.service import Archive
from .jsonseq.service import directory
from .scenarios.service import benchmark, demo, fault_grid, inspect_two_migrations, probe_trials, sample_counts
from .server import run
from .taps.contracts import Observation, Scope
from .taps.service import TapPool
from .workorders.service import WorkOrders


def options():
    cli = argparse.ArgumentParser(description='Inspect inference spans and issue one diagnostic tap')
    cli.add_argument('--state', default=Path('.spantap'), type=Path)
    command = cli.add_subparsers(dest='command', required=True)
    ingest = command.add_parser('ingest')
    ingest.add_argument('case')
    ingest.add_argument('input')
    ingest.add_argument('--chunk', type=int, default=16384)
    index = command.add_parser('wire')
    index.add_argument('input')
    index.add_argument('--chunk', type=int, default=16384)
    index.add_argument('--bounds', nargs=2, type=int)
    report = command.add_parser('report')
    report.add_argument('case')
    report.add_argument('--checksum')
    for name in ('summary', 'history', 'verify'):
        command.add_parser(name).add_argument('case')
    inventory = command.add_parser('cases')
    inventory.add_argument('--after', default='')
    span = command.add_parser('span')
    span.add_argument('case')
    span.add_argument('batch')
    span.add_argument('span')
    handover = command.add_parser('handover')
    handover.add_argument('case')
    handover.add_argument('--batch')
    handover.add_argument('--span')
    leg = command.add_parser('handover-scope')
    leg.add_argument('case')
    leg.add_argument('worker')
    leg.add_argument('epoch', type=int)
    window = command.add_parser('window')
    window.add_argument('case')
    window.add_argument('worker')
    window.add_argument('begin', type=int)
    window.add_argument('end', type=int)
    reserve = command.add_parser('dispatch')
    reserve.add_argument('case')
    reserve.add_argument('incident')
    reserve.add_argument('worker')
    reserve.add_argument('epoch', type=int)
    reserve.add_argument('low', type=int)
    reserve.add_argument('high', type=int)
    reserve.add_argument('channel', choices=('eviction', 'elapsed'))
    for name in ('check-return', 'submit'):
        submit = command.add_parser(name)
        submit.add_argument('incident')
        submit.add_argument('worker')
        submit.add_argument('epoch', type=int)
        submit.add_argument('timestamp', type=int)
        submit.add_argument('value', help='JSON string or integer')
    for name in ('order', 'tap', 'evidence'):
        command.add_parser(name).add_argument('incident')
    rejected = command.add_parser('returns')
    rejected.add_argument('incident')
    feed = command.add_parser('feed')
    feed.add_argument('--after', type=int, default=0)
    command.add_parser('demo')
    command.add_parser('migration-probe')
    command.add_parser('diagnosis').add_argument('incident')
    worker_use = command.add_parser('tap-usage')
    worker_use.add_argument('--worker')
    proof = command.add_parser('match-proof')
    proof.add_argument('incident')
    proof.add_argument('case')
    diff = command.add_parser('compare')
    diff.add_argument('case')
    diff.add_argument('first')
    diff.add_argument('second')
    scopes = command.add_parser('worker-scope')
    scopes.add_argument('case')
    scopes.add_argument('worker')
    scopes.add_argument('epoch', type=int)
    active = command.add_parser('occupancy')
    active.add_argument('case')
    active.add_argument('worker')
    active.add_argument('begin', type=int)
    active.add_argument('end', type=int)
    generated = command.add_parser('sample-counts')
    generated.add_argument('count', type=int)
    generated.add_argument('workers', type=int)
    cuts = command.add_parser('fault-replay')
    cuts.add_argument('cuts', type=int, nargs='+')
    timer = command.add_parser('bench')
    timer.add_argument('--count', type=int, default=1000)
    timer.add_argument('--repeat', type=int, default=3)
    fuzz = command.add_parser('fuzz')
    fuzz.add_argument('--runs', type=int, default=9)
    fuzz.add_argument('--seed', type=int, default=27)
    serve = command.add_parser('serve')
    serve.add_argument('--host', default='127.0.0.1')
    serve.add_argument('--port', type=int, default=8080)
    return cli


def chunks(path, size):
    if not 1 <= size <= 2**20:
        raise ValueError('invalid read size')
    with open(path, 'rb') as handle:
        while data := handle.read(size):
            yield data


def view(op):
    match op.command:
        case 'migration-probe':
            return inspect_two_migrations()
        case 'sample-counts':
            return sample_counts(op.count, op.workers)
        case 'wire':
            return directory(chunks(op.input, op.chunk), op.bounds)
        case 'fault-replay':
            return fault_grid(op.cuts)
        case 'bench':
            return benchmark(op.count, op.repeat)
        case 'fuzz':
            return probe_trials(op.runs, op.seed)
    archive = Archive(op.state / 'cases.db')
    match op.command:
        case 'ingest':
            return archive.add(op.case, chunks(op.input, op.chunk))
        case 'report':
            return archive.read(op.case, op.checksum)
        case 'summary':
            return archive.summary(op.case)
        case 'history':
            return archive.history(op.case)
        case 'verify':
            return archive.verify_history(op.case)
        case 'cases':
            return archive.list_cases(op.after)
        case 'span':
            return archive.span(op.case, op.batch, op.span)
        case 'handover':
            return archive.migrations(op.case, op.batch, op.span)
        case 'handover-scope':
            return archive.migration_scope(op.case, op.worker, op.epoch)
        case 'window':
            return archive.window(op.case, op.worker, op.begin, op.end)
        case 'occupancy':
            return archive.occupancy(op.case, op.worker, op.begin, op.end)
        case 'compare':
            return archive.compare(op.case, op.first, op.second)
        case 'worker-scope':
            return archive.scope_times(op.case, op.worker, op.epoch)
    pool = TapPool(op.state / 'taps.db')
    orders = WorkOrders(op.state / 'orders.db', archive, pool)
    match op.command:
        case 'dispatch':
            return orders.open(op.case, Scope(op.incident, op.worker, op.epoch, op.low, op.high, op.channel))
        case 'submit' | 'check-return':
            item = Observation(op.worker, op.epoch, op.timestamp, json.loads(op.value))
            return (orders.submit if op.command == 'submit' else orders.preflight)(op.incident, item)
        case 'order':
            return orders.get(op.incident)
        case 'tap':
            return pool.status(op.incident)
        case 'evidence':
            return orders.show_evidence(op.incident)
        case 'returns':
            return orders.rejected_returns(op.incident)
        case 'diagnosis':
            return orders.diagnose(op.incident)
        case 'tap-usage':
            return pool.usage_envelope(op.worker)
        case 'match-proof':
            return orders.proof_matches(op.incident, op.case)
        case 'feed':
            return pool.feed(op.after)
        case 'demo':
            return demo(archive, orders)
        case 'serve':
            run(archive, orders, op.host, op.port)


def main(argv=None):
    parsed = options().parse_args(argv)
    try:
        result = view(parsed)
    except (ValueError, OSError, KeyError) as exc:
        print(json.dumps({'error': str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1
    if result is not None:
        print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
