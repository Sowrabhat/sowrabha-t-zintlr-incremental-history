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