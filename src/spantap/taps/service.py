from dataclasses import asdict
import json
from pathlib import Path

from ..events.contracts import identity
from .capacity import Sampler
from .contracts import Observation, Scope


def validate(scope, observation):
    if (observation.worker, observation.epoch) != (scope.worker, scope.epoch):
        raise ValueError('return came from different worker generation')
    if not scope.low <= observation.timestamp < scope.high:
        raise ValueError('observation outside reserved window')
    if scope.channel == 'elapsed' and (type(observation.value) is not int or observation.value < 0):
        raise ValueError('elapsed sample needs a nonnegative integer')
    if scope.channel == 'eviction' and (type(observation.value) is not str or not observation.value.strip()):
        raise ValueError('eviction sample needs a reason')
    return True


class TapPool:
    def __init__(self, path):
        file = Path(path)
        file.parent.mkdir(parents=True, exist_ok=True)
        self.database = Sampler(file)

    def ask(self, scope):
        text = json.dumps(asdict(scope), sort_keys=True)
        ticket = self.database.reserve(scope.incident, text)
        return {'reservation': ticket, 'scope': asdict(scope)}

    def status(self, incident):
        row = self.database.reservation(identity(incident))
        if not row:
            return {'incident': incident, 'available': 1}
        return {'incident': incident, 'available': 0, 'reservation': row[0], 'scope': json.loads(row[1])}

    def verify(self, incident, number, observation):
        active = self.status(incident)
        if 'reservation' not in active or number != active['reservation']:
            raise ValueError('no matching tap ticket')
        return validate(Scope(**active['scope']), observation)

    def feed(self, after=0, limit=100):
        if after < 0 or not 1 <= limit <= 1000:
            raise ValueError('invalid reservation page')
        events = [{'reservation': counter, 'scope': json.loads(doc)}
                  for counter, doc in self.database.reservations(after, limit)]
        return {'entries': events, 'after': events[-1]['reservation'] if events else after}

    def window(self, incident):
        found = self.status(incident)
        if found['available']:
            return {'incident': incident, 'window': None}
        scope = Scope(**found['scope'])
        return {'incident': incident, 'window': [scope.low, scope.high], 'duration': scope.high - scope.low,
                'worker_epoch': [scope.worker, scope.epoch], 'channel': scope.channel}

    def usage(self, worker=None, after=0, limit=100):
        if worker is not None:
            identity(worker)
        page = self.feed(after, limit)
        tally = {}
        windows = []
        for event in page['entries']:
            scope = event['scope']
            owner = scope['worker']
            if worker is not None and owner != worker:
                continue
            tally[owner] = tally.get(owner, 0) + 1
            windows.append([scope['low'], scope['high']])
        return {'submitted': sum(tally.values()), 'by_worker': tally, 'windows': windows, 'after': page['after']}

    def usage_envelope(self, worker=None):
        cursor = 0
        earliest = None
        latest = None
        matched = 0
        while True:
            sample = self.usage(worker, cursor, 100)
            for start, stop in sample['windows']:
                earliest = start if earliest is None else min(earliest, start)
                latest = stop if latest is None else max(latest, stop)
            matched += sample['submitted']
            if sample['after'] == cursor:
                break
            cursor = sample['after']
        return {'worker': worker, 'registered_taps': matched, 'min_time': earliest, 'max_time': latest}

    def same_window(self, incident, scope):
        saved = self.window(incident)
        return saved['window'] == [scope.low, scope.high] and saved.get('worker_epoch') == [scope.worker, scope.epoch]
