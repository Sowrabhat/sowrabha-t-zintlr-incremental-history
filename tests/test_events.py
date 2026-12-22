import unittest

from events import parse_time


class EventTests(unittest.TestCase):

    def test_offsets_and_epoch_milliseconds(self):

        timestamps = [
            "2026-03-04T10:22:31Z",
            "2026-03-04T15:52:31+05:30",
            "2026-03-04T05:22:31-05:00",
            1772619751000,
        ]

        for stamp in timestamps:
            with self.subTest(stamp=stamp):
                self.assertEqual(
                    parse_time(stamp),
                    "2026-03-04T10:22:31Z"
                )