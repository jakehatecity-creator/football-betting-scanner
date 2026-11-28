import json
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from scripts.sync_match_details import (
    normalize_events,
    normalize_h2h_fixture,
    normalize_lineups,
    normalize_player_statistics,
    normalize_statistics,
    _merge_rows,
    _needs_detail_retry,
    _safe_int,
    _sync_h2h,
    sync_match_details,
    write_csv_rows,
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


    def test_api_pass_statistics_labels_are_normalized(self):
        fixture = {"statistics": [{
            "team": {"id": 10},
            "statistics": [
                {"type": "Total passes", "value": 500},
                {"type": "Passes accurate", "value": 430},
                {"type": "Passes %", "value": "86%"},
            ],
        }]}
        row = normalize_statistics(fixture, self.fixture_info)
        self.assertEqual(row["home_total_passes"], 500)
        self.assertEqual(row["home_accurate_passes"], 430)
        self.assertEqual(row["home_pass_accuracy_pct"], "86")

    def test_duel_numbers_are_parsed_safely(self):
        self.assertEqual(_safe_int("10.0"), 10)
        self.assertIsNone(_safe_int(None))
        self.assertIsNone(_safe_int("not available"))

    def test_merge_keeps_old_values_when_new_response_is_blank(self):
        with TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "statistics.csv"
            _merge_rows(path, [{
                "fixture_id": "321",
                "home_corners": "6",
                "home_fouls": "12",
            }], ("fixture_id",))
            _merge_rows(path, [{
                "fixture_id": "321",
                "home_corners": "",
                "home_fouls": 0,
            }], ("fixture_id",))
            from scripts.sync_match_details import read_csv_rows
            row = read_csv_rows(path)[0]
            self.assertEqual(row["home_corners"], "6")
            self.assertEqual(row["home_fouls"], "0")
            header_before = path.read_text(encoding="utf-8-sig").splitlines()[0]
            _merge_rows(path, [], ("fixture_id", "event_no"))
            header_after = path.read_text(encoding="utf-8-sig").splitlines()[0]
            self.assertEqual(header_after, header_before)

    def test_recent_partial_detail_is_retried_but_retry_count_is_bounded(self):
        recent_day = (
            datetime.now(timezone.utc).date() - timedelta(days=2)
        ).isoformat()
        row = {
            "match_date": recent_day,
            "statistics_fixtures_available": "true",
            "events_available": "true",
            "lineups_available": "false",
            "statistics_players_available": "false",
        }
        record = {
            "status": "processed",
            "attempts": 1,
            "has_statistics": True,
            "has_events": False,
            "has_lineups": False,
            "has_player_statistics": False,
        }
        self.assertTrue(_needs_detail_retry(row, record))
        record["attempts"] = 2
        self.assertFalse(_needs_detail_retry(row, record))


    def test_h2h_api_error_is_backed_off_for_24_hours(self):
        class FailingClient:
            daily_budget = 1

            def __init__(self):
                self.requests_used = 0

            def get(self, endpoint, params):
                self.requests_used += 1
                raise RuntimeError("temporary API failure")

        class NoCallClient:
            daily_budget = 1
            requests_used = 0

            def get(self, endpoint, params):
                raise AssertionError("H2H should be in retry cooldown")

        upcoming = [{
            "fixture_id": 700,
            "match_date": "2026-11-29",
            "competition_group": "A",
            "home_team_id": 10,
            "home_team": "Home FC",
            "away_team_id": 20,
            "away_team": "Away FC",
        }]
        state = {"processed_fixture_ids": {}, "h2h_pairs": {}}
        with TemporaryDirectory() as temp_dir:
            with patch("scripts.sync_match_details.OUT", Path(temp_dir)):
                calls, errors = _sync_h2h(
                    FailingClient(), upcoming, state, max_requests=1
                )
                self.assertEqual(calls, 1)
                self.assertEqual(len(errors), 1)
                pair = state["h2h_pairs"]["10-20"]
                self.assertEqual(pair["status"], "error")
                self.assertEqual(pair["attempts"], 1)

                calls, errors = _sync_h2h(
                    NoCallClient(), upcoming, state, max_requests=1
                )
                self.assertEqual(calls, 0)
                self.assertEqual(errors, [])


    def test_failed_detail_batch_is_checkpointed_and_skipped_during_cooldown(self):
        class FailingClient:
            daily_budget = 1

            def __init__(self):
                self.requests_used = 0

            def get(self, endpoint, params):
                self.requests_used += 1
                raise RuntimeError("batch endpoint temporarily unavailable")

        class NoCallClient:
            daily_budget = 1
            requests_used = 0

            def get(self, endpoint, params):
                raise AssertionError("Failed batch should be in retry cooldown")

        fixture = {
            "fixture_id": 321,
            "match_date": "2026-11-20",
            "competition_group": "A",
            "league_id": 39,
            "season": 2026,
            "home_team_id": 10,
            "home_team": "Home FC",
            "away_team_id": 20,
            "away_team": "Away FC",
            "statistics_fixtures_available": "true",
            "statistics_players_available": "true",
            "events_available": "true",
            "lineups_available": "true",
        }
        with TemporaryDirectory() as temp_dir:
            output_dir = Path(temp_dir)
            with patch("scripts.sync_match_details.OUT", output_dir):
                write_csv_rows(
                    output_dir / "historical_fixtures.csv",
                    [fixture],
                )
                write_csv_rows(
                    output_dir / "upcoming_fixtures.csv",
                    [],
                    ["fixture_id", "home_team_id", "away_team_id"],
                )

                first = sync_match_details(FailingClient(), max_requests=1)
                state = json.loads(
                    (output_dir / "match_details_state.json").read_text(encoding="utf-8")
                )
                batch = state["failed_batches"]["321"]
                self.assertEqual(batch["status"], "error")
                self.assertEqual(batch["attempts"], 1)
                self.assertEqual(len(first["errors"]), 1)

                second = sync_match_details(NoCallClient(), max_requests=1)
                self.assertEqual(second["requests_used"], 0)
                self.assertEqual(second["errors"], [])
                self.assertEqual(second["remaining_detail_fixtures"], 1)


if __name__ == "__main__":
    unittest.main()
