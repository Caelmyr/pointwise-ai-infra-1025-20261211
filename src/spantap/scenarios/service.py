from math import ceil
from time import perf_counter
import tracemalloc

from ..intervals.service import reconstruct
from ..taps.contracts import Observation, Scope
from .contracts import Setting
from .fixtures import chunks, generated, migration, normal


def demo(archive, orders):
    report = archive.add('small', normal())
    scope = Scope('slow', 'origin', 1, 100, 120, 'elapsed')
    active = orders.open('small', scope)
    answer = Observation('origin', 1, 108, 12)
    check = orders.preflight('slow', answer)
    receipt = orders.submit('slow', answer)
    return {'checksum': report['checksum'], 'span_count': len(report['trace']['intervals']),
            'issued': active, 'checked': check, 'receipt': receipt}


def probe_trials(trials, seed):
    if not 1 <= trials <= 1000:
        raise ValueError('trial count outside range')
    valid = b''.join(normal())
    data = [valid, b'garbage\x1e{"at":\x1e' + b''.join(migration()) + valid[:-5]]
    for source in data:
        expected = reconstruct([source])
        if reconstruct((bytes([element]) for element in source)) != expected:
            raise AssertionError('singleton slices lost trace evidence')
        for iteration in range(trials):
            if reconstruct(chunks(source, 61, seed + iteration)) != expected:
                raise AssertionError('varying source split lost trace evidence')
    return {'runs': (trials + 1) * len(data), 'seed': seed, 'bytes': sum(map(len, data))}


def benchmark(count, repeats):
    settings = Setting(count, 11)
    if not 1 <= repeats <= 20:
        raise ValueError('invalid bench repeats')
    values = []
    tracemalloc.start()
    try:
        for _ in range(repeats):
            start = perf_counter()
            report = reconstruct(generated(settings))
            values.append(perf_counter() - start)
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    return {'spans': len(report['intervals']), 'spans_per_second': count * repeats / sum(values),
            'p95_ms': sorted(values)[ceil(repeats * .95) - 1] * 1000, 'peak_bytes': peak,
            'events': len(report['events'])}


def fault_grid(cuts):
    source = b''.join(normal())
    result = []
    for stop in cuts:
        if not 0 <= stop <= len(source):
            raise ValueError('cut outside input')
        raw = source[:stop]
        whole = reconstruct([raw])
        if whole != reconstruct(chunks(raw, 13, stop)):
            raise AssertionError('truncated source changed under splitting')
        result.append({'stop': stop, 'events': len(whole['events']), 'faults': whole['input']['rejected']})
    return {'coordinates': result, 'source_bytes': len(source)}


def sample_counts(count, workers, multiline=False):
    setting = Setting(count, workers, multiline)
    baseline = reconstruct(generated(setting))
    by_worker = baseline['input']['workers']
    expected = {label: spans * 3 for label, spans in setting.histogram().items()}
    if by_worker != expected:
        raise AssertionError('worker partition counts changed')
    return {'expected': expected, 'actual': by_worker, 'intervals': len(baseline['intervals'])}


def inspect_two_migrations():
    positive = b''.join(migration())
    wrong = b''.join(migration(stale=True))
    equal_bytes = len(positive) == len(wrong)
    left = reconstruct([positive])
    right = reconstruct([wrong])

    def without_token(trace):
        baseline = {key: value for key, value in trace.items() if key != 'migrations'}
        baseline['events'] = [{key: value for key, value in event.items() if key != 'transfer'}
                              for event in baseline['events']]
        return baseline

    return {'equal_bytes': equal_bytes,
            'baseline_report_equal_except_bytes': without_token(left) == without_token(right),
            'positive_migrations': left['migrations'],
            'wrong_transfer_migrations': right['migrations'],
            'complete_scopes': left['scope_collisions'], 'missing_intervals': left['unresolved'],
            'rejections': left['input']['rejected']}


def compare_chunk_budget(size, seed):
    original = b''.join(normal())
    parts = list(chunks(original, size, seed))
    return {'bytes': sum(len(item) for item in parts), 'chunks': len(parts), 'max': max(map(len, parts)),
            'seed': seed, 'result': reconstruct(parts)['intervals']}


def diagnostics_windows():
    from ..intervals.service import occupancy

    snapshot = reconstruct(normal())
    return {'start_boundary': occupancy(snapshot['intervals'], 92, 96),
            'full': occupancy(snapshot['intervals'], 96, 108),
            'end_boundary': occupancy(snapshot['intervals'], 108, 120)}


def full_size_sample():
    sample = b''.join(migration())
    return {'migration_bytes': len(sample), 'ordinary_bytes': sum(map(len, normal()))}
