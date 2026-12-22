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
    """Convert supported timestamps into UTC format."""

    if type(value) is int and value % 1000 == 0:
        instant = EPOCH + timedelta(seconds=value // 1000)

    elif isinstance(value, str) and TIMESTAMP.fullmatch(value):
        instant = datetime.fromisoformat(
            value.replace("Z", "+00:00")
        ).astimezone(UTC)

    else:
        raise ValueError("Invalid timestamp")

    return instant.isoformat().replace("+00:00", "Z")
def clean(field, value):
    if value is None:
        return None

    text = " ".join(str(value).split())

    if not text:
        return None

    if field == "country":
        return text.upper()

    if field == "name":
        return text

    return text.lower()

def required_text(obj, key):
    value = obj.get(key)

    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Invalid {key}")

    return value.strip()

def parse_event(obj):
    event_id = required_text(obj, "event_id")

    customer_id = required_text(
        obj, "customer_id"
    ).upper()

    op = required_text(obj, "op").lower()

    if op not in ("insert", "update", "delete"):
        raise ValueError("Invalid operation")

    when = parse_time(obj.get("changed_at"))

    data = obj.get("data")

    if data is None:
        data = {}

    if not isinstance(data, dict):
        raise ValueError("Invalid data")

    patch = {}

    if op != "delete":
        for field in FIELDS:
            if field in data:
                patch[field] = clean(field, data[field])

    return Event(
        event_id,
        customer_id,
        op,
        when,
        patch
    )