#!/usr/bin/env python3
"""Resumable current-season fixture import with a rotating recent-form refresh."""
from __future__ import annotations

import csv
import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "output"
OUT.mkdir(exist_ok=True)
COMPLETED_STATUSES = {"FT", "AET", "PEN", "AWD", "WO"}
UPCOMING_STATUSES = {"NS", "TBD"}
DEFAULT_REFRESH_REQUESTS = 15
REFRESH_DAYS_AHEAD = 14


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
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            pass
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
    "is_completed", "is_upcoming", "source",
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

    # Core history is deliberately restricted to the API's current-season start.
    if not fixture_date or (season_start and fixture_date < season_start):
        return None

    status_obj = fixture.get("status") or {}
    status = str(status_obj.get("short") or "").upper()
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
        "is_completed": str(status in COMPLETED_STATUSES).lower(),
        "is_upcoming": str(status in UPCOMING_STATUSES).lower(),
        "source": "API-Football",
    }


def _row_key(row: dict) -> str:
    return str(row.get("fixture_id", ""))


def _merge_fixtures(existing: dict[str, dict], response: list[dict], league: dict) -> int:
    added_or_updated = 0
    for item in response:
        row = normalize_fixture(item, league)
        if row and row.get("fixture_id") is not None:
            existing[_row_key(row)] = row
            added_or_updated += 1
    return added_or_updated


def _persist_fixture_snapshot(all_rows: dict[str, dict]) -> None:
    rows = list(all_rows.values())
    rows.sort(key=lambda row: (
        row.get("match_date", ""),
        row.get("league_name", ""),
        row.get("home_team", ""),
    ))
    write_csv_rows(OUT / "fixtures.csv", rows, FIXTURE_FIELDS)


def _ordered_catalogue(catalogue: list[dict]) -> list[dict]:
    group_order = {"A": 0, "B": 1, "C": 2}
    return sorted(
        catalogue,
        key=lambda row: (
            group_order.get(row.get("group", "C"), 3),
            row.get("category", "men"),
            row.get("country", ""),
            row.get("league_name", ""),
        ),
    )


