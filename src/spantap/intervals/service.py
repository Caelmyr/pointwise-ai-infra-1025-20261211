from collections import Counter
from dataclasses import asdict

from ..events.service import details, parse
from ..migrations.reconcile import build_migrations
from .reconcile import duplicates_for, group, make_interval, render


def reconstruct(chunks):
    book, statistics = parse(chunks)
    intervals = []
    failures = []
    for key, history in group(book):
        try:
            timeline = make_interval(key, history, book.lineage)
        except ValueError as exc:
            failures.append({'key': asdict(key), 'reason': str(exc),
                             'source': sorted((event.begin, event.end) for event in history.values())})
        else:
            intervals.append(render(timeline))
    rendered = details(book, None)
    return {'input': statistics, 'intervals': intervals, 'unresolved': failures,
            'scope_collisions': duplicates_for(intervals), 'migrations': build_migrations(rendered),
            'events': rendered}


def select(snapshot, batch=None, worker=None, span=None):
    filter_by = {'batch': batch, 'worker': worker, 'span': span}
    return [row for row in snapshot['intervals'] if all(value is None or row['key'][key] == value
                                                         for key, value in filter_by.items())]


def durations(snapshot):
    counters = Counter()
    waits = Counter()
    runs = Counter()
    for row in snapshot['intervals']:
        worker = row['key']['worker']
        counters[worker] += 1
        if row['wait_ms'] is not None:
            waits[worker] += row['wait_ms']
        if row['run_ms'] is not None:
            runs[worker] += row['run_ms']
    return [{'worker': worker, 'observations': counters[worker], 'wait_ms': waits[worker], 'run_ms': runs[worker]}
            for worker in sorted(counters)]


def overlaps(snapshot, worker, low, high):
    if not 0 <= low < high:
        raise ValueError('invalid investigator window')
    return [row for row in select(snapshot, worker=worker)
            if row['queued'] < high and (row['ended'] is None or row['ended'] > low)]


def phases(rows):
    statuses = Counter(row['status'] for row in rows)
    longest = max((row['run_ms'] or 0 for row in rows), default=0)
    open_pending = sum(row['status'] == 'open' and row['started'] is None for row in rows)
    return {'state_counts': dict(statuses), 'longest_run_ms': longest, 'queued_pending': open_pending}


def compare_windows(old, new):
    def indexed(rows):
        return {tuple(item['key'][name] for name in ('batch', 'worker', 'span', 'epoch')): item for item in rows}

    before = indexed(old)
    after = indexed(new)
    changes = []
    for key in sorted(before.keys() | after.keys()):
        left, right = before.get(key, {}), after.get(key, {})
        fields = ('queued', 'started', 'ended', 'status')
        updated = {field: [left.get(field), right.get(field)] for field in fields if left.get(field) != right.get(field)}
        if updated:
            changes.append({'scope': list(key), 'changes': updated})
    return changes


def occupancy(rows, start, end):
    if not 0 <= start < end:
        raise ValueError('window end must follow start')
    endpoints = Counter()
    for row in rows:
        if row['started'] is None:
            continue
        low = max(row['started'], start)
        high = min(row['ended'] if row['ended'] is not None else end, end)
        if low < high:
            endpoints[low] += 1
            endpoints[high] -= 1
    running = 0
    peak = 0
    for clock in sorted(endpoints):
        running += endpoints[clock]
        peak = max(peak, running)
    return {'largest_overlap': peak, 'boundaries': sorted(endpoints), 'window': [start, end]}
