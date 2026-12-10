from dataclasses import asdict
import json

from .contracts import RS
from .framer import ObjectFramer


def slices(chunks, byte_limit=16384, nesting=24):
    framer = ObjectFramer(byte_limit, nesting)
    for data in chunks:
        yield from framer.write(data)
    tail = framer.finish()
    if tail is not None:
        yield tail


def encode(value, *, pretty=False):
    if type(value) is not dict:
        raise ValueError('wire requires a JSON object')
    body = json.dumps(value, indent=2 if pretty else None, allow_nan=False, ensure_ascii=False).encode('utf-8')
    return bytes((RS,)) + body + b'\n'


def directory(chunks, window=None):
    result = []
    for element in slices(chunks):
        if window is not None and (element.begin >= window[1] or element.end <= window[0]):
            continue
        result.append(asdict(element))
    return result
