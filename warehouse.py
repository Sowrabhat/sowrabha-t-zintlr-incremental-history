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