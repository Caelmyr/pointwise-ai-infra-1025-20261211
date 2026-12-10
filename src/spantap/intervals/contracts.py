from dataclasses import dataclass

from ..events.contracts import Key, clock


@dataclass(frozen=True)
class Timeline:
    key: Key
    queued: int
    started: int | None
    ended: int | None
    status: str
    source: tuple[tuple[int, int], ...]
    parent_chain: tuple[str, ...]
    note: str | None

    def __post_init__(self):
        clock(self.queued)
        clock(self.started if self.started is not None else self.queued)
        clock(self.ended if self.ended is not None else self.queued)
        if self.started is not None and self.started < self.queued:
            raise ValueError('early start')
        if self.ended is not None and self.ended < (self.started if self.started is not None else self.queued):
            raise ValueError('early close')
        if self.status == 'done' and (self.started is None or self.ended is None):
            raise ValueError('done span must have a running interval')

    @property
    def wait_ms(self):
        if self.started is not None:
            return self.started - self.queued
        return None

    @property
    def run_ms(self):
        if self.ended is not None and self.started is not None:
            return self.ended - self.started
        return None
