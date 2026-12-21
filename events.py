"""Validate CRM events and convert their values to one canonical representation."""

import re
from datetime import datetime, timedelta, timezone
from typing import NamedTuple

FIELDS = ("name", "email", "country", "plan", "tier")
UTC = timezone.utc
EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
TIMESTAMP = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}"
    r"(Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])"
)


class Event(NamedTuple):
    event_id: str
    customer_id: str
    op: str
    changed_at: str
    data: dict


def parse_time(value):
    """Return UTC text whose lexical order is also chronological order."""
    if type(value) is int and value % 1000 == 0:
        instant = EPOCH + timedelta(seconds=value // 1000)
    elif isinstance(value, str) and TIMESTAMP.fullmatch(value):
        instant = datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(UTC)
    else:
        raise ValueError("Expected an offset timestamp or whole-second epoch milliseconds")
    return instant.isoformat().replace("+00:00", "Z")


def clean(field, value):
    if value is None:
        return None
    text = " ".join(str(value).split())
    if not text:
        return None
    if field == "country":
        return text.upper()
    return text if field == "name" else text.lower()


def required_text(obj, key):
    value = obj.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Invalid {key}")
    return value.strip()


def parse_event(obj):
    event_id = required_text(obj, "event_id")
    customer = required_text(obj, "customer_id").upper()
    op = required_text(obj, "op").lower()
    data = obj.get("data")
    if data is None:
        data = {}
    if op not in ("insert", "update", "delete") or not isinstance(data, dict):
        raise ValueError("Invalid operation or data")
    when = parse_time(obj.get("changed_at"))
    # Store only supplied keys. An explicit null clears an existing value.
    patch = {k: clean(k, data[k]) for k in FIELDS if k in data} if op != "delete" else {}
    return Event(event_id, customer, op, when, patch)


def replay(events):
    """Build one customer's versions from unique events in (UTC, event_id) order."""
    versions = []
    live = None
    applied = 0
    for event in events:
        if event.op == "delete":
            if live is None:
                continue
            row = None
        else:
            # Inserts start from all nulls. Updates inherit only from a live row.
            base = live if event.op == "update" and live is not None else {}
            row = {k: event.data.get(k, base.get(k)) for k in FIELDS}
            if row == live:
                continue

        if live is not None:
            versions[-1]["valid_to"] = event.changed_at
        if row is not None:
            versions.append(dict(row, valid_from=event.changed_at, valid_to=None))
        live = row
        applied += 1
    return versions, applied
