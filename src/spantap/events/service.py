from collections import Counter, deque
from dataclasses import asdict

from ..jsonseq.contracts import DecodeFault
from ..jsonseq.service import slices
from .normalize import EventBook


def parse(chunks, byte_limit=16384, sample_size=32):
    if not 0 <= sample_size <= 1000:
        raise ValueError('invalid fault sample budget')
    book = EventBook()
    failures = Counter()
    sampled = deque(maxlen=sample_size)
    for item in slices(chunks, byte_limit):
        if isinstance(item, DecodeFault):
            reason = item.reason
        else:
            try:
                book.add(item)
                continue
            except ValueError as exc:
                reason = str(exc)
        failures[reason] += 1
        sampled.append({'begin': item.begin, 'end': item.end, 'reason': reason})
    return book, {'by_op': dict(book.frequency), 'replayed': book.replayed, 'workers': book.workers(),
                  'rejected': dict(failures), 'sampled': list(sampled)}


def details(book, worker):
    result = []
    for event in book.unique.values():
        if worker is not None and event.key.worker != worker:
            continue
        value = asdict(event)
        value['opcode'] = event.opcode.value
        result.append(value)
    return sorted(result, key=lambda row: row['begin'])


def find_event(book, key, category):
    from .contracts import Opcode

    event = book.unique.get((key, Opcode(category)))
    if event is None:
        raise KeyError(key)
    return {'scope': asdict(key), 'at': event.when, 'parent': event.parent,
            'note': event.note, 'provenance': [event.begin, event.end]}


def key_timeline(book, key):
    return [{'at': event.when, 'operation': op.value, 'origin': [event.begin, event.end]}
            for (scope, op), event in sorted(book.unique.items(), key=lambda item: item[1].begin) if scope == key]


def window_count(book, worker, start, stop):
    if not 0 <= start < stop:
        raise ValueError('bad event counter window')
    return sum(event.key.worker == worker and start <= event.when < stop for event in book.unique.values())
