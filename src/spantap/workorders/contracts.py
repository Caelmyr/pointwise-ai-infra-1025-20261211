from dataclasses import dataclass
from hashlib import sha256

from ..events.contracts import identity


@dataclass(frozen=True)
class Order:
    incident: str
    case: str
    archive_checksum: str
    reservation: int
    worker: str
    epoch: int
    phase: str

    def __post_init__(self):
        for value in (self.incident, self.case, self.worker):
            identity(value)
        if len(self.archive_checksum) != 64 or self.reservation < 1 or self.epoch < 1:
            raise ValueError('invalid work order evidence')
        if self.phase not in ('waiting', 'closed'):
            raise ValueError('invalid order phase')

    def reference(self):
        seed = f'{self.incident}\n{self.case}\n{self.archive_checksum}\n{self.reservation}\n{self.worker}\n{self.epoch}'
        return sha256(seed.encode()).hexdigest()
