import csv
import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import warehouse
from loader import run

ROOT = Path(__file__).resolve().parents[1]
OUTPUTS = ("current.csv", "history.csv", "summary.json")
DAY1, DAY2, DAY3 = ("2026-03-01", "2026-03-02", "2026-03-03")


def event(key, when, customer="c1", op="update", **values):
    return dict(event_id=key, customer_id=customer, op=op, changed_at=when, data=values)


def snapshot(state):
    return [(state / name).read_bytes() for name in OUTPUTS]


class LoaderTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.data = self.root / "data"
        self.data.mkdir()
        self.state = self.root / "state"

    def write(self, day, *rows):
        path = self.data / f"changes_{day}.jsonl"
        path.write_text("".join((r if isinstance(r, str) else json.dumps(r)) + "\n" for r in rows),
                        encoding="utf-8")

    def rows(self, name):
        with (self.state / name).open(encoding="utf-8", newline="") as stream:
            return list(csv.DictReader(stream))

    def test_late_patch_propagates_through_later_events(self):
        self.write(DAY1, event("1", DAY1 + "T12:00:00Z", name="A", tier="Basic"),
                   event("3", DAY1 + "T14:00:00Z", plan="pro"))
        self.write(DAY3, event("2", DAY1 + "T13:00:00Z", tier="Gold"))
        run(self.data, self.state, DAY1)
        stats = run(self.data, self.state, DAY3)
        self.assertEqual(stats["late_events"], 1)
        rows = self.rows("history.csv")
        self.assertEqual([r["tier"] for r in rows], ["basic", "gold", "gold"])
        self.assertEqual(rows[0]["valid_to"], rows[1]["valid_from"])
        self.assertEqual(self.rows("current.csv")[0]["updated_at"], DAY1 + "T14:00:00Z")

    def test_tied_seconds_preserve_zero_duration(self):
        self.write(DAY2, event("z", DAY1 + "T23:00:00Z", plan="z"),
                   event("a", DAY2 + "T04:30:00+05:30", plan="a"))
        stats = run(self.data, self.state)
        self.assertEqual(stats["late_events"], 2)
        a, z = self.rows("history.csv")
        self.assertEqual((a["plan"], a["valid_from"], a["is_current"]), ("a", a["valid_to"], "false"))
        self.assertEqual((z["plan"], z["version"], z["is_current"]), ("z", "2", "true"))

    def test_replacement_retracts_rows_and_preserves_shared_event(self):
        shared = event("a", DAY1 + "T12:00:00Z", plan="pro")
        self.write(DAY1, shared, shared, event("b", 0, "obsolete", name="Bob"), "{")
        self.write(DAY2, shared)
        stats = run(self.data, self.state)
        self.assertEqual((stats["duplicate_events"], stats["malformed_lines"]), (2, 1))
        self.write(DAY1, event("c", DAY1 + "T10:00:00Z", "new", name="New"))
        self.assertEqual(run(self.data, self.state), stats)  # no implicit reload
        stats = run(self.data, self.state, DAY1)
        self.assertEqual((stats["late_events"], stats["lines_read"], stats["duplicate_events"]),
                         (1, 2, 0))
        self.assertEqual([r["customer_id"] for r in self.rows("current.csv")], ["C1", "NEW"])
        self.assert_matches_clean_run()
        self.write(DAY2)
        self.assertEqual(run(self.data, self.state, DAY2)["history_rows"], 1)
        self.assert_matches_clean_run()

    def assert_matches_clean_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            run(self.data, Path(tmp))
            self.assertEqual(snapshot(self.state), snapshot(Path(tmp)))

    def test_bad_lines_and_deletes(self):
        delete = event("gone", 2000, op="delete")
        self.write(DAY1, "   ", "broken", "[]", "null", {}, dict(delete, data=[]),
                   dict(delete, customer_id=" "), dict(delete, changed_at=True),
                   dict(delete, op="restore"), dict(delete, event_id=""),
                   dict(delete, data=None), event("first", 0), event("skip", 1000, "c2", "delete"))
        self.write("2026-02-31", delete)
        stats = run(self.data, self.state)
        self.assertEqual(stats, dict(days_loaded=[DAY1], lines_read=12, malformed_lines=3,
            invalid_events=6, duplicate_events=0, valid_events=3, late_events=3,
            events_applied=2, events_no_change=1, customers_live=0, customers_deleted=1, history_rows=1))
        self.assertEqual(self.rows("current.csv"), [])

    def test_one_day_per_run_equals_all_at_once(self):
        data = ROOT / "data"
        for file in sorted(data.glob("changes_*.jsonl"), reverse=True):
            run(data, self.state, file.stem[8:])
        expected = self.root / "all"
        run(data, expected)
        self.assertEqual(snapshot(self.state), snapshot(expected))
        run(data, self.state, "2026-03-07")
        self.assertEqual(snapshot(self.state), snapshot(expected))

    def test_rollback_and_export_recovery(self):
        self.write(DAY1, event("a", 0, name="A"))
        run(self.data, self.state)
        before = snapshot(self.state)
        self.write(DAY1, event("b", 0, name="B"))
        with patch.object(warehouse, "rebuild_customer", side_effect=sqlite3.OperationalError):
            with self.assertRaises(sqlite3.OperationalError):
                run(self.data, self.state, DAY1)
        (self.state / "current.csv").unlink()
        run(self.data, self.state)
        self.assertEqual(snapshot(self.state), before)

    def test_missing_day_fails_cli(self):
        result = subprocess.run([sys.executable, str(ROOT / "loader.py"), "--data", str(self.data),
                                 "--state", str(self.state), "--day", DAY1], capture_output=True)
        self.assertNotEqual(result.returncode, 0)

    def test_strict_json_and_blank_unicode_lines(self):
        self.write(DAY1, "\u2003", '{"data":{"name":NaN}}', 'Infinity', event("a", 0))
        stats = run(self.data, self.state)
        self.assertEqual((stats["lines_read"], stats["malformed_lines"], stats["invalid_events"]),
                         (3, 2, 0))
