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
            usage = {"last_legacy_generated_utc": ""}
            count, timestamp = current_legacy_request_count(
                run_status, usage, now.date().isoformat()
            )
            self.assertEqual(count, 6)
            self.assertEqual(timestamp, generated)

            usage["last_legacy_generated_utc"] = timestamp
            count_again, timestamp_again = current_legacy_request_count(
                run_status, usage, now.date().isoformat()
            )
            self.assertEqual(count_again, 0)
            self.assertEqual(timestamp_again, generated)


if __name__ == "__main__":
    unittest.main()
