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


    def test_team_names_do_not_override_mismatching_team_ids_in_h2h(self):
        from scripts.match_insights import _h2h_rows

        wrong_pair = {
            "fixture_id": 77,
            "match_date": "2026-10-01",
            "home_team_id": 101, "home_team": "Alpha",
            "away_team_id": 202, "away_team": "Beta",
            "home_goals": 1, "away_goals": 1, "status": "FT",
        }
        self.assertEqual(_h2h_rows(self.upcoming, [wrong_pair]), [])

    def test_h2h_is_limited_to_matches_before_kickoff(self):
        from scripts.match_insights import _h2h_rows

        future_h2h = {
            "fixture_id": 88,
            "match_date": "2026-11-30",
            "home_team_id": 1, "home_team": "Alpha",
            "away_team_id": 2, "away_team": "Beta",
            "home_goals": 2, "away_goals": 2, "status": "FT",
        }
        self.assertEqual(_h2h_rows(self.upcoming, [future_h2h]), [])

    def test_h2h_does_not_fall_back_to_names_when_fixture_ids_are_present(self):
        from scripts.match_insights import _h2h_rows

        incomplete_ids = {
            "fixture_id": 78,
            "match_date": "2026-10-01",
            "home_team_id": 1, "home_team": "Alpha",
            "away_team_id": "", "away_team": "Beta",
            "home_goals": 1, "away_goals": 1, "status": "FT",
        }
        self.assertEqual(_h2h_rows(self.upcoming, [incomplete_ids]), [])

    def test_team_form_requires_matching_ids_when_available(self):
        from scripts.match_insights import _team_recent

        wrong_team = {
            "fixture_id": 79,
            "match_date": "2026-10-01",
            "league_id": 10, "season": 2026,
            "home_team_id": 101, "home_team": "Alpha",
            "away_team_id": 3, "away_team": "Other",
            "home_goals": 2, "away_goals": 0, "status": "FT",
        }
        self.assertEqual(_team_recent(self.upcoming, [wrong_team], "home"), [])

    def test_missing_red_card_stat_is_not_assumed_to_be_zero(self):
        from scripts.match_insights import _team_values

        row = {
            "home_team_id": 1, "home_team": "Alpha",
            "away_team_id": 2, "away_team": "Beta",
            "home_yellow_cards": 2, "home_red_cards": "",
        }
        self.assertIsNone(_team_values(row, 1, "Alpha", "cards_total"))

    def test_fewer_than_three_matches_do_not_create_insights(self):
        fixtures = [
            {
                "fixture_id": idx + 1,
                "match_date": f"2026-11-{10+idx:02d}",
                "league_id": 10, "season": 2026,
                "home_team_id": 1, "home_team": "Alpha",
                "away_team_id": 3, "away_team": "Other",
                "home_goals": 1, "away_goals": 0, "status": "FT",
            }
            for idx in range(2)
        ]
        self.assertEqual(generate_match_insights(self.upcoming, fixtures), [])


class CompetitionClassificationTests(unittest.TestCase):
    def test_womens_competitions_are_separated(self):
        from scripts.discover_leagues import classify_competition
        self.assertEqual(classify_competition("Premier League Women", "England"), "women")
        self.assertEqual(classify_competition("NWSL", "USA"), "women")
        self.assertEqual(classify_competition("Liga F", "Spain"), "women")

    def test_youth_competitions_are_separated(self):
        from scripts.discover_leagues import classify_competition
        self.assertEqual(classify_competition("U19 League", "Bulgaria"), "youth")
        self.assertEqual(classify_competition("U-21 League", "England"), "youth")
        self.assertEqual(classify_competition("Premier League 2", "England"), "youth")
        self.assertEqual(classify_competition("Primavera 1", "Italy"), "youth")
        self.assertEqual(classify_competition("O21 League", "Netherlands"), "youth")

    def test_reserve_competitions_are_separated(self):
        from scripts.discover_leagues import classify_competition
        self.assertEqual(classify_competition("Reserve League", "Germany"), "reserve")
        self.assertEqual(classify_competition("Bayern Reserve League", "Germany"), "reserve")

    def test_ordinary_league_defaults_to_men(self):
        from scripts.discover_leagues import classify_competition
        self.assertEqual(classify_competition("Premier League", "England"), "men")
        self.assertEqual(classify_competition("EFL Championship", "England"), "men")
        self.assertEqual(classify_competition("EFL League One", "England"), "men")
        self.assertEqual(classify_competition("Serie B", "Italy"), "men")
        self.assertEqual(classify_competition("Liga II", "Romania"), "men")
        self.assertEqual(classify_competition("Bayern II", "Germany"), "men")

    def test_coverage_groups_require_actual_match_data(self):
        from scripts.discover_leagues import classify_quality
        self.assertEqual(
            classify_quality({"odds": True, "injuries": True})[0], "C"
        )
        self.assertEqual(
            classify_quality({
                "fixtures": {
                    "events": True,
                    "lineups": True,
                    "statistics_fixtures": True,
                    "statistics_players": True,
                }
            })[0],
            "A",
        )


if __name__ == "__main__":
    unittest.main()
