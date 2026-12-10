from dataclasses import dataclass, field

from ..events.contracts import Key, Opcode


def _extent(event):
    return [event['begin'], event['end']]


def _scope(key):
    return {'batch': key.batch, 'worker': key.worker, 'span': key.span, 'epoch': key.epoch}


def _key(event):
    return Key(**event['key'])


def _is(event, opcode):
    return event['opcode'] == opcode.value


@dataclass
class _Proof:
    business: tuple[str, str]
    transfer: str
    origin: Key
    target: Key
    migrate: dict
    accept: dict | None = None
    origin_done: dict | None = None
    target_done: dict | None = None
    origin_history: dict = field(default_factory=dict)
    target_history: dict = field(default_factory=dict)
    unverified_dones: list = field(default_factory=list)
    conflicts: list[str] = field(default_factory=list)
    details: list[str] = field(default_factory=list)


def build_migrations(events):
    """Reconstruct cross-worker handovers from the actual event records.

    A migration is only verified when the destination worker's accept uses the
    same transfer token, batch and span under the named destination epoch, and
    happens strictly after the origin handoff. The target done must follow that
    accept and carry the same transfer. Any conflict, missing link or generation
    mismatch leaves the measured dimensions unknown while retaining every raw
    byte range needed to re-check the decision.
    """
    migrates = [event for event in events if _is(event, Opcode.MIGRATE)]
    accepts = [event for event in events if _is(event, Opcode.ACCEPT)]
    histories = {}
    for event in events:
        histories.setdefault(_key(event), {})[Opcode(event['opcode'])] = event
    proofs = []
    claimed = set()
    def handoff_target(handoff):
        return Key(handoff['key']['batch'], handoff['destination'], handoff['key']['span'],
                   handoff['destination_epoch'])

    def matches_handoff(accept, handoff):
        return (accept['transfer'] == handoff['transfer'] and _key(accept) == handoff_target(handoff)
                and accept['key']['batch'] == handoff['key']['batch']
                and accept['key']['span'] == handoff['key']['span'])

    def target_took_another_token(handoff):
        target = handoff_target(handoff)
        return any(_key(accept) == target and accept['transfer'] != handoff['transfer'] for accept in accepts)

    for handoff in sorted(migrates, key=lambda event: event['begin']):
        target_key = handoff_target(handoff)
        proof = _Proof((handoff['key']['batch'], handoff['key']['span']), handoff['transfer'], _key(handoff),
                       target_key, handoff,
                       origin_history=histories.get(_key(handoff), {}), target_history=histories.get(target_key, {}))
        matching_accepts = [event for event in accepts if matches_handoff(event, handoff)]
        if not matching_accepts:
            same_token_elsewhere = [event for event in accepts
                                    if event['transfer'] == handoff['transfer']
                                    and (event['key']['batch'], event['key']['span'])
                                    == (handoff['key']['batch'], handoff['key']['span'])]
            if same_token_elsewhere:
                proof.conflicts.append('accept_generation_mismatch')
                proof.details.append('matching transfer token accepted under another worker generation')
                proof.accept = sorted(same_token_elsewhere, key=lambda event: event['begin'])[0]
                claimed.add((_key(proof.accept), proof.accept['transfer']))
            elif target_took_another_token(handoff):
                continue
            else:
                proof.conflicts.append('missing_accept')
                proof.details.append('no destination accept carries the transfer token under the named generation')
        else:
            accept = sorted(matching_accepts, key=lambda event: event['begin'])[0]
            proof.accept = accept
            claimed.add((_key(accept), accept['transfer']))
            if accept['when'] <= handoff['when']:
                proof.conflicts.append('accept_before_handoff')
                proof.details.append(f"accept at {accept['when']} does not follow handoff at {handoff['when']}")
        _attach_dones(events, proof)
        _validate_origin(proof)
        proofs.append(proof)
    for accept in sorted(accepts, key=lambda event: event['begin']):
        if (_key(accept), accept['transfer']) in claimed:
            continue
        proofs.append(_orphan_accept(events, accept, histories))
    return [_render(proof) for proof in sorted(proofs, key=lambda item: (item.business, item.migrate['begin']))]


def _attach_dones(events, proof):
    for event in events:
        if not _is(event, Opcode.DONE):
            continue
        key = _key(event)
        if key != proof.target and key != proof.origin:
            continue
        if event.get('transfer') == proof.transfer:
            if key == proof.target:
                proof.target_done = event
            else:
                proof.origin_done = event
        elif key == proof.target:
            # An unverified handover still keeps the destination done range so
            # the rejected causal link can be re-checked against raw bytes.
            proof.unverified_dones.append(event)


