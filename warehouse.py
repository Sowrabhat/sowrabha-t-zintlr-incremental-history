import json

from events import Event, FIELDS, parse_event, replay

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

def rebuild_customer(db, customer):
    """Rebuild one customer's versions from unique events."""

    rows = db.execute("""
        WITH first_seen AS (
            SELECT event_id, MIN(day) AS day
            FROM events
            WHERE customer_id = ?
            GROUP BY event_id
        )

        SELECT event_id, op, changed_at, data, day
        FROM events
        JOIN first_seen USING (day, event_id)
        ORDER BY changed_at, event_id

    """, (customer,))

    events = []
    late = 0

    for key, op, when, data, day in rows:

        events.append(
            Event(
                key,
                customer,
                op,
                when,
                json.loads(data)
            )
        )

        if when[:10] < day:
            late += 1

    db.execute(
        "DELETE FROM history WHERE customer_id = ?",
        (customer,)
    )

    db.execute(
        "DELETE FROM counts WHERE customer_id = ?",
        (customer,)
    )

    if not events:
        return

    versions, applied = replay(events)

    db.execute("""
        INSERT INTO counts (
            customer_id, valid, late, applied
        )
        VALUES (?, ?, ?, ?)
    """, (customer, len(events), late, applied))

    for number, row in enumerate(versions, start=1):

        values = [row[field] for field in FIELDS]

        db.execute("""
            INSERT INTO history (
                customer_id,
                version,
                name,
                email,
                country,
                plan,
                tier,
                valid_from,
                valid_to
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            customer,
            number,
            *values,
            row["valid_from"],
            row["valid_to"]
        ))

def load(db, paths):
    """Replace deliveries and rebuild affected customers
    in one transaction."""

    with db:

        db.execute("BEGIN IMMEDIATE")

        touched = set()

        for day, path in paths:

            touched.update(
                replace_day(db, day, path)
            )

        for customer in sorted(touched):

            rebuild_customer(db, customer)

def summary(db):
    """Return cumulative statistics for all loaded deliveries."""

    days = [
        row[0] for row in db.execute(
            "SELECT day FROM days ORDER BY day"
        )
    ]

    lines, malformed, invalid = db.execute("""
        SELECT
            COALESCE(SUM(lines), 0),
            COALESCE(SUM(malformed), 0),
            COALESCE(SUM(invalid), 0)
        FROM days
    """).fetchone()

    valid, late, applied = db.execute("""
        SELECT
            COALESCE(SUM(valid), 0),
            COALESCE(SUM(late), 0),
            COALESCE(SUM(applied), 0)
        FROM counts
    """).fetchone()

    versions, customers, live = db.execute("""
        SELECT
            COUNT(*),
            COUNT(DISTINCT customer_id),
            COUNT(CASE WHEN valid_to IS NULL THEN 1 END)
        FROM history
    """).fetchone()

    return {
        "days_loaded": days,
        "lines_read": lines,
        "malformed_lines": malformed,
        "invalid_events": invalid,
        "duplicate_events": lines - malformed - invalid - valid,
        "valid_events": valid,
        "late_events": late,
        "events_applied": applied,
        "events_no_change": valid - applied,
        "customers_live": live,
        "customers_deleted": customers - live,
        "history_rows": versions,
    }