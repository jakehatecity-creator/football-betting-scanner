"""Fetch one day's fixtures and save normalized records locally."""
import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from football_engine.providers.api_football import ApiFootballFixtureProvider

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--date", default=datetime.now(ZoneInfo("Europe/Sofia")).date().isoformat())
    parser.add_argument("--timezone", default="Europe/Sofia")
    parser.add_argument("--output", default="output/api_football_fixtures.json")
    args = parser.parse_args()

    matches = ApiFootballFixtureProvider().load_fixtures(date=args.date, timezone=args.timezone)
    payload = {
        "provider": "api-football",
        "fetched_at": datetime.now(timezone.utc).isoformat(),
        "query": {"date": args.date, "timezone": args.timezone},
        "matches": [
            {
                "match_date": row.match_date.isoformat(),
                "home_team": row.home_team,
                "away_team": row.away_team,
                "home_goals": row.home_goals,
                "away_goals": row.away_goals,
                "competition": row.competition,
                "source": row.source,
            }
            for row in matches
        ],
    }
    destination = Path(args.output)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Saved {len(matches)} fixtures to {destination}")

if __name__ == "__main__":
    main()
