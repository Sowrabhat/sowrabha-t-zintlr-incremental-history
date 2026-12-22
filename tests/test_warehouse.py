import sqlite3
import unittest

from warehouse import initialize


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