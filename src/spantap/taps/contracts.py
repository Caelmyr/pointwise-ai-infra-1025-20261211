from dataclasses import dataclass

from ..events.contracts import clock, identity


@dataclass(frozen=True)
class Scope:
    incident: str
    worker: str
    epoch: int
    low: int
    high: int
    channel: str

    def __post_init__(self):
        identity(self.incident)
        identity(self.worker)
        clock(self.low)
        clock(self.high)
        if type(self.epoch) is not int or not 1 <= self.epoch < 2**31 or self.high <= self.low:
            raise ValueError('invalid tap scope')
        if self.channel not in ('eviction', 'elapsed'):
            raise ValueError('unsupported tap channel')


@dataclass(frozen=True)
class Observation:
    worker: str
    epoch: int
    timestamp: int
    value: str | int

    def __post_init__(self):
        identity(self.worker)
        clock(self.timestamp)
        if type(self.epoch) is not int or self.epoch < 1 or type(self.value) not in (int, str):
            raise ValueError('invalid observation')
