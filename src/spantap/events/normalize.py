from collections import Counter

from .contracts import Event, Key, Opcode


class EventBook:
    def __init__(self, cap=200000):
        if not 1 <= cap <= 1000000:
            raise ValueError('event count outside supported range')
        self.cap = cap
        self.unique = {}
        self.frequency = Counter()
        self.replayed = 0

    def add(self, item):
        raw = item.fields
        try:
            category = Opcode(raw['op'])
            key = Key(raw['batch'], raw['worker'], raw['span'], raw['epoch'])
            event = Event(key, category, raw['at'], item.begin, item.end, raw.get('parent'), raw.get('note'),
                          raw.get('transfer'), raw.get('destination'), raw.get('destination_epoch'))
        except KeyError as exc:
            raise ValueError(f'missing field {exc.args[0]}') from exc
        index = key, category
        current = self.unique.get(index)
        if current is not None:
            if (current.when, current.parent, current.note, current.transfer, current.destination,
                    current.destination_epoch) != (event.when, event.parent, event.note, event.transfer,
                                                   event.destination, event.destination_epoch):
                raise ValueError('conflicting_event')
            self.replayed += 1
            return None
        if len(self.unique) >= self.cap:
            raise ValueError('event_book_full')
        self.unique[index] = event
        self.frequency[category.value] += 1
        return event

    def workers(self):
        result = Counter(event.key.worker for event in self.unique.values())
        return dict(sorted(result.items()))

    def lineage(self, key):
        chain = []
        visited = {key.span}
        focus = key
        while (focus, Opcode.QUEUED) in self.unique:
            hop = self.unique[focus, Opcode.QUEUED]
            if not hop.parent:
                break
            if hop.parent in visited:
                raise ValueError('cyclic_parent')
            chain.append(hop.parent)
            visited.add(hop.parent)
            focus = Key(key.batch, key.worker, hop.parent, key.epoch)
        return chain
