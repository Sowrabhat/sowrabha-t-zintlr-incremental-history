import json
import subprocess
import sys
import unittest

from pathlib import Path
from tempfile import TemporaryDirectory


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