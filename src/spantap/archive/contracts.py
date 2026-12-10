from dataclasses import dataclass
from hashlib import blake2b
import json

from ..events.contracts import identity


def render_json(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode()


def tag(data):
    return blake2b(data, digest_size=32).hexdigest()


@dataclass(frozen=True)
class Case:
    name: str
    checksum: str
    data: bytes

    @classmethod
    def freeze(cls, name, snapshot):
        payload = render_json({'name': identity(name), 'trace': snapshot})
        return cls(name, tag(payload), payload)

    def verified(self):
        if tag(self.data) != self.checksum:
            raise ValueError('trace case checksum mismatch')
        value = json.loads(self.data)
        if value['name'] != self.name:
            raise ValueError('trace case has wrong identity')
        return {'checksum': self.checksum, **value}
