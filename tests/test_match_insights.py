import unittest
from scripts.match_insights import generate_match_insights


class MatchInsightsTests(unittest.TestCase):
    def setUp(self):
        self.upcoming = {
            "fixture_id": 900, "match_date": "2026-11-29",
            "league_id": 10, "season": 2026,
            "home_team_id": 1, "home_team": "Alpha",
            "away_team_id": 2, "away_team": "Beta",
        }

    def test_h2h_uses_last_five_across_seasons_and_labels_split(self):
        fixtures = []
        scores = [(1, 1), (2, 1), (0, 0), (1, 2), (3, 1), (0, 1)]
        for idx, (hg, ag) in enumerate(scores):
            fixtures.append({
                "fixture_id": idx + 1,
                "match_date": f"202{6 if idx < 2 else 5}-0{6-idx if idx < 5 else 1}-01",
                "league_id": 10 if idx < 2 else 20,
                "season": 2026 if idx < 2 else 2025,
                "home_team_id": 1, "home_team": "Alpha",
                "away_team_id": 2, "away_team": "Beta",
                "home_goals": hg, "away_goals": ag, "status": "FT",
            })
        insights = generate_match_insights(self.upcoming, fixtures)
        h2h = [x for x in insights if x["category"] == "H2H_BTTS"]
        self.assertEqual(len(h2h), 1)
        self.assertEqual(h2h[0]["sample"], 5)
        self.assertEqual(h2h[0]["hits"], 4)
        self.assertIn("2 текущ сезон", h2h[0]["season_split"])
        self.assertIn("3 предишни", h2h[0]["season_split"])

    def test_team_form_is_current_league_season_only(self):
        fixtures = []
        for idx in range(5):
            fixtures.append({
                "fixture_id": idx + 1,
                "match_date": f"2026-11-{10+idx:02d}",
                "league_id": 10, "season": 2026,
                "home_team_id": 1, "home_team": "Alpha",
                "away_team_id": 3, "away_team": "Other",
                "home_goals": 1, "away_goals": 0, "status": "FT",
            })
        # A previous-season result must not contaminate the current-season trend.
        fixtures.append({
            "fixture_id": 99, "match_date": "2025-04-01",
            "league_id": 10, "season": 2025,
            "home_team_id": 1, "home_team": "Alpha",
            "away_team_id": 3, "away_team": "Other",
            "home_goals": 0, "away_goals": 3, "status": "FT",
        })
        insights = generate_match_insights(self.upcoming, fixtures)
        trend = [x for x in insights if x["category"] == "HOME_TEAM_SCORING"]
        self.assertEqual(len(trend), 1)
        self.assertEqual(trend[0]["sample"], 5)
        self.assertEqual(trend[0]["hits"], 5)

    def test_maximum_three_insights(self):
        fixtures = []
        for idx in range(5):
            fixtures.append({
                "fixture_id": idx + 1, "match_date": f"2026-11-{10+idx:02d}",
                "league_id": 10, "season": 2026,
                "home_team_id": 1, "home_team": "Alpha",
                "away_team_id": 2, "away_team": "Beta",
                "home_goals": 2, "away_goals": 1, "status": "FT",
            })
        result = generate_match_insights(self.upcoming, fixtures)
        self.assertLessEqual(len(result), 3)


class CompetitionClassificationTests(unittest.TestCase):
    def test_womens_competitions_are_separated(self):
        from scripts.discover_leagues import classify_competition
        self.assertEqual(classify_competition("Premier League Women", "England"), "women")

    def test_youth_competitions_are_separated(self):
        from scripts.discover_leagues import classify_competition
        self.assertEqual(classify_competition("U19 League", "Bulgaria"), "youth")

    def test_reserve_competitions_are_separated(self):
        from scripts.discover_leagues import classify_competition
        self.assertEqual(classify_competition("Reserve League", "Germany"), "reserve")

    def test_ordinary_league_defaults_to_men(self):
        from scripts.discover_leagues import classify_competition
        self.assertEqual(classify_competition("Premier League", "England"), "men")


if __name__ == "__main__":
    unittest.main()
