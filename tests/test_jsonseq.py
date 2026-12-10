from unittest import TestCase

from spantap.jsonseq.framer import ObjectFramer
from spantap.jsonseq.service import directory, encode, slices


class TestJsonSeq(TestCase):
    def test_pretty_quoted_and_multibyte_cross_cut(self):
        data = {'nested': ['会话 🌊', {'b': 'quotes "\n\t\\'}], 'at': 3}
        raw = encode(data, pretty=True)
        for boundary in range(len(raw)):
            with self.subTest(boundary=boundary):
                [event] = slices([raw[:boundary], raw[boundary:]])
                self.assertEqual(event.fields, data)
                self.assertEqual(event.begin, 0)
                self.assertEqual(event.end, len(raw))

    def test_new_start_recovers_missing_previous_terminator(self):
        first = b'\x1e{"at":3}'
        second = encode({'ok': True})
        wrong, new = slices([first[:3], first[3:] + second])
        self.assertEqual(wrong.reason, 'missing_lf')
        self.assertEqual(wrong.begin, 0)
        self.assertEqual(wrong.end, len(first))
        self.assertEqual(new.fields, {'ok': True})
        self.assertEqual(new.end, len(first + second))

    def test_nested_duplicate_field_is_detected(self):
        raw = b'\x1e{"extra":{"a":4,"a":3}}\n'
        [bad] = slices([raw])
        self.assertEqual(bad.reason, 'duplicate_key')
        self.assertEqual(bad.end, len(raw))
        good = encode({'extra': {'a': 3}})
        found = list(slices([raw + good]))
        self.assertEqual(found[1].fields, {'extra': {'a': 3}})

    def test_limit_releases_overlong_object_and_resumes(self):
        stream = ObjectFramer(limit=16, nesting=5)
        prefix = b'\x1e{"x":"' + b'y' * 100
        self.assertEqual(list(stream.write(prefix[:9])), [])
        self.assertEqual(list(stream.write(prefix[9:])), [])
        self.assertEqual(stream.watermark, 16)
        stopped, recovered = stream.write(b'"}\n' + encode({'ok': 1}))
        self.assertEqual(stopped.reason, 'object_limit')
        self.assertEqual(stopped.end, len(prefix) + 3)
        self.assertEqual(recovered.begin, stopped.end)
        self.assertIsNone(stream.finish())

    def test_incomplete_tail_and_orphan_text_get_ranges(self):
        first = encode({'at': 1})
        trailing = b'\x1e{"no":'
        report = list(slices([b'bad', first, trailing]))
        self.assertEqual(report[0].reason, 'outside_object')
        self.assertEqual(report[0].end, 3)
        self.assertEqual(report[1].begin, 3)
        self.assertEqual(report[2].reason, 'truncated')
        self.assertEqual(report[2].end, 3 + len(first + trailing))

    def test_bounds_filter_returns_intersecting_objects(self):
        one = encode({'slot': 1})
        two = encode({'slot': 2})
        three = encode({'slot': 3})
        result = directory([one + two + three], (len(one) - 1, len(one + two)))
        self.assertEqual([part['fields']['slot'] for part in result], [1, 2])
        self.assertEqual(result[1]['begin'], len(one))
        self.assertEqual(result[1]['end'], len(one + two))
