from dataclasses import dataclass
from enum import Enum
import re

_ID = re.compile(r'[a-zA-Z0-9][a-zA-Z0-9_.-]{0,47}\Z')


def identity(value):
    if not isinstance(value, str) or not _ID.fullmatch(value):
        raise ValueError('invalid event identifier')
    return value


def clock(value):
    if type(value) is not int or not 0 <= value < 2**53:
        raise ValueError('invalid event time')
    return value


class Opcode(Enum):
    QUEUED = 'queued'
    STARTED = 'started'
    DONE = 'done'
    DROPPED = 'dropped'


@dataclass(frozen=True, order=True)
class Key:
    batch: str
    worker: str
    span: str
    epoch: int

    def __post_init__(self):
        for value in (self.batch, self.worker, self.span):
            identity(value)
        if type(self.epoch) is not int or not 1 <= self.epoch <= 2**31 - 1:
            raise ValueError('invalid worker epoch')


@dataclass(frozen=True)
class Event:
    key: Key
    opcode: Opcode
    when: int
    begin: int
    end: int
    parent: str | None = None
    note: str | None = None

    def __post_init__(self):
        clock(self.when)
        if not 0 <= self.begin < self.end:
            raise ValueError('invalid event extent')
        if self.parent is not None:
            identity(self.parent)
            if self.parent == self.key.span:
                raise ValueError('event parent refers to itself')
        if self.note is not None and (not isinstance(self.note, str) or len(self.note.encode()) > 256):
            raise ValueError('event note exceeds size or has invalid type')
