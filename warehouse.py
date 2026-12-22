import json

from events import parse_event

def initialize(db):
    """Create warehouse tables without clearing existing data."""

    db.executescript("""

        CREATE TABLE IF NOT EXISTS days (
            day TEXT PRIMARY KEY NOT NULL,
            lines INTEGER NOT NULL,
            malformed INTEGER NOT NULL,
            invalid INTEGER NOT NULL
        );

        CREATE TABLE IF NOT EXISTS events (
            day TEXT NOT NULL,
            event_id TEXT NOT NULL,
            customer_id TEXT NOT NULL,
            op TEXT NOT NULL,
            changed_at TEXT NOT NULL,
            data TEXT NOT NULL,
            PRIMARY KEY (day, event_id)
        );

        CREATE INDEX IF NOT EXISTS by_customer
            ON events(customer_id, event_id);

        CREATE TABLE IF NOT EXISTS history (
            customer_id TEXT NOT NULL,
            version INTEGER NOT NULL,
            name TEXT,
            email TEXT,
            country TEXT,
            plan TEXT,
            tier TEXT,
            valid_from TEXT NOT NULL,
            valid_to TEXT,
            PRIMARY KEY (customer_id, version)
        );

        CREATE TABLE IF NOT EXISTS counts (
            customer_id TEXT PRIMARY KEY NOT NULL,
            valid INTEGER NOT NULL,
            late INTEGER NOT NULL,
            applied INTEGER NOT NULL
        );

    """)

def reject_constant(value):
    raise ValueError(f"Invalid JSON number: {value}")


def replace_day(db, day, path):
    """Replace one delivery inside the caller's transaction."""

    old = db.execute(
        "SELECT DISTINCT customer_id FROM events WHERE day = ?",
        (day,)
    )

    touched = {row[0] for row in old}

    db.execute(
        "DELETE FROM events WHERE day = ?",
        (day,)
    )

    lines = malformed = invalid = 0

    with path.open("rb") as source:

        for raw in source:

            try:
                text = raw.decode("utf-8")

                if not text.strip():
                    continue

                obj = json.loads(
                    text,
                    parse_constant=reject_constant
                )

            except (ValueError, RecursionError):
                obj = None

            lines += 1

            if not isinstance(obj, dict):
                malformed += 1
                continue

            try:
                event = parse_event(obj)

            except (ValueError, OverflowError):
                invalid += 1
                continue

            touched.add(event.customer_id)

            db.execute("""
                INSERT INTO events
                    (day, event_id, customer_id,
                     op, changed_at, data)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(day, event_id) DO NOTHING
            """, (
                day,
                event.event_id,
                event.customer_id,
                event.op,
                event.changed_at,
                json.dumps(event.data)
            ))

    db.execute("""
        INSERT OR REPLACE INTO days
            (day, lines, malformed, invalid)
        VALUES (?, ?, ?, ?)
    """, (day, lines, malformed, invalid))

    return touched