"""Small deterministic ingestion pipeline."""
from collections import Counter
from typing import Iterable
from football_engine.domain import Match

def validate_matches(matches: Iterable[Match]) -> list[Match]:
    """Validate normalized records and reject duplicate fixture keys."""
    accepted = list(matches)
    seen = set()
    for match in accepted:
        key = (match.match_date, match.home_team.casefold(), match.away_team.casefold(), match.competition)
        if key in seen:
            raise ValueError(f"Duplicate fixture: {match.match_date} {match.home_team} - {match.away_team}")
        seen.add(key)
        if (match.home_goals is None) != (match.away_goals is None):
            raise ValueError("A result must contain both goal values or neither")
    return accepted

def summarize_matches(matches: Iterable[Match]) -> dict:
    rows = validate_matches(matches)
    finished = [row for row in rows if row.is_finished]
    return {
        "matches_total": len(rows),
        "matches_finished": len(finished),
        "matches_upcoming_or_unknown": len(rows) - len(finished),
        "competitions": dict(Counter(row.competition or "unknown" for row in rows)),
        "sources": dict(Counter(row.source for row in rows)),
    }
