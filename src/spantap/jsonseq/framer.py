import json

from .contracts import DecodeFault, LF, ObjectRange, RS


def unique_members(pairs):
    value = {}
    for key, member in pairs:
        if key in value:
            raise ValueError('duplicate_key')
        value[key] = member
    return value


def invalid_constant(text):
    raise ValueError('nonfinite_number')


class ObjectFramer:
    def __init__(self, limit, nesting):
        if not 8 <= limit <= 2**20 or not 1 <= nesting <= 80:
            raise ValueError('invalid framing bounds')
        self.limit = limit
        self.nesting = nesting
        self.offset = 0
        self.begin = None
        self.skip_begin = None
        self.data = bytearray()
        self.string = False
        self.backslash = False
        self.level = 0
        self.opened = False
        self.fault = None
        self.watermark = 0

    def write(self, chunk):
        for byte in chunk:
            position = self.offset
            self.offset += 1
            if byte == RS:
                if self.begin is not None:
                    yield DecodeFault(self.begin, position, self.fault or 'missing_lf')
                elif self.skip_begin is not None:
                    yield DecodeFault(self.skip_begin, position, 'outside_object')
                self._start(position)
            elif self.begin is None:
                if byte not in b' \r\n\t' and self.skip_begin is None:
                    self.skip_begin = position
            elif byte == LF and (self.fault or (self.opened and self.level == 0 and not self.string)):
                yield self._close()
            else:
                self._read(byte)

    def _start(self, origin):
        self.begin = origin
        self.skip_begin = None
        self.data.clear()
        self.string = self.backslash = self.opened = False
        self.level = 0
        self.fault = None

    def _read(self, byte):
        if self.fault:
            return
        if len(self.data) >= self.limit:
            self.fault = 'object_limit'
            self.data.clear()
            return
        self.data.append(byte)
        self.watermark = max(self.watermark, len(self.data))
        if self.string:
            if self.backslash:
                self.backslash = False
            elif byte == 92:
                self.backslash = True
            elif byte == 34:
                self.string = False
            elif byte < 32:
                self.fault = 'control_in_string'
        elif byte == 34:
            self.string = True
        elif byte in b'{[':
            self.opened = True
            self.level += 1
            if self.level > self.nesting:
                self.fault = 'nesting_limit'
        elif byte in b'}]':
            self.level -= 1
            if self.level < 0:
                self.fault = 'unbalanced'
        elif not self.opened and byte not in b' \r\n\t':
            self.fault = 'expected_object'

    def _close(self):
        first = self.begin
        bad = self.fault
        try:
            if bad:
                return DecodeFault(first, self.offset, bad)
            fields = json.loads(self.data.decode(), object_pairs_hook=unique_members, parse_constant=invalid_constant)
            if not isinstance(fields, dict):
                return DecodeFault(first, self.offset, 'expected_object')
            return ObjectRange(first, self.offset, fields)
        except UnicodeDecodeError:
            return DecodeFault(first, self.offset, 'bad_utf8')
        except json.JSONDecodeError:
            return DecodeFault(first, self.offset, 'malformed_json')
        except ValueError as exc:
            return DecodeFault(first, self.offset, str(exc))
        finally:
            self.begin = None
            self.data.clear()

    def finish(self):
        if self.begin is not None:
            result = DecodeFault(self.begin, self.offset, self.fault or 'truncated')
            self.begin = None
            self.data.clear()
            return result
        if self.skip_begin is not None:
            result = DecodeFault(self.skip_begin, self.offset, 'outside_object')
            self.skip_begin = None
            return result
        return None
