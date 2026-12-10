from dataclasses import dataclass
from typing import Any

RS = 30
LF = 10


@dataclass(frozen=True)
class ObjectRange:
    begin: int
    end: int
    fields: dict[str, Any]

    def __post_init__(self):
        if not 0 <= self.begin < self.end:
            raise ValueError('invalid raw object coordinates')


@dataclass(frozen=True)
class DecodeFault:
    begin: int
    end: int
    reason: str

    def __post_init__(self):
        if self.begin < 0 or self.end < self.begin or not self.reason:
            raise ValueError('invalid raw fault coordinates')
