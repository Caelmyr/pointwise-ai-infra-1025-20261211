from random import Random

from ..jsonseq.service import encode


def event(worker, span, epoch, op, at, *, note=None, parent=None, batch='prefill'):
    row = {'batch': batch, 'worker': worker, 'span': span, 'epoch': epoch, 'op': op, 'at': at}
    if note is not None:
        row['note'] = note
    if parent is not None:
        row['parent'] = parent
    return row


def normal():
    yield encode(event('origin', 'decode', 1, 'queued', 92), pretty=True)
    yield encode(event('origin', 'decode', 1, 'started', 96))
    yield encode(event('origin', 'decode', 1, 'done', 108, note='批次 JSON {\"x\":\"a\\b\"}\n已结束'))


def migration(*, stale=False):
    yield encode(event('origin', 'decode', 1, 'queued', 92))
    yield encode(event('origin', 'decode', 1, 'started', 96))
    body = event('origin', 'decode', 1, 'migrate', 100, note='转移\\\"标记')
    yield encode({**body, 'transfer': 'sw-17', 'destination': 'target', 'destination_epoch': 2}, pretty=True)
    confirm = event('target', 'decode', 2, 'accept', 102)
    yield encode({**confirm, 'transfer': 'sw-18' if stale else 'sw-17'})
    yield encode({**event('origin', 'decode', 1, 'done', 103), 'transfer': 'sw-17'})
    yield encode({**event('target', 'decode', 2, 'done', 115), 'transfer': 'sw-17'})


def generated(settings):
    for index in range(settings.count):
        worker = f'w{index % settings.workers}'
        begin = index * 19
        name = f'dec{index}'
        yield encode(event(worker, name, 1, 'queued', begin), pretty=settings.multiline)
        yield encode(event(worker, name, 1, 'started', begin + 2))
        yield encode(event(worker, name, 1, 'done', begin + 15, note='规范\\trace'))


def chunks(payload, span, seed):
    if span < 1:
        raise ValueError('split width must be positive')
    rng = Random(seed)
    cursor = 0
    while cursor < len(payload):
        stop = cursor + rng.randint(1, span)
        yield payload[cursor:stop]
        cursor = stop
