import unittest

from events import parse_event, parse_time


class EventTests(unittest.TestCase):
    def test_offsets_and_epoch_milliseconds(self):
        for stamp in ["2026-03-04T10:22:31Z", "2026-03-04T15:52:31+05:30",
                      "2026-03-04T05:22:31-05:00", 1772619751000]:
            with self.subTest(stamp=stamp):
                self.assertEqual(parse_time(stamp), "2026-03-04T10:22:31Z")
        self.assertEqual(parse_time(0), "1970-01-01T00:00:00Z")
        self.assertEqual(parse_time(-1000), "1969-12-31T23:59:59Z")

    def test_bad_timestamps(self):
        for stamp in [None, True, 1.0, "123", 1001, "2026-03-04", "2026-02-30T00:00:00Z",
                      "2026-03-04T11:10:00", "2026-03-04T12:00:00+01:60"]:
            with self.subTest(stamp=stamp), self.assertRaises(ValueError):
                parse_time(stamp)

    def test_clean_only_supplied_fields(self):
        obj = dict(event_id=" a ", customer_id=" c1 ", op=" UPDATE ", changed_at=0,
                   data=dict(name="  MiRa   R ", country="in ", email=" X@Y ", plan="  ", extra=1))
        event = parse_event(obj)
        self.assertEqual(event[:3], ("a", "C1", "update"))
        self.assertEqual(event.data, dict(name="MiRa R", country="IN", email="x@y", plan=None))


class HistoryTests(unittest.TestCase):
    def replay(self, *changes):
        from events import replay
        return replay(parse_event(dict(event_id=str(i), customer_id="c", changed_at=i * 1000,
                                      op=op, data=data)) for i, (op, data) in enumerate(changes))

    def test_patch_clear_and_replace(self):
        rows, applied = self.replay(
            ("insert", dict(name="A", country="us", tier="Gold", plan="free")),
            ("update", dict(country=None, plan="  ")),
            ("insert", dict(name="A")),
        )
        self.assertEqual(applied, 3)
        self.assertEqual([r["tier"] for r in rows], ["gold", "gold", None])
        self.assertEqual([r["name"] for r in rows], ["A"] * 3)
        self.assertIsNone(rows[1]["country"])
        self.assertIsNone(rows[1]["plan"])

    def test_no_op_after_cleaning(self):
        rows, applied = self.replay(("insert", dict(plan="pro")),
                                    ("update", dict(plan=" PRO ", extra=1)), ("update", {}))
        self.assertEqual((len(rows), applied), (1, 1))
        self.assertEqual(rows[0]["valid_from"], parse_time(0))
        self.assertIsNone(rows[0]["valid_to"])

    def test_delete_reinsert_and_upsert(self):
        rows, applied = self.replay(
            ("delete", None), ("update", dict(name="A")), ("delete", dict(plan="bad")),
            ("delete", {}), ("insert", dict(name="A")), ("delete", {}), ("update", {}),
        )
        self.assertEqual((len(rows), applied), (3, 5))
        self.assertEqual([r["valid_to"] for r in rows], [parse_time(2000), parse_time(5000), None])
        self.assertIsNone(rows[-1]["name"])
