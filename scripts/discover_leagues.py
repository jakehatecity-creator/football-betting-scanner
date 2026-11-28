#!/usr/bin/env python3
"""Resumable API-Football league discovery for the enrichment pipeline.

Uses only the standard library. The catalogue is refreshed incrementally and
stored in output/ so GitHub Actions can resume on the next scheduled run.
"""
from __future__ import annotations

import csv
import json
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "output"
OUT.mkdir(exist_ok=True)
BASE_URL = "https://v3.football.api-sports.io"
USER_AGENT = "FootballBettingAnalytics/4.0"
DEFAULT_DAILY_BUDGET = 80  # Keep a buffer for the legacy odds scan (max ~9 calls).
MIN_REQUEST_INTERVAL_SECONDS = 6.2
WOMEN_MARKERS = (
    "women", "woman", "female", "femen", "feminin", "femmin", "frauen", "damen",
    "damallsvenskan", "dames", "ladies", "w-league", "super league women",
    "女子", "femenina", "feminino", "femenil", "nwsl", "nadeshiko",
    "liga f", "women's",
)
YOUTH_MARKERS = (
    "youth", "junior", "juvenil", "juniores", "sub-", "under ", "academy",
    "premier league 2", "revelacao", "revelación", "primavera",
    "nachwuchs", "development league",
)
RESERVE_MARKERS = (
    "reserve", "reserves", "second team", "b team", "team b",
    "ii team", "team ii", "u23 reserve", "reserva", "reserve team",
)


def classify_competition(name: str, country: str = "") -> str:
    """Best-effort category classifier; preserve the API's original label too."""
    value = f"{name} {country}".casefold()
    if any(marker in value for marker in WOMEN_MARKERS) or name.casefold().strip() == "f league":
        return "women"
    if re.search(r"\b(?:u|o)\s?-?\s?\d{2}\b", value) or any(m in value for m in YOUTH_MARKERS):
        return "youth"
    if any(marker in value for marker in RESERVE_MARKERS):
        return "reserve"
    return "men"


def classify_quality(coverage: dict) -> tuple[str, int]:
    """Prioritize actual match-data coverage; odds/injuries alone cannot make A."""
    fixtures = coverage.get("fixtures") or {}
    core = {
        "events": bool(fixtures.get("events")),
        "lineups": bool(fixtures.get("lineups")),
        "statistics_fixtures": bool(fixtures.get("statistics_fixtures")),
        "statistics_players": bool(fixtures.get("statistics_players")),
    }
    score = sum(core.values()) + sum(bool(coverage.get(key)) for key in (
        "predictions", "odds", "standings", "players", "injuries"
    ))
    core_count = sum(core.values())
    if core["statistics_fixtures"] and core["events"] and core["lineups"] and core["statistics_players"]:
        return "A", score
    if core_count >= 2 or core["statistics_fixtures"]:
        return "B", score
    return "C", score