def _validate_origin(proof):
    queued = proof.origin_history.get(Opcode.QUEUED)
    started = proof.origin_history.get(Opcode.STARTED)
    if queued is None:
        proof.conflicts.append('missing_origin_queue')
    if started is None:
        proof.conflicts.append('missing_origin_start')
    elif queued is not None and started['when'] < queued['when']:
        proof.conflicts.append('origin_start_before_queue')
    if started is not None and proof.migrate['when'] < started['when']:
        proof.conflicts.append('handoff_before_origin_start')
    if queued is not None and proof.migrate['when'] < queued['when']:
        proof.conflicts.append('handoff_before_origin_queue')
    if proof.origin_done is not None:
        proof.details.append('origin done with the transfer token is a stale local close, not the post-migration end')
    if proof.accept is None:
        return
    target_started = proof.target_history.get(Opcode.STARTED)
    if target_started is not None and target_started['when'] < proof.accept['when']:
        proof.conflicts.append('target_start_before_accept')
    if 'accept_generation_mismatch' in proof.conflicts:
        return
    if proof.target_done is None:
        proof.conflicts.append('missing_target_done')
        proof.details.append('no target done carries the transfer token, so the post-migration end is unknown')
    elif proof.target_done['when'] <= proof.accept['when']:
        proof.conflicts.append('target_done_before_accept')
        proof.details.append('target done does not follow the verified accept')


def _orphan_accept(events, accept, histories):
    origin_hint = next((event for event in events
                        if _is(event, Opcode.MIGRATE) and event['transfer'] == accept['transfer']), None)
    conflicts = ['transfer_token_mismatch']
    details = ['accept transfer token matches no migrate event for the same batch, span and destination generation']
    if origin_hint is not None:
        details.append(f"migrate {origin_hint['transfer']} named {origin_hint['destination']}/"
                       f"{origin_hint['destination_epoch']}, accept arrived at "
                       f"{accept['key']['worker']}/{accept['key']['epoch']}")
    origin_key = _key(origin_hint) if origin_hint else Key(accept['key']['batch'], 'unknown',
                                                           accept['key']['span'], 1)
    proof = _Proof((accept['key']['batch'], accept['key']['span']), accept['transfer'], origin_key, _key(accept),
                   origin_hint or accept, accept, conflicts=conflicts, details=details,
                   origin_history=histories.get(origin_key, {}), target_history=histories.get(_key(accept), {}))
    _attach_dones(events, proof)
    return proof


def _render(proof):
    verified = not proof.conflicts
    queued = proof.origin_history.get(Opcode.QUEUED)
    started = proof.origin_history.get(Opcode.STARTED)
    target_started = proof.target_history.get(Opcode.STARTED)
    handoff_is_migrate = _is(proof.migrate, Opcode.MIGRATE)
    origin_events = [item for item in (queued, started, proof.migrate if handoff_is_migrate else None,
                                       proof.origin_done) if item is not None]
    target_events = [event for event in (proof.accept, proof.target_done) if event is not None]
    target_events.extend(proof.unverified_dones)
    origin_leg = {
        'scope': _scope(proof.origin),
        'queued_at': queued['when'] if queued else None,
        'started_at': started['when'] if started else None,
        'handoff_at': proof.migrate['when'] if handoff_is_migrate else None,
        'wait_ms': (started['when'] - queued['when'])
        if queued and started and started['when'] >= queued['when'] else None,
        'preemption_reason': proof.migrate.get('note') if handoff_is_migrate else None,
        'stale_local_done_at': proof.origin_done['when'] if proof.origin_done else None,
        'source': [_extent(event) for event in sorted(origin_events, key=lambda event: event['begin'])],
    }
    target_leg = {
        'scope': _scope(proof.target),
        'accept_at': proof.accept['when'] if proof.accept else None,
        'started_at': target_started['when'] if target_started else None,
        'done_at': proof.target_done['when'] if verified and proof.target_done else None,
        'unverified_done_at': [event['when'] for event in proof.unverified_dones] or (
            [proof.target_done['when']] if not verified and proof.target_done else None),
        'run_ms': (proof.target_done['when'] - proof.accept['when'])
        if verified and proof.target_done and proof.accept else None,
        'source': [_extent(event) for event in sorted(target_events, key=lambda event: event['begin'])],
    }
    return {
        'batch': proof.business[0],
        'span': proof.business[1],
        'transfer': proof.transfer,
        'status': 'verified' if verified else 'unverified',
        'conflicts': proof.conflicts,
        'details': proof.details,
        'origin': origin_leg,
        'target': target_leg,
        'source': [_extent(event) for event in sorted(origin_events + target_events, key=lambda event: event['begin'])],
    }
