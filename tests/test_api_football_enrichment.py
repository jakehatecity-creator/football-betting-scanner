import json
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from scripts.discover_leagues import ApiFootballClient, discover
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
                "last_legacy_run_id": "old-run:1",
            }), encoding="utf-8")
            usage = current_daily_usage(path, today)
        self.assertEqual(usage["enrichment_requests"], 0)
        self.assertEqual(usage["legacy_scanner_requests"], 0)
        self.assertEqual(usage["last_legacy_generated_utc"], "")
        self.assertEqual(usage["last_legacy_run_id"], "")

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
                run_status, usage, now.date().isoformat(), "1001:1"
            )
            self.assertEqual(count, 6)
            self.assertEqual(timestamp, generated)
            self.assertEqual(run_id, "1001:1")

            usage["last_legacy_generated_utc"] = timestamp
            usage["last_legacy_run_id"] = run_id
            count_again, timestamp_again, run_id_again = current_legacy_request_count(
                run_status, usage, now.date().isoformat(), "1001:1"
            )
            self.assertEqual(count_again, 0)
            self.assertEqual(timestamp_again, generated)
            self.assertEqual(run_id_again, "1001:1")

            # Two distinct workflow runs may finish within the same second.
            count_third, timestamp_third, run_id_third = current_legacy_request_count(
                run_status, usage, now.date().isoformat(), "1001:2"
            )
            self.assertEqual(count_third, 6)
            self.assertEqual(timestamp_third, generated)
            self.assertEqual(run_id_third, "1001:2")


    def test_zero_budget_client_does_not_fail_until_a_request_is_attempted(self):
        with patch.dict("os.environ", {}, clear=True):
            client = ApiFootballClient(0)
            self.assertEqual(client.requests_used, 0)
            with self.assertRaisesRegex(RuntimeError, "Daily enrichment request budget"):
                client.get("leagues", {"current": "true"})

    def test_weekly_catalogue_refresh_keeps_last_complete_catalogue(self):
        old_timestamp = (
            datetime.now(timezone.utc) - timedelta(days=8)
        ).isoformat(timespec="seconds")
        old_league = {
            "league_id": "39",
            "league_name": "Premier League",
            "country": "England",
            "country_code": "GB",
            "league_type": "League",
            "category": "men",
            "season": "2026",
            "season_start": "2026-08-01",
            "season_end": "2027-05-30",
            "group": "A",
            "coverage_score": "9",
        }

        class NoBudgetClient:
            daily_budget = 0
            requests_used = 0

        with TemporaryDirectory() as temp_dir:
            out = Path(temp_dir)
            with patch("scripts.discover_leagues.OUT", out):
                (out / "league_discovery_state.json").write_text(json.dumps({
                    "next_page": 1,
                    "total_pages": 10,
                    "leagues": {"39": old_league},
                    "completed_at": old_timestamp,
                    "refresh_in_progress": False,
                }), encoding="utf-8")
                with patch("scripts.discover_leagues.write_league_csv") as write_csv:
                    status = discover(client=NoBudgetClient())
                self.assertTrue(status["catalogue_complete"])
                self.assertTrue(status["refresh_in_progress"])
                self.assertEqual(status["league_count"], 1)
                write_csv.assert_called_once()
                self.assertEqual(write_csv.call_args.args[1][0]["league_id"], "39")
                state = json.loads(
                    (out / "league_discovery_state.json").read_text(encoding="utf-8")
                )
                self.assertEqual(state["leagues"]["39"]["league_name"], "Premier League")
                self.assertEqual(state["refresh_leagues"], {})


    def test_league_discovery_uses_supported_single_request_without_page(self):
        league_item = {
            "league": {"id": 39, "name": "Premier League", "type": "League"},
            "country": {"name": "England", "code": "GB"},
            "seasons": [{
                "year": 2026,
                "start": "2026-08-01",
                "end": "2027-05-30",
                "current": True,
                "coverage": {
                    "fixtures": {
                        "events": True,
                        "lineups": True,
                        "statistics_fixtures": True,
                        "statistics_players": True,
                    },
                    "predictions": True,
                },
            }],
        }

        class CatalogueClient:
            daily_budget = 80
            requests_used = 0

            def __init__(self):
                self.params = []

            def get(self, endpoint, params):
                self.params.append((endpoint, params))
                self.requests_used += 1
                return {"response": [league_item]}

        with TemporaryDirectory() as temp_dir:
            out = Path(temp_dir)
            client = CatalogueClient()
            with patch("scripts.discover_leagues.OUT", out):
                status = discover(client=client)

            self.assertTrue(status["catalogue_complete"])
            self.assertEqual(status["league_count"], 1)
            self.assertEqual(client.params, [("leagues", {"current": "true"})])
            import csv
            with (out / "league_database.csv").open(encoding="utf-8-sig") as file:
                rows = list(csv.DictReader(file))
            self.assertEqual(rows[0]["league_id"], "39")
            self.assertEqual(rows[0]["category"], "men")
            self.assertEqual(rows[0]["group"], "A")

    def test_api_reported_daily_remaining_reduces_client_allowance(self):
        client = ApiFootballClient(80)
        client.requests_used = 1
        client.apply_rate_limit_headers({"x-ratelimit-requests-remaining": "24"})
        self.assertEqual(client.server_daily_remaining, 24)
        self.assertEqual(client.daily_budget, 25)

    def test_invalid_rate_limit_header_is_ignored(self):
        client = ApiFootballClient(80)
        client.requests_used = 3
        client.apply_rate_limit_headers({"x-ratelimit-requests-remaining": "unknown"})
        self.assertIsNone(client.server_daily_remaining)
        self.assertEqual(client.daily_budget, 80)


if __name__ == "__main__":
    unittest.main()
