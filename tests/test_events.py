import unittest

from events import parse_event, parse_time, replay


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

    def test_clean_only_supplied_fields(self):

        event = parse_event({
            "event_id": " evt1 ",
            "customer_id": " c1 ",
            "op": " UPDATE ",
            "changed_at": 0,
            "data": {
                "name": "  MiRa   Rao ",
                "email": " MIRA@EXAMPLE.COM ",
                "country": " in ",
                "plan": "   ",
                "extra": "ignore me",
            },
        })

        self.assertEqual(event.event_id, "evt1")
        self.assertEqual(event.customer_id, "C1")
        self.assertEqual(event.op, "update")

        self.assertEqual(event.data, {
            "name": "MiRa Rao",
            "email": "mira@example.com",
            "country": "IN",
            "plan": None,
        })

class HistoryTests(unittest.TestCase):

    def build_history(self, *changes):

        events = []

        for i, (op, data) in enumerate(changes):

            events.append(parse_event({
                "event_id": f"evt{i}",
                "customer_id": "C1",
                "op": op,
                "changed_at": i * 1000,
                "data": data,
            }))

        return replay(events)

    def test_partial_update_and_null(self):

        rows, applied = self.build_history(
            ("insert", {
                "name": "Mira",
                "country": "in",
                "plan": "Free"
            }),
            ("update", {
                "country": None,
                "plan": "Pro"
            }),
            ("insert", {
                "name": "Mira"
            }),
        )

        self.assertEqual((len(rows), applied), (3, 3))

        self.assertEqual(rows[0]["country"], "IN")

        self.assertEqual(rows[1]["name"], "Mira")

        self.assertIsNone(rows[1]["country"])

        self.assertEqual(rows[1]["plan"], "pro")

        self.assertIsNone(rows[2]["plan"])

        self.assertEqual(
            rows[0]["valid_to"],
            parse_time(1000)
        )

        self.assertEqual(
            rows[1]["valid_from"],
            parse_time(1000)
        )

        self.assertEqual(
            rows[1]["valid_to"],
            rows[2]["valid_from"]
        )

        self.assertIsNone(rows[2]["valid_to"])

    def test_no_change_after_cleaning(self):

        rows, applied = self.build_history(
            ("insert", {"plan": "pro"}),
            ("update", {"plan": " PRO "}),
            ("update", {}),
        )

        self.assertEqual(len(rows), 1)

        self.assertEqual(applied, 1)

        self.assertEqual(rows[0]["plan"], "pro")

        self.assertEqual(
            rows[0]["valid_from"],
            parse_time(0)
        )

        self.assertIsNone(rows[0]["valid_to"])

    def test_delete_reinsert_and_upsert(self):

        rows, applied = self.build_history(
            ("delete", {}),
            ("insert", {"name": "Mira", "plan": "Pro"}),
            ("delete", {"plan": "ignored"}),
            ("delete", {}),
            ("insert", {"name": "Mira", "plan": "Pro"}),
            ("delete", {}),
            ("update", {"plan": "Free"}),
        )

        self.assertEqual(len(rows), 3)
        self.assertEqual(applied, 5)

        first, second, current = rows

        self.assertEqual(
            first["valid_from"], parse_time(1000)
        )

        self.assertEqual(
            first["valid_to"], parse_time(2000)
        )

        self.assertEqual(first["plan"], "pro")

        self.assertEqual(
            second["valid_from"], parse_time(4000)
        )

        self.assertEqual(
            second["valid_to"], parse_time(5000)
        )

        self.assertEqual(second["name"], "Mira")

        self.assertEqual(
            current["valid_from"], parse_time(6000)
        )

        self.assertIsNone(current["valid_to"])
        self.assertIsNone(current["name"])
        self.assertEqual(current["plan"], "free")
                