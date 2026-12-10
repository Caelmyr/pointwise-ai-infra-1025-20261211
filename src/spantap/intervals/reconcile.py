from dataclasses import asdict

from ..events.contracts import Opcode
from .contracts import Timeline


def make_interval(key, history, lineage):
    queued = history.get(Opcode.QUEUED)
    started = history.get(Opcode.STARTED)
    done = history.get(Opcode.DONE)
    dropped = history.get(Opcode.DROPPED)
    if queued is None:
        raise ValueError('missing_queue')
    if done and dropped:
        raise ValueError('two_terminal_events')
    final = done or dropped
    spans = tuple(sorted((event.begin, event.end) for event in history.values()))
    status = final.opcode.value if final else 'open'
    return Timeline(key, queued.when, started.when if started else None, final.when if final else None,
                    status, spans, tuple(lineage(key)), final.note if final else None)


def group(book):
    rows = {}
    for (key, opcode), event in book.unique.items():
        rows.setdefault(key, {})[opcode] = event
    for key in sorted(rows):
        yield key, rows[key]


def render(timeline):
    return {**asdict(timeline), 'wait_ms': timeline.wait_ms, 'run_ms': timeline.run_ms}


def duplicates_for(rows):
    spotted = {}
    for row in rows:
        key = row['key']
        business = key['batch'], key['span']
        spotted.setdefault(business, []).append((key['worker'], key['epoch']))
    return [{'batch': batch, 'span': span, 'scopes': values} for (batch, span), values in sorted(spotted.items())
            if len(values) > 1]
