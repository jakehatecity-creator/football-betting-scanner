import csv
from datetime import date
import pytest
from football_engine.domain import Match
from football_engine.pipeline import summarize_matches, validate_matches
from football_engine.providers.football_data_csv import FootballDataCsvProvider

def test_reads_football_data_csv(tmp_path):
    path = tmp_path / "matches.csv"
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=["Div", "Date", "HomeTeam", "AwayTeam", "FTHG", "FTAG"])
        writer.writeheader()
        writer.writerow({"Div": "E0", "Date": "15/08/26", "HomeTeam": "Arsenal", "AwayTeam": "Chelsea", "FTHG": "2", "FTAG": "1"})
        writer.writerow({"Div": "E0", "Date": "22/08/26", "HomeTeam": "Leeds", "AwayTeam": "Everton", "FTHG": "", "FTAG": ""})
    rows = list(FootballDataCsvProvider(path).load_matches())
    assert len(rows) == 2
    assert rows[0].match_date == date(2026, 8, 15)
    assert rows[0].home_goals == 2
    assert rows[1].home_goals is None
    assert summarize_matches(rows)["matches_finished"] == 1

def test_rejects_duplicate_fixture():
    row = Match(date(2026, 8, 15), "Arsenal", "Chelsea", 2, 1, "E0", "test")
    with pytest.raises(ValueError, match="Duplicate fixture"):
        validate_matches([row, row])

def test_rejects_one_sided_result():
    row = Match(date(2026, 8, 15), "Arsenal", "Chelsea", 2, None)
    with pytest.raises(ValueError, match="both goal values"):
        validate_matches([row])
