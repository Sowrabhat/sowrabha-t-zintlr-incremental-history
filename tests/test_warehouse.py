import json
import sqlite3
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from warehouse import (
    initialize,
    replace_day,
    rebuild_customer,
    load
)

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
    def test_late_update_and_cross_day_duplicate(self):

        db = sqlite3.connect(":memory:")

        self.addCleanup(db.close)

        initialize(db)

        day1 = "2026-03-01"
        day2 = "2026-03-02"

        def add(day, key, op, hour, data):

            when = f"{day1}T{hour}:00:00Z"

            db.execute("""
                INSERT INTO events (
                    day,
                    event_id,
                    customer_id,
                    op,
                    changed_at,
                    data
                )
                VALUES (?, ?, ?, ?, ?, ?)
            """, (
                day,
                key,
                "C1",
                op,
                when,
                json.dumps(data)
            ))

        with db:

            add(day1, "E1", "insert", "09",
                {"plan": "free"})

            add(day1, "E3", "update", "11",
                {"country": "IN"})

            rebuild_customer(db, "C1")

        with db:

            add(day2, "E1", "insert", "09",
                {"plan": "free"})

            add(day2, "E2", "update", "10",
                {"plan": "pro"})

            rebuild_customer(db, "C1")

        rows = db.execute("""
            SELECT version, plan, country
            FROM history
            WHERE customer_id = 'C1'
            ORDER BY version
        """).fetchall()

        self.assertEqual(rows, [
            (1, "free", None),
            (2, "pro", None),
            (3, "pro", "IN"),
        ])

        counts = db.execute("""
            SELECT valid, late, applied
            FROM counts
            WHERE customer_id = 'C1'
        """).fetchone()

        self.assertEqual(counts, (3, 1, 3))

    def test_failed_reload_rolls_back(self):

        db = sqlite3.connect(":memory:")

        self.addCleanup(db.close)

        initialize(db)

        day = "2026-03-01"

        first = json.dumps({
            "event_id": "E1",
            "customer_id": "C1",
            "op": "insert",
            "changed_at": "2026-03-01T09:00:00Z",
            "data": {"plan": "free"},
        })

        second = json.dumps({
            "event_id": "E2",
            "customer_id": "C1",
            "op": "update",
            "changed_at": "2026-03-01T10:00:00Z",
            "data": {"plan": "pro"},
        })

        with TemporaryDirectory() as folder:

            path = Path(folder) / f"changes_{day}.jsonl"

            path.write_text(
                first + "\n",
                encoding="utf-8"
            )

            load(db, [(day, path)])

            self.assertFalse(db.in_transaction)

            before = list(db.iterdump())

            path.write_text(
                first + "\n" + second + "\n",
                encoding="utf-8"
            )

            db.execute("""
                CREATE TEMP TRIGGER fail_second_version
                BEFORE INSERT ON history
                WHEN NEW.version = 2
                BEGIN
                    SELECT RAISE(
                        ABORT, 'simulated failure'
                    );
                END
            """)

            with self.assertRaisesRegex(
                sqlite3.IntegrityError,
                "simulated failure"
            ):
                load(db, [(day, path)])

            self.assertFalse(db.in_transaction)

            self.assertEqual(
                list(db.iterdump()),
                before
            )

            db.execute(
                "DROP TRIGGER fail_second_version"
            )

            load(db, [(day, path)])

            rows = db.execute("""
                SELECT version, plan
                FROM history
                ORDER BY version
            """).fetchall()

            self.assertEqual(
                rows,
                [(1, "free"), (2, "pro")]
            )