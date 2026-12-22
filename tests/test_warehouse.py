import json
import sqlite3
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from warehouse import initialize, replace_day

class WarehouseTests(unittest.TestCase):

    def test_initialize_preserves_loaded_days(self):

        db = sqlite3.connect(":memory:")

        self.addCleanup(db.close)

        initialize(db)

        db.execute(
            """
            INSERT INTO days
            (day, lines, malformed, invalid)
            VALUES (?, ?, ?, ?)
            """,
            ("2026-03-01", 10, 1, 2),
        )

        db.commit()

        initialize(db)

        rows = db.execute(
            """
            SELECT day, lines, malformed, invalid
            FROM days
            """
        ).fetchall()

        self.assertEqual(
            rows,
            [("2026-03-01", 10, 1, 2)]
        )

    def test_daily_file_validation_and_duplicates(self):

        db = sqlite3.connect(":memory:")

        self.addCleanup(db.close)

        initialize(db)

        event = json.dumps({
            "event_id": "E1",
            "customer_id": " c1 ",
            "op": "insert",
            "changed_at": 0,
            "data": {"plan": " Pro "},
        })

        day = "2026-03-01"

        with TemporaryDirectory() as folder:

            path = Path(folder) / f"changes_{day}.jsonl"

            rows = [
                "  ",
                "{bad",
                "[]",
                "{}",
                event,
                event,
            ]

            path.write_text(
                "\n".join(rows),
                encoding="utf-8"
            )

            with db:
                touched = replace_day(db, day, path)

        self.assertEqual(touched, {"C1"})

        stats = db.execute(
            """
            SELECT lines, malformed, invalid
            FROM days
            WHERE day = ?
            """,
            (day,)
        ).fetchone()

        self.assertEqual(stats, (5, 2, 1))

        saved = db.execute(
            "SELECT event_id, data FROM events"
        ).fetchall()

        self.assertEqual(len(saved), 1)

        self.assertEqual(saved[0][0], "E1")

        self.assertEqual(
            json.loads(saved[0][1]),
            {"plan": "pro"}
        )