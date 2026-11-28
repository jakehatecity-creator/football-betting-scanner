#!/usr/bin/env python3
"""Backfill current-season fixtures/results for all discovered competitions.

Each league-season needs one fixtures request. Progress and fixture IDs are
persisted so GitHub Actions can resume on the next run without re-downloading
already imported league seasons.
"""
from __future__ import annotations

import csv
import json
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "output"
OUT.mkdir(exist_ok=True)
COMPLETED_STATUSES = {"FT", "AET", "PEN", "AWD", "WO"}
UPCOMING_STATUSES = {"NS", "TBD"}


def read_csv_rows(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open("r", newline="", encoding="utf-8-sig") as file:
        return list(csv.DictReader(file))


def write_csv_rows(path: Path, rows: list[dict], fields: list[str]) -> None:
    with path.open("w", newline="", encoding="utf-8-sig") as file:
        writer = csv.DictWriter(file, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def read_json(path: Path, default: dict) -> dict:
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def save_json(path: Path, value: dict) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


FIXTURE_FIELDS = [
    "fixture_id", "league_id", "league_name", "country", "competition_group",
    "category", "season", "season_start", "season_end", "match_date",
    "kickoff_utc", "timestamp", "round", "status", "status_long", "elapsed",
    "home_team_id", "home_team", "away_team_id", "away_team",
    "home_goals", "away_goals", "halftime_home_goals", "halftime_away_goals",
    "fulltime_home_goals", "fulltime_away_goals", "extratime_home_goals",
    "extratime_away_goals", "penalty_home_goals", "penalty_away_goals",
    "venue_id", "venue", "city", "referee", "statistics_fixtures_available",
    "statistics_players_available", "events_available", "lineups_available",
    "is_completed", "is_upcoming",
    "source",
]


def _date_part(value) -> str:
    return str(value or "")[:10]


def normalize_fixture(item: dict, league: dict) -> dict | None:
    fixture = item.get("fixture") or {}
    teams = item.get("teams") or {}
    goals = item.get("goals") or {}
    score = item.get("score") or {}
    home = teams.get("home") or {}
    away = teams.get("away") or {}
    fixture_date = _date_part(fixture.get("date"))
    season_start = _date_part(league.get("season_start"))

    # The current season's API start date is the lower bound for all core history.
    if not fixture_date or (season_start and fixture_date < season_start):
        return None
    status_obj = fixture.get("status") or {}
    status = str(status_obj.get("short") or "")
    is_completed = status in COMPLETED_STATUSES
    is_upcoming = status in UPCOMING_STATUSES
    halftime = score.get("halftime") or {}
    fulltime = score.get("fulltime") or {}
    extratime = score.get("extratime") or {}
    penalty = score.get("penalty") or {}
    venue = fixture.get("venue") or {}
    return {
        "fixture_id": fixture.get("id"),
        "league_id": league.get("league_id"),
        "league_name": league.get("league_name", ""),
        "country": league.get("country", ""),
        "competition_group": league.get("group", "C"),
        "category": league.get("category", "men"),
        "season": league.get("season", ""),
        "season_start": season_start,
        "season_end": _date_part(league.get("season_end")),
        "match_date": fixture_date,
        "kickoff_utc": fixture.get("date", ""),
        "timestamp": fixture.get("timestamp", ""),
        "round": (item.get("league") or {}).get("round", ""),
        "status": status,
        "status_long": status_obj.get("long", ""),
        "elapsed": status_obj.get("elapsed", ""),
        "home_team_id": home.get("id", ""),
        "home_team": home.get("name", ""),
        "away_team_id": away.get("id", ""),
        "away_team": away.get("name", ""),
        "home_goals": goals.get("home") if goals.get("home") is not None else "",
        "away_goals": goals.get("away") if goals.get("away") is not None else "",
        "halftime_home_goals": halftime.get("home") if halftime.get("home") is not None else "",
        "halftime_away_goals": halftime.get("away") if halftime.get("away") is not None else "",
        "fulltime_home_goals": fulltime.get("home") if fulltime.get("home") is not None else "",
        "fulltime_away_goals": fulltime.get("away") if fulltime.get("away") is not None else "",
        "extratime_home_goals": extratime.get("home") if extratime.get("home") is not None else "",
        "extratime_away_goals": extratime.get("away") if extratime.get("away") is not None else "",
        "penalty_home_goals": penalty.get("home") if penalty.get("home") is not None else "",
        "penalty_away_goals": penalty.get("away") if penalty.get("away") is not None else "",
        "venue_id": venue.get("id", ""),
        "venue": venue.get("name", ""),
        "city": venue.get("city", ""),
        "referee": fixture.get("referee", ""),
        "statistics_fixtures_available": str(league.get("fixture_statistics_available", "")).lower(),
        "statistics_players_available": str(league.get("player_statistics_available", "")).lower(),
        "events_available": str(league.get("events_available", "")).lower(),
        "lineups_available": str(league.get("lineups_available", "")).lower(),
        "is_completed": str(is_completed).lower(),
        "is_upcoming": str(is_upcoming).lower(),
        "source": "API-Football",
    }


def sync_fixture_lists(client, max_requests: int | None = None) -> dict:
    """Download all current-season fixture lists in group/category priority order."""
    catalogue_path = OUT / "league_database.csv"
    catalogue = read_csv_rows(catalogue_path)
    if not catalogue:
        return {"requests_used": 0, "league_seasons_synced": 0,
                "remaining_league_seasons": 0, "errors": ["League catalogue is empty."]}

    state_path = OUT / "fixture_sync_state.json"
    state = read_json(state_path, {"synced": {}, "completed_at": None})
    synced = state.setdefault("synced", {})
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    all_rows = {str(r.get("fixture_id")): r for r in read_csv_rows(OUT / "fixtures.csv") if r.get("fixture_id")}
    errors = []
    request_start = client.requests_used
    limit = max_requests if max_requests is not None else client.daily_budget

    ordered = sorted(
        catalogue,
        key=lambda r: (r.get("group", "C"), r.get("category", "men"),
                       r.get("country", ""), r.get("league_name", "")),
    )
    for league in ordered:
        league_id, season = str(league.get("league_id", "")), str(league.get("season", ""))
        if not league_id or not season:
            continue
        key = f"{league_id}:{season}"
        if key in synced:
            continue
        if client.requests_used - request_start >= limit:
            break
        if not league.get("season_start"):
            errors.append(f"{key}: current season start date is missing; not imported.")
            synced[key] = {"status": "skipped_missing_season_start", "synced_at": now}
            continue
        try:
            payload = client.get("fixtures", {"league": league_id, "season": season})
            response = payload.get("response") or []
            for item in response:
                row = normalize_fixture(item, league)
                if row and row.get("fixture_id") is not None:
                    all_rows[str(row["fixture_id"])] = row
            synced[key] = {
                "status": "synced",
                "synced_at": now,
                "fixture_count": len(response),
                "retained_fixture_count": sum(
                    1 for row in all_rows.values()
                    if str(row.get("league_id")) == league_id and str(row.get("season")) == season
                ),
            }
        except Exception as exc:
            errors.append(f"{key}: {exc}")
            # Failed requests remain eligible for retry next run.
            continue
        save_json(state_path, state)

    rows = list(all_rows.values())
    rows.sort(key=lambda r: (r.get("match_date", ""), r.get("league_name", ""), r.get("home_team", "")))
    write_csv_rows(OUT / "fixtures.csv", rows, FIXTURE_FIELDS)
    historical = [r for r in rows if r.get("is_completed") == "true"]
    upcoming = [r for r in rows if r.get("is_upcoming") == "true"]
    write_csv_rows(OUT / "historical_fixtures.csv", historical, FIXTURE_FIELDS)
    write_csv_rows(OUT / "upcoming_fixtures.csv", upcoming, FIXTURE_FIELDS)

    remaining = sum(
        1 for league in ordered
        if f"{league.get('league_id')}:{league.get('season')}" not in synced
    )
    state["completed_at"] = now if remaining == 0 else None
    save_json(state_path, state)
    return {
        "requests_used": client.requests_used - request_start,
        "league_seasons_synced_total": sum(1 for v in synced.values() if v.get("status") == "synced"),
        "remaining_league_seasons": remaining,
        "fixtures_total": len(rows),
        "completed_fixtures": len(historical),
        "upcoming_fixtures": len(upcoming),
        "errors": errors[:20],
    }
