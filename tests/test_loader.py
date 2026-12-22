import csv
import json
import subprocess
import sys
import unittest

from pathlib import Path
from tempfile import TemporaryDirectory

from loader import run


ROOT = Path(__file__).resolve().parents[1]

OUTPUTS = (
    "current.csv",
    "history.csv",
    "summary.json"
)


class LoaderTests(unittest.TestCase):

    def test_cli_rerun_preserves_outputs(self):

        with TemporaryDirectory() as folder:

            data = Path(folder) / "data"
            state = Path(folder) / "warehouse"

            data.mkdir()

            event = {
                "event_id": "E1",
                "customer_id": "C1",
                "op": "insert",
                "changed_at": "2026-03-07T09:00:00Z",
                "data": {
                    "name": "Mira",
                    "plan": "Pro"
                },
            }

            path = data / "changes_2026-03-07.jsonl"

            path.write_text(
                json.dumps(event) + "\n",
                encoding="utf-8"
            )

            command = [
                sys.executable,
                str(ROOT / "loader.py"),
                "--data",
                str(data),
                "--state",
                str(state),
            ]

            def snapshot():
                return [
                    (state / name).read_bytes()
                    for name in OUTPUTS
                ]

            subprocess.run(
                command,
                check=True,
                capture_output=True
            )

            before = snapshot()

            stats = json.loads(before[2])

            self.assertEqual(
                stats["customers_live"], 1
            )

            self.assertEqual(
                stats["history_rows"], 1
            )

            self.assertIn(b"C1,Mira", before[0])

            for extra in ([], ["--day", "2026-03-07"]):

                with self.subTest(args=extra):

                    subprocess.run(
                        command + extra,
                        check=True,
                        capture_output=True
                    )

                    self.assertEqual(
                        snapshot(),
                        before
                    )

    def test_one_day_per_run_equals_all_at_once(self):

        data = ROOT / "data"

        days = sorted(
            path.stem.removeprefix("changes_")
            for path in data.glob("changes_*.jsonl")
        )

        self.assertGreater(len(days), 1)

        with TemporaryDirectory() as folder:

            full = Path(folder) / "full"
            daily = Path(folder) / "daily"

            def run_loader(state, *args):

                subprocess.run(
                    [
                        sys.executable,
                        str(ROOT / "loader.py"),
                        "--data",
                        str(data),
                        "--state",
                        str(state),
                        *args,
                    ],
                    check=True,
                    stdout=subprocess.DEVNULL,
                )

            run_loader(full)

            loaded = []

            for day in reversed(days):

                run_loader(daily, "--day", day)

                loaded.append(day)

                stats = json.loads(
                    (daily / "summary.json").read_text(
                        encoding="utf-8"
                    )
                )

                self.assertEqual(
                    stats["days_loaded"],
                    sorted(loaded)
                )

            for name in OUTPUTS:

                with self.subTest(file=name):

                    self.assertEqual(
                        (daily / name).read_bytes(),
                        (full / name).read_bytes(),
                    )

    def test_corrected_day_preserves_shared_event(self):

        def event(key, customer):

            return json.dumps({
                "event_id": key,
                "customer_id": customer,
                "op": "insert",
                "changed_at": "2026-03-01T09:00:00Z",
                "data": {"plan": "free"},
            }) + "\n"

        with TemporaryDirectory() as folder:

            root = Path(folder)

            data = root / "data"
            state = root / "state"
            clean = root / "clean"

            data.mkdir()

            day1 = data / "changes_2026-03-01.jsonl"
            day2 = data / "changes_2026-03-02.jsonl"

            shared = event("E1", "C1")

            day1.write_text(
                shared + event("E2", "C2"),
                encoding="utf-8"
            )

            day2.write_text(
                shared,
                encoding="utf-8"
            )

            before = run(data, state)

            self.assertEqual(
                before["duplicate_events"], 1
            )

            self.assertEqual(
                before["late_events"], 0
            )

            day1.write_text(
                event("E3", "C3"),
                encoding="utf-8"
            )

            self.assertEqual(
                run(data, state),
                before
            )

            after = run(
                data,
                state,
                day="2026-03-01"
            )

            self.assertEqual(
                after["duplicate_events"], 0
            )

            self.assertEqual(
                after["late_events"], 1
            )

            for name in ("current.csv", "history.csv"):

                with (state / name).open(
                    encoding="utf-8",
                    newline=""
                ) as file:

                    ids = [
                        row["customer_id"]
                        for row in csv.DictReader(file)
                    ]

                self.assertEqual(
                    ids,
                    ["C1", "C3"],
                    name
                )

            run(data, clean)

            for name in OUTPUTS:

                with self.subTest(file=name):

                    self.assertEqual(
                        (state / name).read_bytes(),
                        (clean / name).read_bytes(),
                    )

    def test_same_timestamp_uses_event_id_order(self):
        with TemporaryDirectory() as folder:
            data = Path(folder) / "data"
            state = Path(folder) / "state"
            data.mkdir()

            utc = "2026-03-01T09:00:00Z"

            events = [
                {
                    "event_id": "E2",
                    "customer_id": "C1",
                    "op": "update",
                    "changed_at": utc,
                    "data": {"plan": "pro"},
                },
                {
                    "event_id": "E10",
                    "customer_id": "C1",
                    "op": "insert",
                    "changed_at": "2026-03-01T14:30:00+05:30",
                    "data": {"plan": "free"},
                },
            ]

            path = data / "changes_2026-03-01.jsonl"

            path.write_text(
                "".join(json.dumps(event) + "\n" for event in events),
                encoding="utf-8",
            )

            stats = run(data, state)

            self.assertEqual(stats["events_applied"], 2)

            with (state / "history.csv").open(
                encoding="utf-8", newline=""
            ) as f:
                rows = list(csv.DictReader(f))

            self.assertEqual(len(rows), 2)

            first, second = rows

            self.assertEqual(first["version"], "1")
            self.assertEqual(first["plan"], "free")
            self.assertEqual(first["valid_from"], utc)
            self.assertEqual(first["valid_to"], utc)
            self.assertEqual(first["is_current"], "false")

            self.assertEqual(second["version"], "2")
            self.assertEqual(second["plan"], "pro")
            self.assertEqual(second["valid_from"], utc)
            self.assertEqual(second["valid_to"], "")
            self.assertEqual(second["is_current"], "true")

            with (state / "current.csv").open(
                encoding="utf-8", newline=""
            ) as f:
                plans = [row["plan"] for row in csv.DictReader(f)]

            self.assertEqual(plans, ["pro"])

    def test_missing_day_fails_and_preserves_outputs(self):
        with TemporaryDirectory() as folder:
            data = Path(folder) / "data"
            state = Path(folder) / "warehouse"
            data.mkdir()

            day = "2026-03-07"
            event = {
                "event_id": "E1",
                "customer_id": "C1",
                "op": "insert",
                "changed_at": "2026-03-07T09:00:00Z",
                "data": {"name": "Mira", "plan": "pro"},
            }

            path = data / f"changes_{day}.jsonl"

            path.write_text(
                json.dumps(event) + "\n",
                encoding="utf-8"
            )

            run(data, state)

            before = {
                name: (state / name).read_bytes()
                for name in OUTPUTS
            }

            # Simulate a missing delivery using the temporary file.
            path.unlink()

            result = subprocess.run(
                [
                    sys.executable,
                    str(ROOT / "loader.py"),
                    "--data", str(data),
                    "--state", str(state),
                    "--day", day,
                ],
                capture_output=True,
                text=True,
            )

            self.assertNotEqual(result.returncode, 0)
            self.assertIn(day, result.stderr)

            for name in OUTPUTS:
                with self.subTest(file=name):
                    self.assertEqual(
                        (state / name).read_bytes(),
                        before[name]
                    )

    def test_corrected_day_clears_old_error_counts(self):
        with TemporaryDirectory() as folder:
            data = Path(folder) / "data"
            state = Path(folder) / "warehouse"
            data.mkdir()

            day = "2026-03-07"
            path = data / f"changes_{day}.jsonl"

            event = {
                "event_id": "E1",
                "customer_id": "C1",
                "op": "insert",
                "changed_at": "2026-03-07T09:00:00Z",
                "data": None,
            }

            valid = json.dumps(event)

            invalid = json.dumps({
                **event,
                "event_id": "E2",
                "data": []
            })

            def read_summary():
                return json.loads(
                    (state / "summary.json").read_text(
                        encoding="utf-8"
                    )
                )

            lines = ["   ", "{bad", "[]", invalid, valid]

            path.write_text(
                "\n".join(lines) + "\n",
                encoding="utf-8"
            )

            run(data, state)

            before = read_summary()

            self.assertEqual(before["lines_read"], 4)
            self.assertEqual(before["malformed_lines"], 2)
            self.assertEqual(before["invalid_events"], 1)
            self.assertEqual(before["valid_events"], 1)

            # Corrected file contains only the valid event.
            path.write_text(
                valid + "\n",
                encoding="utf-8"
            )

            run(data, state, day=day)

            after = read_summary()

            self.assertEqual(after["lines_read"], 1)
            self.assertEqual(after["malformed_lines"], 0)
            self.assertEqual(after["invalid_events"], 0)
            self.assertEqual(after["valid_events"], 1)
            self.assertEqual(after["history_rows"], 1)