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
    transfer: str | None = None
    migration_leg: str | None = None
    migration_status: str | None = None

    def __post_init__(self):
        for value in (self.incident, self.case, self.worker):
            identity(value)
        if len(self.archive_checksum) != 64 or self.reservation < 1 or self.epoch < 1:
            raise ValueError('invalid work order evidence')
        if self.phase not in ('waiting', 'closed'):
            raise ValueError('invalid order phase')
        if self.transfer is not None:
            identity(self.transfer)
        if self.migration_leg is not None and self.migration_leg not in ('origin', 'target'):
            raise ValueError('invalid migration leg binding')
        if (self.transfer is None) != (self.migration_leg is None):
            raise ValueError('migration binding requires a transfer token and a leg')
        if self.migration_leg is not None and self.migration_status not in ('verified', 'unverified'):
            raise ValueError('invalid migration proof status')

    def reference(self):
        seed = f'{self.incident}\n{self.case}\n{self.archive_checksum}\n{self.reservation}\n{self.worker}\n{self.epoch}'
        return sha256(seed.encode()).hexdigest()


def return_reference(order_reference, observation):
    seed = '\n'.join((order_reference, observation.worker, str(observation.epoch),
                      str(observation.timestamp), str(observation.value)))
    return sha256(seed.encode()).hexdigest()
