import json
import unittest

from scripts.sync_match_details import (
    normalize_events,
    normalize_h2h_fixture,
    normalize_lineups,
    normalize_player_statistics,
    normalize_statistics,
)


class MatchDetailsNormalizationTests(unittest.TestCase):
    def setUp(self):
        self.fixture_info = {
            "fixture_id": 321,
            "match_date": "2026-11-20",
            "league_id": 39,
            "league_name": "Premier League",
            "season": 2026,
            "competition_group": "A",
            "category": "men",
            "home_team_id": 10,
            "home_team": "Home FC",
            "away_team_id": 20,
            "away_team": "Away FC",
        }

    def test_statistics_map_team_corners_fouls_and_cards(self):
        fixture = {
            "statistics": [
                {"team": {"id": 10}, "statistics": [
                    {"type": "Corner Kicks", "value": 6},
                    {"type": "Fouls", "value": 12},
                    {"type": "Yellow Cards", "value": 2},
                    {"type": "Ball Possession", "value": "57%"},
                ]},
                {"team": {"id": 20}, "statistics": [
                    {"type": "Corner Kicks", "value": 4},
                    {"type": "Fouls", "value": 9},
                    {"type": "Yellow Cards", "value": 3},
                ]},
            ]
        }
        row = normalize_statistics(fixture, self.fixture_info)
        self.assertEqual(row["home_corners"], 6)
        self.assertEqual(row["away_corners"], 4)
        self.assertEqual(row["home_fouls"], 12)
        self.assertEqual(row["away_yellow_cards"], 3)
        self.assertEqual(row["home_possession_pct"], "57")

    def test_player_duels_lost_are_derived(self):
        fixture = {
            "players": [{
                "team": {"id": 10, "name": "Home FC"},
                "players": [{
                    "player": {"id": 100, "name": "Player One"},
                    "statistics": [{
                        "games": {"minutes": 90, "position": "M", "rating": "7.4", "substitute": False},
                        "duels": {"total": 10, "won": 6},
                        "fouls": {"committed": 3, "drawn": 2},
                    }],
                }],
            }]
        }
        rows = normalize_player_statistics(fixture, self.fixture_info)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["duels_total"], 10)
        self.assertEqual(rows[0]["duels_won"], 6)
        self.assertEqual(rows[0]["duels_lost"], 4)
        self.assertEqual(rows[0]["fouls_committed"], 3)

    def test_events_include_elapsed_and_added_minutes(self):
        fixture = {"events": [{
            "time": {"elapsed": 90, "extra": 4},
            "team": {"id": 10, "name": "Home FC"},
            "player": {"id": 100, "name": "Player One"},
            "assist": {"id": 101, "name": "Player Two"},
            "type": "Goal", "detail": "Normal Goal", "comments": "",
        }]}
        rows = normalize_events(fixture, self.fixture_info)
        self.assertEqual(rows[0]["minute"], 90)
        self.assertEqual(rows[0]["extra_minute"], 4)
        self.assertEqual(rows[0]["assist_player"], "Player Two")

    def test_lineups_keep_formation_coach_and_players(self):
        fixture = {"lineups": [{
            "team": {"id": 10, "name": "Home FC"},
            "coach": {"id": 5, "name": "Coach"},
            "formation": "4-3-3",
            "startXI": [{"player": {"id": 1, "name": "Starter"}}],
            "substitutes": [{"player": {"id": 2, "name": "Bench"}}],
        }]}
        row = normalize_lineups(fixture, self.fixture_info)[0]
        self.assertEqual(row["formation"], "4-3-3")
        self.assertEqual(row["coach"], "Coach")
        self.assertEqual(json.loads(row["starting_xi_json"])[0]["player"]["name"], "Starter")

    def test_h2h_keeps_the_historical_season(self):
        item = {
            "fixture": {"id": 999, "date": "2024-03-10T18:00:00+00:00",
                        "status": {"short": "FT"}},
            "league": {"id": 39, "name": "Premier League", "season": 2023},
            "teams": {"home": {"id": 10, "name": "Home FC"},
                      "away": {"id": 20, "name": "Away FC"}},
            "goals": {"home": 1, "away": 1},
        }
        row = normalize_h2h_fixture(item, "10-20")
        self.assertEqual(row["season"], 2023)
        self.assertEqual(row["source_scope"], "H2H_LAST5_ALL_SEASONS")
        self.assertEqual(row["home_goals"], 1)


if __name__ == "__main__":
    unittest.main()
