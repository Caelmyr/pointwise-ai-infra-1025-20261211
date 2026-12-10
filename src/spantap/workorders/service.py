from pathlib import Path

from ..events.contracts import identity
from ..migrations.service import find_proof
from ..taps.contracts import Scope
from .contracts import Order, return_reference
from .files import DispatchBook


class WorkOrders:
    def __init__(self, path, archive, pool):
        file = Path(path)
        file.parent.mkdir(parents=True, exist_ok=True)
        self.book = DispatchBook(file)
        self.archive = archive
        self.pool = pool

    def open(self, case, scope):
        prior = None
        try:
            prior = self.get(scope.incident)
        except KeyError:
            pass
        if prior:
            if prior['case'] != case:
                raise ValueError('incident already has an order')
            if prior['migration_leg'] == 'origin' and scope.channel != 'eviction':
                raise ValueError('origin leg of a migrated span only accepts an eviction (preemption reason) order')
            if prior['migration_leg'] == 'target' and scope.channel != 'elapsed':
                raise ValueError('target leg of a migrated span only accepts an elapsed (actual run time) order')
            ticket = self.pool.ask(scope)
            if prior['reservation'] != ticket['reservation']:
                raise ValueError('worker order does not own this tap')
            return prior
        snapshot = self.archive.read(case)
        workers = {(row['key']['worker'], row['key']['epoch']) for row in snapshot['trace']['events']}
        if (scope.worker, scope.epoch) not in workers:
            raise ValueError('tap scope not observed in trace')
        proof, leg = find_proof(snapshot['trace'], scope.worker, scope.epoch)
        binding = self._binding(proof, leg, scope)
        ticket = self.pool.ask(scope)
        order = Order(scope.incident, case, snapshot['checksum'], ticket['reservation'], scope.worker,
                      scope.epoch, 'waiting', **binding)
        return self.book.dispatch(order)

    @staticmethod
    def _binding(proof, leg, scope):
        if proof is None:
            return {}
        if leg == 'origin' and scope.channel != 'eviction':
            raise ValueError('origin leg of a migrated span only accepts an eviction (preemption reason) order')
        if leg == 'target' and scope.channel != 'elapsed':
            raise ValueError('target leg of a migrated span only accepts an elapsed (actual run time) order')
        return {'transfer': proof['transfer'], 'migration_leg': leg, 'migration_status': proof['status']}

    def get(self, incident):
        return self.book.get(identity(incident))

    def submit(self, incident, observation):
        incident = identity(incident)
        current = self.get(incident)
        try:
            self.pool.verify(incident, current['reservation'], observation)
        except ValueError as exc:
            attempt = self.book.reject(incident, observation, str(exc))
            raise RejectedReturn(attempt, str(exc)) from exc
        return self.book.submit(incident, observation)

    def preflight(self, incident, observation):
        current = self.get(incident)
        self.pool.verify(incident, current['reservation'], observation)
        return {'valid': True, 'reservation': current['reservation'], 'reference': current['reference'],
                'return_reference': return_reference(current['reference'], observation)}

    def rejected_returns(self, incident):
        return {'incident': identity(incident), 'attempts': self.book.rejected(identity(incident))}

    def show_evidence(self, incident):
        published = self.get(incident)
        scope = Scope(**self.pool.status(incident)['scope'])
        source = self.archive.read(published['case'], published['archive_checksum'])
        pool = self.pool.status(incident)
        matching = [event for event in source['trace']['events']
                    if event['key']['worker'] == scope.worker and event['key']['epoch'] == scope.epoch]
        response = {'incident': incident, 'checksum': source['checksum'], 'tap': pool, 'source_events': matching,
                    'return_status': published['phase']}
        if published['transfer'] is not None:
            proof, leg = find_proof(source['trace'], published['worker'], published['epoch'])
            response['migration'] = {'leg': leg, 'proof': proof}
        return response

    def diagnose(self, incident):
        selected = self.get(incident)
        report = {'incident': incident, 'phase': selected['phase'], 'reference': selected['reference'],
                  'reservation': selected['reservation'], 'return_reference': None,
                  'eviction': None, 'run_ms': None,
                  'migration': self._migration_view(selected) if selected['transfer'] is not None else None}
        if selected['return'] is None:
            return report
        value = selected['return']
        scope = self.pool.window(incident)
        if scope['channel'] == 'eviction':
            report['eviction'] = value['value']
        else:
            report['run_ms'] = value['value']
        report['observed_at'] = value['timestamp']
        report['return_reference'] = return_reference(selected['reference'], _observation(value))
        return report

    @staticmethod
    def _migration_view(selected):
        delivered = selected['phase'] == 'closed'
        return {'transfer': selected['transfer'], 'leg': selected['migration_leg'],
                'proof_status': selected['migration_status'],
                'eviction': 'delivered' if delivered and selected['migration_leg'] == 'origin' else None,
                'run_ms': 'delivered' if delivered and selected['migration_leg'] == 'target' else None}

    def proof_matches(self, incident, archive_name):
        order = self.get(incident)
        candidate = self.archive.read(archive_name)
        return {'incident': incident, 'same_capture': order['case'] == archive_name,
                'same_revision': order['archive_checksum'] == candidate['checksum']}


class RejectedReturn(ValueError):
    def __init__(self, attempt, reason):
        super().__init__(reason)
        self.attempt = attempt
        self.reason = reason


def _observation(value):
    from ..taps.contracts import Observation

    return Observation(value['worker'], value['epoch'], value['timestamp'], value['value'])
