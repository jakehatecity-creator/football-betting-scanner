"""Adapter for the public football-data.co.uk CSV format.

Reads a local CSV export. It does not scrape websites or make network requests.
"""
import csv
from datetime import datetime
from pathlib import Path
from typing import Iterator
from football_engine.domain import Match

class FootballDataCsvProvider:
    name = "football-data-csv"

    def __init__(self, path: str | Path):
        self.path = Path(path)

    @staticmethod
    def _parse_date(raw: str):
        raw = (raw or "").strip()
        for fmt in ("%d/%m/%y", "%d/%m/%Y", "%Y-%m-%d"):
            try:
                return datetime.strptime(raw, fmt).date()
            except ValueError:
                continue
        raise ValueError(f"Unsupported match date: {raw!r}")

    @staticmethod
    def _optional_int(raw: str):
        value = (raw or "").strip()
        if not value:
            return None
        try:
            number = int(value)
        except ValueError as exc:
            raise ValueError(f"Expected integer score, got {raw!r}") from exc
        if number < 0:
            raise ValueError(f"Goals cannot be negative: {number}")
        return number

    def load_matches(self) -> Iterator[Match]:
        if not self.path.is_file():
            raise FileNotFoundError(self.path)
        with self.path.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            required = {"Date", "HomeTeam", "AwayTeam"}
            missing = required.difference(reader.fieldnames or [])
            if missing:
                raise ValueError(f"Missing required CSV columns: {', '.join(sorted(missing))}")
            for line_number, row in enumerate(reader, start=2):
                try:
                    home = (row.get("HomeTeam") or "").strip()
                    away = (row.get("AwayTeam") or "").strip()
                    if not home or not away:
                        raise ValueError("HomeTeam and AwayTeam must be non-empty")
                    if home.casefold() == away.casefold():
                        raise ValueError("A team cannot play itself")
                    yield Match(
                        match_date=self._parse_date(row.get("Date", "")),
                        home_team=home,
                        away_team=away,
                        home_goals=self._optional_int(row.get("FTHG", "")),
                        away_goals=self._optional_int(row.get("FTAG", "")),
                        competition=(row.get("Div") or "").strip() or None,
                        source=self.name,
                    )
                except ValueError as exc:
                    raise ValueError(f"CSV line {line_number}: {exc}") from exc