class ApiFootballClient:
    def __init__(self, daily_budget: int):
        self.api_key = os.getenv("API_FOOTBALL_KEY", "").strip()
        self.daily_budget = max(0, int(daily_budget))
        self.requests_used = 0
        self.last_request_at = None
        self.server_daily_remaining: int | None = None

    def apply_rate_limit_headers(self, headers) -> None:
        """Reduce the local allowance when API-Football reports less quota left."""
        value = headers.get("x-ratelimit-requests-remaining")
        if value is None:
            return
        try:
            remaining = max(0, int(value))
        except (TypeError, ValueError):
            return
        self.server_daily_remaining = remaining
        # requests_used includes the response whose headers are being processed.
        self.daily_budget = min(self.daily_budget, self.requests_used + remaining)

    def get(self, endpoint: str, params: dict) -> dict:
        if self.requests_used >= self.daily_budget:
            raise RuntimeError("Daily enrichment request budget reached.")
        if not self.api_key:
            raise RuntimeError("API_FOOTBALL_KEY is missing from the environment.")
        if self.last_request_at is not None:
            elapsed = time.monotonic() - self.last_request_at
            if elapsed < MIN_REQUEST_INTERVAL_SECONDS:
                time.sleep(MIN_REQUEST_INTERVAL_SECONDS - elapsed)
        query = urlencode(params)
        request = Request(
            f"{BASE_URL}/{endpoint.lstrip('/')}?{query}",
            headers={"x-apisports-key": self.api_key, "User-Agent": USER_AGENT},
        )
        self.requests_used += 1
        self.last_request_at = time.monotonic()
        try:
            with urlopen(request, timeout=30) as response:
                self.apply_rate_limit_headers(response.headers)
                payload = json.loads(response.read().decode("utf-8", errors="replace"))
        except (HTTPError, URLError, TimeoutError) as exc:
            raise RuntimeError(f"API-Football request failed: {exc}") from exc
        if payload.get("errors"):
            raise RuntimeError(json.dumps(payload["errors"], ensure_ascii=False))
        return payload


def load_state(path: Path) -> dict:
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            pass
    return {
        "next_page": 1,
        "total_pages": None,
        "leagues": {},
        "refresh_leagues": {},
        "completed_at": None,
        "refresh_in_progress": False,
    }


