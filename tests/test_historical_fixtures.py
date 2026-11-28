import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from scripts import sync_historical_fixtures as sync
from scripts.sync_historical_fixtures import normalize_fixture


class HistoricalFixtureTests(unittest.TestCase):
    def setUp(self):
        self.league = {
            "league_id": 39, "league_name": "Premier League",
            "country": "England", "group": "A", "category": "men",
            "season": 2026, "season_start": "2026-08-01",
            "season_end": "2027-05-30",
            "fixture_statistics_available": True,
            "player_statistics_available": True,
            "events_available": True,
            "lineups_available": True,
        }

    def fixture(self, match_date="2026-08-10T18:00:00+00:00", status="FT"):
        return {
            "fixture": {
                "id": 123, "date": match_date, "timestamp": 1786384800,
                "status": {"short": status, "long": "Match Finished", "elapsed": 90},
                "venue": {"id": 1, "name": "Stadium", "city": "London"},
                "referee": "Referee",
            },
            "league": {"round": "Regular Season - 1"},
            "teams": {
                "home": {"id": 10, "name": "Home FC"},
                "away": {"id": 20, "name": "Away FC"},
            },
            "goals": {"home": 2, "away": 1},
            "score": {
                "halftime": {"home": 1, "away": 0},
                "fulltime": {"home": 2, "away": 1},
                "extratime": {"home": None, "away": None},
                "penalty": {"home": None, "away": None},
            },
        }

    def test_discards_matches_before_season_start(self):
        row = normalize_fixture(self.fixture("2026-07-31T18:00:00+00:00"), self.league)
        self.assertIsNone(row)

    def test_completed_fixture_is_normalized(self):
        row = normalize_fixture(self.fixture(), self.league)
        self.assertEqual(row["fixture_id"], 123)
        self.assertEqual(row["home_goals"], 2)
        self.assertEqual(row["away_goals"], 1)
        self.assertEqual(row["is_completed"], "true")
        self.assertEqual(row["competition_group"], "A")
        self.assertEqual(row["statistics_fixtures_available"], "true")
        self.assertEqual(row["statistics_players_available"], "true")

    def test_upcoming_fixture_is_separated_from_history(self):
        fixture = self.fixture("2026-11-29T18:00:00+00:00", "NS")
        fixture["goals"] = {"home": None, "away": None}
        row = normalize_fixture(fixture, self.league)
        self.assertEqual(row["is_completed"], "false")
        self.assertEqual(row["is_upcoming"], "true")
        self.assertEqual(row["home_goals"], "")


    def test_recent_refresh_updates_previously_upcoming_match_to_final(self):
        class FakeClient:
            daily_budget = 10

            def __init__(self, responses):
                self.responses = list(responses)
                self.requests_used = 0
                self.calls = []

            def get(self, endpoint, params):
                self.calls.append((endpoint, params))
                self.requests_used += 1
                return self.responses.pop(0)

        today = datetime.now(timezone.utc).date()
        match_date = today.isoformat()
        upcoming = self.fixture(f"{match_date}T18:00:00+00:00", "NS")
        upcoming["goals"] = {"home": None, "away": None}
        completed = self.fixture(f"{match_date}T18:00:00+00:00", "FT")
        completed["goals"] = {"home": 2, "away": 0}

        with TemporaryDirectory() as temp_dir:
            output_dir = Path(temp_dir)
            with patch.object(sync, "OUT", output_dir):
                sync.write_csv_rows(
                    output_dir / "league_database.csv",
                    [self.league],
                    [
                        "league_id", "league_name", "country", "group", "category",
                        "season", "season_start", "season_end",
                        "fixture_statistics_available", "player_statistics_available",
                        "events_available", "lineups_available",
                    ],
                )

                first_client = FakeClient([{"response": [upcoming]}])
                first = sync.sync_fixture_lists(
                    first_client, max_requests=1, refresh_budget=0
                )
                self.assertEqual(first["upcoming_fixtures"], 1)
                self.assertEqual(first["completed_fixtures"], 0)

                state_path = output_dir / "fixture_sync_state.json"
                state = sync.read_json(state_path, {})
                state["synced"]["39:2026"]["last_window_refresh_date"] = (
                    today - timedelta(days=1)
                ).isoformat()
                sync.save_json(state_path, state)

                second_client = FakeClient([{"response": [completed]}])
                second = sync.sync_fixture_lists(
                    second_client, max_requests=1, refresh_budget=1
                )
                refreshed_history = sync.read_csv_rows(
                    output_dir / "historical_fixtures.csv"
                )
                self.assertEqual(second["recent_refreshes_today"], 1)
                self.assertEqual(len(refreshed_history), 1)
                self.assertEqual(refreshed_history[0]["home_goals"], "2")
                self.assertEqual(refreshed_history[0]["away_goals"], "0")
                self.assertLessEqual(second_client.calls[0][1]["from"], match_date)
                self.assertGreaterEqual(second_client.calls[0][1]["to"], match_date)


    def test_failed_league_import_is_not_retried_within_24_hours(self):
        class FailingClient:
            daily_budget = 5

            def __init__(self):
                self.requests_used = 0

            def get(self, endpoint, params):
                self.requests_used += 1
                raise RuntimeError("API temporarily unavailable")

        class NoCallClient:
            daily_budget = 5
            requests_used = 0

            def get(self, endpoint, params):
                raise AssertionError("League request should be in retry cooldown")

        with TemporaryDirectory() as temp_dir:
            output_dir = Path(temp_dir)
            with patch.object(sync, "OUT", output_dir):
                sync.write_csv_rows(
                    output_dir / "league_database.csv",
                    [self.league],
                    [
                        "league_id", "league_name", "country", "group", "category",
                        "season", "season_start", "season_end",
                        "fixture_statistics_available", "player_statistics_available",
                        "events_available", "lineups_available",
                    ],
                )

                first = sync.sync_fixture_lists(
                    FailingClient(), max_requests=1, refresh_budget=0
                )
                state = sync.read_json(output_dir / "fixture_sync_state.json", {})
                record = state["synced"]["39:2026"]
                self.assertEqual(record["status"], "initial_error")
                self.assertEqual(record["attempts"], 1)
                self.assertEqual(len(first["errors"]), 1)

                second = sync.sync_fixture_lists(
                    NoCallClient(), max_requests=1, refresh_budget=0
                )
                self.assertEqual(second["requests_used"], 0)
                self.assertEqual(second["errors"], [])


if __name__ == "__main__":
    unittest.main()
