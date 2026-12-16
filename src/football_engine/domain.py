"""Canonical domain objects for the football analytics engine."""
from dataclasses import dataclass
from datetime import date
from typing import Optional

@dataclass(frozen=True, slots=True)
class Match:
    """A normalized football match; unknown values remain None, never zero."""
    match_date: date
    home_team: str
    away_team: str
    home_goals: Optional[int] = None
    away_goals: Optional[int] = None
    competition: Optional[str] = None
    source: str = "unknown"

    @property
    def is_finished(self) -> bool:
        return self.home_goals is not None and self.away_goals is not None
