import argparse
import csv
import filecmp
import json
import re
import sqlite3

from contextlib import closing
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory

import warehouse
from events import FIELDS

FILE_NAME = re.compile(
    r"changes_([0-9]{4}-[0-9]{2}-[0-9]{2})\.jsonl"
)


def deliveries(data, day, loaded):

    if not data.is_dir():
        raise FileNotFoundError(
            f"Missing data directory: {data}"
        )

    if day is not None:

        path = data / f"changes_{day}.jsonl"

        if not FILE_NAME.fullmatch(
            f"changes_{day}.jsonl"
        ) or not path.is_file():

            raise ValueError(
                f"Expected a day file for {day}"
            )

        date.fromisoformat(day)

        yield day, path
        return

    for path in sorted(data.iterdir()):

        match = FILE_NAME.fullmatch(path.name)

        if not match or not path.is_file():
            continue

        if match[1] in loaded:
            continue

        try:
            date.fromisoformat(match[1])
        except ValueError:
            continue

        yield match[1], path

def write_csv(path, header, rows):

    with path.open(
        "w",
        newline="",
        encoding="utf-8"
    ) as output:

        writer = csv.writer(
            output,
            lineterminator="\n"
        )

        writer.writerow(header)
        writer.writerows(rows)

def export(db, state, stats):

    with TemporaryDirectory(dir=state) as folder:

        stage = Path(folder)

        write_csv(
            stage / "current.csv",
            ["customer_id", *FIELDS, "updated_at"],
            db.execute("""
                SELECT
                    customer_id,
                    name,
                    email,
                    country,
                    plan,
                    tier,
                    valid_from
                FROM history
                WHERE valid_to IS NULL
                ORDER BY customer_id
            """)
        )

        write_csv(
            stage / "history.csv",
            [
                "customer_id",
                "version",
                *FIELDS,
                "valid_from",
                "valid_to",
                "is_current"
            ],
            db.execute("""
                SELECT
                    customer_id,
                    version,
                    name,
                    email,
                    country,
                    plan,
                    tier,
                    valid_from,
                    valid_to,
                    CASE
                        WHEN valid_to IS NULL
                        THEN 'true'
                        ELSE 'false'
                    END
                FROM history
                ORDER BY customer_id, version
            """)
        )

        (stage / "summary.json").write_text(
            json.dumps(stats, indent=2) + "\n",
            encoding="utf-8"
        )

        for name in (
            "current.csv",
            "history.csv",
            "summary.json"
        ):

            target = state / name

            if not target.exists() or not filecmp.cmp(
                stage / name,
                target,
                shallow=False
            ):
                (stage / name).replace(target)

def run(data, state, day=None):

    state.mkdir(
        parents=True,
        exist_ok=True
    )

    with closing(
        sqlite3.connect(state / "state.sqlite")
    ) as db:

        warehouse.initialize(db)

        loaded = {
            row[0]
            for row in db.execute(
                "SELECT day FROM days"
            )
        }

        paths = list(
            deliveries(data, day, loaded)
        )

        if paths:
            warehouse.load(db, paths)

        stats = warehouse.summary(db)

        export(db, state, stats)

    return stats

def main():

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--data",
        required=True,
        type=Path
    )

    parser.add_argument(
        "--state",
        required=True,
        type=Path
    )

    parser.add_argument(
        "--day",
        help="Reload a specific day YYYY-MM-DD"
    )

    args = parser.parse_args()

    try:
        stats = run(
            args.data,
            args.state,
            args.day
        )

    except (OSError, ValueError, sqlite3.Error) as error:
        parser.exit(1, f"loader: {error}\n")

    print(
        f"{len(stats['days_loaded'])} days, "
        f"{stats['valid_events']} unique events, "
        f"{stats['customers_live']} live customers, "
        f"{stats['history_rows']} versions"
    )


if __name__ == "__main__":
    main()