def save_json(path: Path, payload: dict) -> None:
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def write_league_csv(path: Path, leagues: list[dict]) -> None:
    fields = [
        "league_id", "league_name", "country", "country_code", "league_type",
        "category", "season", "season_start", "season_end", "group", "coverage_score",
        "events_available", "lineups_available", "fixture_statistics_available",
        "player_statistics_available", "predictions_available", "odds_available",
        "standings_available", "players_available", "injuries_available",
    ]
    with path.open("w", newline="", encoding="utf-8-sig") as file:
        writer = csv.DictWriter(file, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(leagues)


def discover(client: ApiFootballClient | None = None, daily_budget: int | None = None) -> dict:
    requested_budget = (
        daily_budget if daily_budget is not None
        else int(os.getenv("API_ENRICHMENT_DAILY_BUDGET", DEFAULT_DAILY_BUDGET))
    )
    client = client or ApiFootballClient(requested_budget)
    request_start = client.requests_used
    budget = max(0, min(requested_budget, client.daily_budget - request_start))
    state_path = OUT / "league_discovery_state.json"
    state = load_state(state_path)
    now = datetime.now(timezone.utc)

    # Revisit a completed catalogue weekly. Clear the old season catalogue once,
    # then persist the in-progress marker so pagination can resume on later days.
    completed_at = state.get("completed_at")
    refresh_due = False
    if completed_at:
        try:
            last = datetime.fromisoformat(completed_at)
            refresh_due = (now - last).total_seconds() >= 7 * 86400
        except ValueError:
            refresh_due = True
    if refresh_due and not state.get("refresh_in_progress"):
        state["refresh_leagues"] = {}
        state["next_page"] = 1
        state["total_pages"] = None
        state["refresh_in_progress"] = True
        state["completed_at"] = None
    if state.get("completed_at") and not refresh_due:
        leagues = list(state.get("leagues", {}).values())
        write_league_csv(OUT / "league_database.csv", leagues)
        status = {
            "generated_utc": now.isoformat(timespec="seconds"),
            "catalogue_complete": True,
            "refresh_due": False,
            "league_count": len(leagues),
            "requests_used": client.requests_used - request_start,
            "next_page": state.get("next_page", 1),
            "total_pages": state.get("total_pages"),
            "message": "Catalogue is current; weekly refresh is not due.",
        }
        save_json(OUT / "league_discovery_status.json", status)
        return status

    errors = []
    remaining_budget = min(
        budget, max(0, client.daily_budget - request_start)
    )
    if remaining_budget > 0:
        try:
            # The /leagues endpoint returns the active-season catalogue in one
            # response; the API does not expose a page parameter for this route.
            payload = client.get("leagues", {"current": "true"})
            response = payload.get("response") or []
            if not isinstance(response, list) or not response:
                raise RuntimeError("API returned no active leagues; retaining the last complete catalogue.")

            downloaded = {}
            for item in response:
                league = item.get("league") or {}
                country = item.get("country") or {}
                seasons = item.get("seasons") or []
                current = next((s for s in seasons if s.get("current")), None)
                if not current:
                    continue
                coverage = current.get("coverage") or {}
                group, score = classify_quality(coverage)
                league_id = league.get("id")
                if league_id is None:
                    continue
                fixture_coverage = coverage.get("fixtures") or {}
                downloaded[str(league_id)] = {
                    "league_id": league_id,
                    "league_name": league.get("name", ""),
                    "country": country.get("name", ""),
                    "country_code": country.get("code", ""),
                    "league_type": league.get("type", ""),
                    "category": classify_competition(
                        league.get("name", ""), country.get("name", "")
                    ),
                    "season": current.get("year", ""),
                    "season_start": current.get("start", ""),
                    "season_end": current.get("end", ""),
                    "group": group,
                    "coverage_score": score,
                    "events_available": bool(fixture_coverage.get("events")),
                    "lineups_available": bool(fixture_coverage.get("lineups")),
                    "fixture_statistics_available": bool(
                        fixture_coverage.get("statistics_fixtures")
                    ),
                    "player_statistics_available": bool(
                        fixture_coverage.get("statistics_players")
                    ),
                    "predictions_available": bool(coverage.get("predictions")),
                    "odds_available": bool(coverage.get("odds")),
                    "standings_available": bool(coverage.get("standings")),
                    "players_available": bool(coverage.get("players")),
                    "injuries_available": bool(coverage.get("injuries")),
                }

            if not downloaded:
                raise RuntimeError("API response contained no competitions with an active season.")

            if state.get("refresh_in_progress"):
                state["leagues"] = downloaded
                state.pop("refresh_leagues", None)
            else:
                state["leagues"] = downloaded
            state["completed_at"] = now.isoformat(timespec="seconds")
            state["refresh_in_progress"] = False
            state["next_page"] = 1
            state["total_pages"] = 1
            save_json(state_path, state)
        except Exception as exc:
            errors.append(f"league catalogue: {exc}")
    else:
        errors.append("league catalogue: daily request budget exhausted; retaining the last complete catalogue.")

    leagues = list(state.get("leagues", {}).values())
    leagues.sort(key=lambda x: (x["group"], x["category"], x["country"], x["league_name"]))
    save_json(state_path, state)
    write_league_csv(OUT / "league_database.csv", leagues)

    catalogue_is_usable = bool(state.get("completed_at")) or bool(
        state.get("refresh_in_progress") and state.get("leagues")
    )
    status = {
        "generated_utc": now.isoformat(timespec="seconds"),
        "catalogue_complete": catalogue_is_usable,
        "refresh_due": refresh_due,
        "league_count": len(leagues),
        "group_counts": {g: sum(x["group"] == g for x in leagues) for g in ("A", "B", "C")},
        "category_counts": {
            c: sum(x["category"] == c for x in leagues)
            for c in ("men", "women", "youth", "reserve")
        },
        "requests_used": client.requests_used - request_start,
        "next_page": state.get("next_page"),
        "total_pages": state.get("total_pages"),
        "errors": errors,
        "refresh_in_progress": bool(state.get("refresh_in_progress")),
        "note": "Coverage is season-specific and advertised availability does not guarantee every fixture contains every field. During weekly refresh, the last complete catalogue remains active until the replacement is fully downloaded.",
    }
    save_json(OUT / "league_discovery_status.json", status)
    return status


if __name__ == "__main__":
    result = discover()
    print(json.dumps(result, ensure_ascii=False, indent=2))