def sync_fixture_lists(
    client,
    max_requests: int | None = None,
    refresh_budget: int = DEFAULT_REFRESH_REQUESTS,
) -> dict:
    """Backfill each current league-season and rotate full-season refreshes.

    Each daily refresh re-fetches the whole current season for a limited number
    of leagues, plus 14 days of scheduled fixtures ahead. This also catches
    postponed/rescheduled matches whose original dates are no longer recent.
    """
    catalogue = read_csv_rows(OUT / "league_database.csv")
    if not catalogue:
        return {
            "requests_used": 0,
            "league_seasons_synced_total": 0,
            "remaining_league_seasons": 0,
            "errors": ["League catalogue is empty."],
        }

    state_path = OUT / "fixture_sync_state.json"
    state = read_json(state_path, {"synced": {}, "refresh_cursor": 0})
    synced = state.setdefault("synced", {})
    now = datetime.now(timezone.utc)
    today = now.date()
    ordered = _ordered_catalogue(catalogue)
    valid_keys = {
        f'{row.get("league_id")}:{row.get("season")}'
        for row in ordered if row.get("league_id") and row.get("season")
    }

    # Keep only fixtures that belong to a currently discovered season.
    all_rows = {
        _row_key(row): row
        for row in read_csv_rows(OUT / "fixtures.csv")
        if _row_key(row) and f'{row.get("league_id")}:{row.get("season")}' in valid_keys
    }

    request_start = client.requests_used
    # Drop state for leagues no longer in the current API catalogue.
    for stale_key in list(synced):
        if stale_key not in valid_keys:
            synced.pop(stale_key, None)

    total_budget = (
        max(0, min(max_requests, client.daily_budget - request_start))
        if max_requests is not None
        else max(0, client.daily_budget - request_start)
    )
    rolling_to = (today + timedelta(days=REFRESH_DAYS_AHEAD)).isoformat()
    refresh_capacity = sum(
        1 for league in ordered
        if synced.get(f'{league.get("league_id")}:{league.get("season")}', {}).get("status") == "synced"
        and synced.get(f'{league.get("league_id")}:{league.get("season")}', {}).get("last_window_refresh_date") != today.isoformat()
        and league.get("season_start")
        and _date_part(league.get("season_start")) <= rolling_to
    )
    refresh_slots = min(max(0, refresh_budget), total_budget, refresh_capacity)
    initial_slots = max(0, total_budget - refresh_slots)
    errors = []
    initial_synced_today = 0
    skipped_missing_start = 0

    # Phase 1: complete one-shot season fixture lists before spending the refresh reserve.
    for league in ordered:
        league_id = str(league.get("league_id", ""))
        season = str(league.get("season", ""))
        if not league_id or not season:
            continue
        key = f"{league_id}:{season}"
        record = synced.get(key, {})
        if record.get("status") == "synced":
            continue
        if record.get("status") == "skipped_missing_season_start":
            # Reconsider a previously skipped league when the API starts
            # publishing its current-season start date.
            if league.get("season_start"):
                synced.pop(key, None)
                record = {}
            else:
                continue
        if record.get("status") == "initial_error":
            last_attempt_at = record.get("last_attempt_at")
            try:
                elapsed = (
                    now - datetime.fromisoformat(last_attempt_at)
                ).total_seconds() if last_attempt_at else float("inf")
            except ValueError:
                elapsed = float("inf")
            if elapsed < 24 * 3600:
                continue
            if int(record.get("attempts", 0) or 0) >= 3 and elapsed < 7 * 86400:
                continue
        available_now = max(0, client.daily_budget - request_start)
        if client.requests_used - request_start >= min(initial_slots, available_now):
            break
        if not league.get("season_start"):
            synced[key] = {
                "status": "skipped_missing_season_start",
                "synced_at": now.isoformat(timespec="seconds"),
            }
            skipped_missing_start += 1
            save_json(state_path, state)
            continue
        try:
            payload = client.get("fixtures", {"league": league_id, "season": season})
            response = payload.get("response") or []
            affected = _merge_fixtures(all_rows, response, league)
            synced[key] = {
                "status": "synced",
                "synced_at": now.isoformat(timespec="seconds"),
                "initial_fixture_count": len(response),
                "retained_fixture_count": sum(
                    1 for row in all_rows.values()
                    if str(row.get("league_id")) == league_id
                    and str(row.get("season")) == season
                ),
                # The full-season import already refreshed this league today.
                "last_window_refresh_date": today.isoformat(),
            }
            initial_synced_today += 1
            save_json(state_path, state)
            _persist_fixture_snapshot(all_rows)
        except Exception as exc:
            previous = synced.get(key, {})
            attempts = int(previous.get("attempts", 0) or 0)
            last_attempt_at = previous.get("last_attempt_at")
            try:
                elapsed = (
                    now - datetime.fromisoformat(last_attempt_at)
                ).total_seconds() if last_attempt_at else float("inf")
            except ValueError:
                elapsed = float("inf")
            if elapsed >= 7 * 86400:
                attempts = 0
            attempts += 1
            synced[key] = {
                "status": "initial_error",
                "attempts": attempts,
                "last_attempt_at": now.isoformat(timespec="seconds"),
                "last_error": str(exc)[:500],
            }
            save_json(state_path, state)
            errors.append(f"{key} initial import: {exc}")

    # Phase 2: rotate through all discovered seasons and refresh recent/pending fixtures.
    refresh_candidates = [
        league for league in ordered
        if f'{league.get("league_id")}:{league.get("season")}' in synced
        and synced[f'{league.get("league_id")}:{league.get("season")}'].get("status") == "synced"
        and synced[f'{league.get("league_id")}:{league.get("season")}'].get("last_window_refresh_date") != today.isoformat()
        and league.get("season_start")
    ]
    refresh_done = 0
    refresh_attempts = 0
    if refresh_candidates and refresh_slots:
        cursor = int(state.get("refresh_cursor", 0)) % len(refresh_candidates)
        rotated = refresh_candidates[cursor:] + refresh_candidates[:cursor]
        to_date = rolling_to

        for league in rotated:
            if refresh_attempts >= refresh_slots:
                break
            if client.requests_used >= client.daily_budget:
                break
            key = f'{league.get("league_id")}:{league.get("season")}'
            window_from = _date_part(league.get("season_start"))
            if window_from > to_date:
                continue
            refresh_attempts += 1
            try:
                payload = client.get("fixtures", {
                    "league": league["league_id"],
                    "season": league["season"],
                    "from": window_from,
                    "to": to_date,
                })
                response = payload.get("response") or []
                _merge_fixtures(all_rows, response, league)
                synced[key]["last_window_refresh_date"] = today.isoformat()
                synced[key]["last_window_refresh_at"] = now.isoformat(timespec="seconds")
                synced[key]["window_fixture_count"] = len(response)
                refresh_done += 1
                save_json(state_path, state)
                _persist_fixture_snapshot(all_rows)
            except Exception as exc:
                errors.append(f"{key} recent refresh: {exc}")
        state["refresh_cursor"] = (cursor + refresh_attempts) % len(refresh_candidates)

    rows = list(all_rows.values())
    rows.sort(key=lambda row: (
        row.get("match_date", ""),
        row.get("league_name", ""),
        row.get("home_team", ""),
    ))
    write_csv_rows(OUT / "fixtures.csv", rows, FIXTURE_FIELDS)
    historical = [row for row in rows if row.get("is_completed") == "true"]
    upcoming = [row for row in rows if row.get("is_upcoming") == "true"]
    write_csv_rows(OUT / "historical_fixtures.csv", historical, FIXTURE_FIELDS)
    write_csv_rows(OUT / "upcoming_fixtures.csv", upcoming, FIXTURE_FIELDS)

    remaining = sum(
        1 for league in ordered
        if synced.get(f'{league.get("league_id")}:{league.get("season")}', {}).get("status")
        not in {"synced", "skipped_missing_season_start"}
    )
    state["completed_at"] = now.isoformat(timespec="seconds") if remaining == 0 else None
    save_json(state_path, state)

    return {
        "requests_used": client.requests_used - request_start,
        "initial_league_seasons_synced_today": initial_synced_today,
        "league_seasons_synced_total": sum(
            1 for value in synced.values() if value.get("status") == "synced"
        ),
        "remaining_league_seasons": remaining,
        "recent_refreshes_today": refresh_done,
        "refresh_cursor": state.get("refresh_cursor", 0),
        "fixtures_total": len(rows),
        "completed_fixtures": len(historical),
        "upcoming_fixtures": len(upcoming),
        "skipped_missing_season_start": skipped_missing_start,
        "errors": errors[:20],
    }
