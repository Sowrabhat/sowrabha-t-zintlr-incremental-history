import re
from datetime import datetime, timedelta, timezone

UTC = timezone.utc

EPOCH = datetime(1970, 1, 1, tzinfo=UTC)

TIMESTAMP = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}"
    r"(Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])"
)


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