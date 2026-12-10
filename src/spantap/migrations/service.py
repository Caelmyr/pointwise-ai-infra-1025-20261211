from .reconcile import build_migrations


def proofs_for(trace, batch=None, span=None):
    rows = build_migrations(trace['events'])
    return [row for row in rows if (batch is None or row['batch'] == batch)
            and (span is None or row['span'] == span)]


def find_proof(trace, worker, epoch):
    """Return the handover whose origin or destination leg owns the scope."""
    for proof in build_migrations(trace['events']):
        origin, target = proof['origin']['scope'], proof['target']['scope']
        if (origin['worker'], origin['epoch']) == (worker, epoch):
            return proof, 'origin'
        if (target['worker'], target['epoch']) == (worker, epoch):
            return proof, 'target'
    return None, None
