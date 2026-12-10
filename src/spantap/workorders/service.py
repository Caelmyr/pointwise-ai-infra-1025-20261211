from pathlib import Path

from ..events.contracts import identity
from ..taps.contracts import Scope
from .contracts import Order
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
            ticket = self.pool.ask(scope)
            if prior['reservation'] != ticket['reservation']:
                raise ValueError('worker order does not own this tap')
            return prior
        snapshot = self.archive.read(case)
        workers = {(row['key']['worker'], row['key']['epoch']) for row in snapshot['trace']['events']}
        if (scope.worker, scope.epoch) not in workers:
            raise ValueError('tap scope not observed in trace')
        ticket = self.pool.ask(scope)
        order = Order(scope.incident, case, snapshot['checksum'], ticket['reservation'], scope.worker,
                      scope.epoch, 'waiting')
        return self.book.dispatch(order)

    def get(self, incident):
        return self.book.get(identity(incident))

    def submit(self, incident, observation):
        return self.book.submit(identity(incident), observation)

    def preflight(self, incident, observation):
        current = self.get(incident)
        self.pool.verify(incident, current['reservation'], observation)
        return {'valid': True, 'reservation': current['reservation'], 'reference': current['reference']}

    def show_evidence(self, incident):
        published = self.get(incident)
        scope = Scope(**self.pool.status(incident)['scope'])
        source = self.archive.read(published['case'], published['archive_checksum'])
        pool = self.pool.status(incident)
        matching = [event for event in source['trace']['events']
                    if event['key']['worker'] == scope.worker and event['key']['epoch'] == scope.epoch]
        return {'incident': incident, 'checksum': source['checksum'], 'tap': pool, 'source_events': matching,
                'return_status': published['phase']}

    def diagnose(self, incident):
        selected = self.get(incident)
        report = {'incident': incident, 'phase': selected['phase'], 'reference': selected['reference'],
                  'eviction': None, 'run_ms': None}
        if selected['return'] is None:
            return report
        value = selected['return']
        scope = self.pool.window(incident)
        if scope['channel'] == 'eviction':
            report['eviction'] = value['value']
        else:
            report['run_ms'] = value['value']
        report['observed_at'] = value['timestamp']
        return report

    def proof_matches(self, incident, archive_name):
        order = self.get(incident)
        candidate = self.archive.read(archive_name)
        return {'incident': incident, 'same_capture': order['case'] == archive_name,
                'same_revision': order['archive_checksum'] == candidate['checksum']}
