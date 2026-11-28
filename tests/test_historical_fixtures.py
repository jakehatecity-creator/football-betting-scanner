import unittest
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


if __name__ == "__main__":
    unittest.main()
