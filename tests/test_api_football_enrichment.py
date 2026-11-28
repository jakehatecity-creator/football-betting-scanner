import json
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

from scripts.api_football_enrichment import (
    available_daily_budget,
    current_daily_usage,
    current_legacy_request_count,
)


class DailyApiBudgetTests(unittest.TestCase):
    def test_budget_is_shared_across_repeated_runs(self):
        self.assertEqual(available_daily_budget(80, 100, 6, 0), 80)
        self.assertEqual(available_daily_budget(80, 100, 12, 80), 8)
        self.assertEqual(available_daily_budget(80, 100, 18, 88), 0)

    def test_daily_usage_resets_on_new_utc_day(self):
        today = datetime.now(timezone.utc).date().isoformat()
        yesterday = (datetime.now(timezone.utc).date() - timedelta(days=1)).isoformat()
        with TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "usage.json"
            path.write_text(json.dumps({
                "utc_date": yesterday,
                "enrichment_requests": 77,
                "legacy_scanner_requests": 9,
                "last_legacy_generated_utc": "old",
            }), encoding="utf-8")
            usage = current_daily_usage(path, today)
        self.assertEqual(usage["enrichment_requests"], 0)
        self.assertEqual(usage["legacy_scanner_requests"], 0)
        self.assertEqual(usage["last_legacy_generated_utc"], "")

    def test_legacy_requests_are_counted_once_per_scanner_generation(self):
        now = datetime.now(timezone.utc)
        generated = now.isoformat(timespec="seconds")
        with TemporaryDirectory() as temp_dir:
            run_status = Path(temp_dir) / "run_status.json"
            run_status.write_text(json.dumps({
                "generated_utc": generated,
                "api_football_odds": {"requests": 6},
            }), encoding="utf-8")
            usage = {"last_legacy_generated_utc": "", "last_legacy_run_id": ""}
            count, timestamp, run_id = current_legacy_request_count(
                run_status, usage, now.date().isoformat(), "1001"
            )
            self.assertEqual(count, 6)
            self.assertEqual(timestamp, generated)
            self.assertEqual(run_id, "1001")

            usage["last_legacy_generated_utc"] = timestamp
            usage["last_legacy_run_id"] = run_id
            count_again, timestamp_again, run_id_again = current_legacy_request_count(
                run_status, usage, now.date().isoformat(), "1001"
            )
            self.assertEqual(count_again, 0)
            self.assertEqual(timestamp_again, generated)
            self.assertEqual(run_id_again, "1001")

            # Two distinct workflow runs may finish within the same second.
            count_third, timestamp_third, run_id_third = current_legacy_request_count(
                run_status, usage, now.date().isoformat(), "1002"
            )
            self.assertEqual(count_third, 6)
            self.assertEqual(timestamp_third, generated)
            self.assertEqual(run_id_third, "1002")


if __name__ == "__main__":
    unittest.main()
