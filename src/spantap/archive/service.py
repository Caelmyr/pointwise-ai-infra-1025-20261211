from ..events.contracts import identity
from ..intervals.service import durations, overlaps, reconstruct, select
from ..migrations.service import find_proof, proofs_for
from .contracts import Case
from .journal import CaseLog


class Archive:
    def __init__(self, path):
        self.log = CaseLog(path)

    def add(self, name, chunks):
        identity(name)
        report = reconstruct(chunks)
        case = Case.freeze(name, report)
        self.log.append(case)
        return case.verified()

    def read(self, name, checksum=None):
        return self.log.read(identity(name), checksum).verified()

    def summary(self, name):
        saved = self.read(name)
        return {'case': name, 'checksum': saved['checksum'], 'workers': durations(saved['trace']),
                'unresolved': len(saved['trace']['unresolved']), 'events': len(saved['trace']['events'])}

    def window(self, name, worker, begin, end):
        saved = self.read(name)
        return {'case': name, 'worker': worker, 'shown': overlaps(saved['trace'], worker, begin, end)}

    def history(self, name):
        return {'case': name, 'snapshots': self.log.history(identity(name))}

    def list_cases(self, after='', limit=100):
        if not 1 <= limit <= 1000:
            raise ValueError('invalid case listing limit')
        found = self.log.inventory(identity(after) if after else '', limit)
        return {'cases': found, 'after': found[-1]['name'] if found else after}

    def span(self, name, batch, span):
        trace = self.read(name)['trace']
        return {'case': name, 'batch': batch, 'span': span, 'intervals': select(trace, batch=batch, span=span),
                'migrations': proofs_for(trace, batch, span)}

    def migrations(self, name, batch=None, span=None):
        trace = self.read(name)['trace']
        return {'case': name, 'migrations': proofs_for(trace, batch, span)}

    def migration_scope(self, name, worker, epoch):
        state = self.read(name)
        proof, leg = find_proof(state['trace'], worker, epoch)
        if proof is None:
            return {'case': name, 'worker': worker, 'epoch': epoch, 'migration': None}
        return {'case': name, 'worker': worker, 'epoch': epoch, 'leg': leg, 'migration': proof,
                'checksum': state['checksum']}

    def verify_history(self, name):
        clean = 0
        broken = []
        for sha in self.history(name)['snapshots']:
            try:
                self.read(name, sha)
            except (ValueError, KeyError):
                broken.append(sha)
            else:
                clean += 1
        return {'case': name, 'valid_snapshots': clean, 'broken': broken}

    def compare(self, name, first, second):
        from ..intervals.service import compare_windows, phases

        old = self.read(name, first)
        new = self.read(name, second)
        earlier = old['trace']['intervals']
        later = new['trace']['intervals']
        return {'case': name, 'from': first, 'to': second, 'earlier': phases(earlier), 'later': phases(later),
                'changes': compare_windows(earlier, later)}

    def occupancy(self, name, worker, low, high):
        from ..intervals.service import occupancy

        value = self.read(name)
        return {'case': name, 'worker': worker, 'checksum': value['checksum'],
                **occupancy(select(value['trace'], worker=worker), low, high)}

    def scope_times(self, name, worker, epoch):
        data = self.read(name)['trace']['events']
        matching = [row for row in data if row['key']['worker'] == worker and row['key']['epoch'] == epoch]
        clocks = [row['when'] for row in matching]
        if not clocks:
            return {'case': name, 'worker': worker, 'epoch': epoch, 'empty': True}
        return {'case': name, 'worker': worker, 'epoch': epoch, 'empty': False,
                'min_time': min(clocks), 'max_time': max(clocks), 'event_count': len(clocks)}

    def download(self, name, checksum):
        entry = self.log.read(identity(name), checksum)
        entry.verified()
        return entry.data

    def resolve_unique(self, name, worker, span, epoch):
        state = self.read(name)
        choices = select(state['trace'], worker=worker, span=span)
        eligible = [row for row in choices if row['key']['epoch'] == epoch]
        if not eligible:
            raise KeyError((worker, span, epoch))
        if len(eligible) > 1:
            raise ValueError('span name appears in multiple batches')
        return {'checksum': state['checksum'], **eligible[0]}
