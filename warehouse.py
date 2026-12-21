"""SQLite state. Each delivery owns a copy of every distinct event it contains."""

import json

from events import Event, FIELDS, parse_event, replay


def initialize(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS days (
            day TEXT PRIMARY KEY, lines INTEGER, malformed INTEGER, invalid INTEGER
        );
        CREATE TABLE IF NOT EXISTS events (
            day TEXT, event_id TEXT, customer_id TEXT, op TEXT, changed_at TEXT, data TEXT,
            PRIMARY KEY (day, event_id)
        );
        CREATE INDEX IF NOT EXISTS by_customer ON events(customer_id, event_id);
        CREATE TABLE IF NOT EXISTS history (
            customer_id TEXT, version INTEGER,
            name TEXT, email TEXT, country TEXT, plan TEXT, tier TEXT,
            valid_from TEXT, valid_to TEXT, PRIMARY KEY (customer_id, version)
        );
        CREATE TABLE IF NOT EXISTS counts (
            customer_id TEXT PRIMARY KEY, valid INTEGER, late INTEGER, applied INTEGER
        );
    """)


def reject_constant(token):
    # Python's decoder otherwise accepts NaN and Infinity, outside JSON.
    raise ValueError(f"Invalid JSON token: {token}")


def replace_day(db, day, path):
    """Remove old contributions, then return the union of old and new customers."""
    old = db.execute("SELECT DISTINCT customer_id FROM events WHERE day = ?", (day,))
    touched = {row[0] for row in old}
    db.execute("DELETE FROM events WHERE day = ?", (day,))
    lines = malformed = invalid = 0
    with path.open("rb") as source:
        for raw in source:
            try:
                text = raw.decode("utf-8")
            except UnicodeDecodeError:
                lines += 1
                malformed += 1
                continue
            if not text.strip():
                continue
            lines += 1
            try:
                obj = json.loads(text, parse_constant=reject_constant)
            except (ValueError, RecursionError):
                malformed += 1
                continue
            if not isinstance(obj, dict):
                malformed += 1
                continue
            try:
                event = parse_event(obj)
            except (ValueError, OverflowError):
                invalid += 1
                continue

            touched.add(event.customer_id)
            db.execute("INSERT OR IGNORE INTO events VALUES (?, ?, ?, ?, ?, ?)",
                       (day, event.event_id, event.customer_id, event.op,
                        event.changed_at, json.dumps(event.data)))

    db.execute("INSERT OR REPLACE INTO days VALUES (?, ?, ?, ?)", (day, lines, malformed, invalid))
    return touched


def rebuild_customer(db, customer):
    # The CRM guarantees copies of the same ID are identical.
    rows = db.execute("""
        SELECT event_id, op, changed_at, data, min(day)
        FROM events WHERE customer_id = ?
        GROUP BY event_id, op, changed_at, data
        ORDER BY changed_at, event_id
    """, (customer,))
    events = []
    late = 0
    for event_id, op, when, data, earliest in rows:
        events.append(Event(event_id, customer, op, when, json.loads(data)))
        late += when[:10] < earliest

    db.execute("DELETE FROM history WHERE customer_id = ?", (customer,))
    db.execute("DELETE FROM counts WHERE customer_id = ?", (customer,))
    if not events:
        return
    versions, applied = replay(events)
    db.execute("INSERT INTO counts VALUES (?, ?, ?, ?)", (customer, len(events), late, applied))
    for number, row in enumerate(versions, 1):
        values = [row[k] for k in FIELDS]
        db.execute("INSERT INTO history VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                   (customer, number, *values, row["valid_from"], row["valid_to"]))


def load(db, paths):
    """Replace all selected days and their affected histories in one transaction."""
    with db:
        db.execute("BEGIN IMMEDIATE")
        touched = set()
        for day, path in paths:
            touched.update(replace_day(db, day, path))
        for customer in sorted(touched):
            rebuild_customer(db, customer)


def summary(db):
    days = [r[0] for r in db.execute("SELECT day FROM days ORDER BY day")]
    lines, malformed, invalid = db.execute("""
        SELECT coalesce(sum(lines), 0), coalesce(sum(malformed), 0), coalesce(sum(invalid), 0)
        FROM days
    """).fetchone()
    valid, late, applied = db.execute("""
        SELECT coalesce(sum(valid), 0), coalesce(sum(late), 0), coalesce(sum(applied), 0)
        FROM counts
    """).fetchone()
    versions, customers, live = db.execute("""
        SELECT count(*), count(DISTINCT customer_id), count(*) - count(valid_to) FROM history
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
