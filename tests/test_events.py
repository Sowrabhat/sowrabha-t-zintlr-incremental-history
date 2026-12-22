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
    def test_bad_timestamps(self):

        invalid_timestamps = [
            None,
            True,
            1.0,
            "123",
            1001,
            "2026-03-04",
            "2026-02-30T00:00:00Z",
            "2026-03-04T11:10:00",
            "2026-03-04T12:00:00+01:60",
        ]

        for stamp in invalid_timestamps:
            with self.subTest(stamp=stamp):
                with self.assertRaises(ValueError):
                    parse_time(stamp)
                