#!/usr/bin/env python3
"""Batch-enrich completed matches and cache H2H for upcoming fixtures.

API-Football supports up to 20 fixture IDs in one /fixtures?ids= request.
The response can include events, lineups, fixture statistics and player stats,
so a single batch call can enrich as many as 20 matches.
"""
from __future__ import annotations

import csv
import json
import math
from datetime import datetime, timezone
from pathlib import Path

try:
    from .match_insights import generate_match_insights
except ImportError:  # Running the enrichment script directly from scripts/.
    from match_insights import generate_match_insights

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "output"
OUT.mkdir(exist_ok=True)
BATCH_SIZE = 20

STAT_MAP = {
    "Total Shots": "total_shots",
    "Shots on Goal": "shots_on_target",
    "Shots off Goal": "shots_off_target",
    "Shots insidebox": "shots_inside_box",
    "Shots outsidebox": "shots_outside_box",
    "Blocked Shots": "blocked_shots",
    "Fouls": "fouls",
    "Corner Kicks": "corners",
    "Offsides": "offsides",
    "Ball Possession": "possession_pct",
    "Yellow Cards": "yellow_cards",
    "Red Cards": "red_cards",
    "Goalkeeper Saves": "goalkeeper_saves",
    "Total passes": "total_passes",
    "Total Passes": "total_passes",
    "Passes accurate": "accurate_passes",
    "Passes %": "pass_accuracy_pct",
}

FIXTURE_META = [
    "fixture_id", "match_date", "league_id", "league_name", "season",
    "competition_group", "category", "home_team_id", "home_team",
    "away_team_id", "away_team",
]


def read_csv_rows(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open("r", newline="", encoding="utf-8-sig") as file:
        return list(csv.DictReader(file))


def write_csv_rows(path: Path, rows: list[dict], fields: list[str] | None = None) -> None:
    if fields is None:
        fields = []
        for row in rows:
            for key in row:
                if key not in fields:
                    fields.append(key)
    if not fields:
        fields = ["fixture_id"]
    with path.open("w", newline="", encoding="utf-8-sig") as file:
        writer = csv.DictWriter(file, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def read_state() -> dict:
    path = OUT / "match_details_state.json"
    if not path.exists():
        return {"processed_fixture_ids": {}, "h2h_pairs": {}, "failed_batches": {}}
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        value.setdefault("processed_fixture_ids", {})
        value.setdefault("h2h_pairs", {})
        value.setdefault("failed_batches", {})
        return value
    except (OSError, json.JSONDecodeError):
        return {"processed_fixture_ids": {}, "h2h_pairs": {}, "failed_batches": {}}


def save_state(state: dict) -> None:
    (OUT / "match_details_state.json").write_text(
        json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def _base(fixture: dict) -> dict:
    return {key: fixture.get(key, "") for key in FIXTURE_META}


def normalize_statistics(fixture: dict, fixture_info: dict) -> dict:
    result = _base(fixture_info)
    for side in ("home", "away"):
        for suffix in STAT_MAP.values():
            result[f"{side}_{suffix}"] = ""
    home_id = str(fixture_info.get("home_team_id", ""))
    away_id = str(fixture_info.get("away_team_id", ""))
    for team in fixture.get("statistics") or []:
        team_info = team.get("team") or {}
        team_id = str(team_info.get("id", ""))
        side = "home" if team_id == home_id else ("away" if team_id == away_id else "")
        if not side:
            continue
        for stat in team.get("statistics") or []:
            target = STAT_MAP.get(stat.get("type"))
            if not target:
                continue
            value = stat.get("value")
            if value is None:
                continue
            if isinstance(value, str):
                value = value.strip().replace("%", "")
            result[f"{side}_{target}"] = value
    return result


def normalize_events(fixture: dict, fixture_info: dict) -> list[dict]:
    rows = []
    for index, event in enumerate(fixture.get("events") or [], start=1):
        when = event.get("time") or {}
        team = event.get("team") or {}
        player = event.get("player") or {}
        assist = event.get("assist") or {}
        rows.append({
            **_base(fixture_info),
            "event_no": index,
            "minute": when.get("elapsed", ""),
            "extra_minute": when.get("extra", ""),
            "team_id": team.get("id", ""),
            "team": team.get("name", ""),
            "player_id": player.get("id", ""),
            "player": player.get("name", ""),
            "assist_id": assist.get("id", ""),
            "assist_player": assist.get("name", ""),
            "type": event.get("type", ""),
            "detail": event.get("detail", ""),
            "comments": event.get("comments", ""),
        })
    return rows


def normalize_lineups(fixture: dict, fixture_info: dict) -> list[dict]:
    rows = []
    for lineup in fixture.get("lineups") or []:
        team = lineup.get("team") or {}
        coach = lineup.get("coach") or {}
        start_xi = lineup.get("startXI") or []
        substitutes = lineup.get("substitutes") or []
        rows.append({
            **_base(fixture_info),
            "team_id": team.get("id", ""),
            "team": team.get("name", ""),
            "formation": lineup.get("formation", ""),
            "coach_id": coach.get("id", ""),
            "coach": coach.get("name", ""),
            "starting_xi_json": json.dumps(start_xi, ensure_ascii=False),
            "substitutes_json": json.dumps(substitutes, ensure_ascii=False),
        })
    return rows


def _safe_int(value):
    try:
        return int(float(value)) if value not in ("", None) else None
    except (TypeError, ValueError):
        return None


def normalize_player_statistics(fixture: dict, fixture_info: dict) -> list[dict]:
    rows = []
    for team_entry in fixture.get("players") or []:
        team = team_entry.get("team") or {}
        for player_entry in team_entry.get("players") or []:
            player = player_entry.get("player") or {}
            stats_list = player_entry.get("statistics") or []
            stats = stats_list[0] if stats_list else {}
            games = stats.get("games") or {}
            shots = stats.get("shots") or {}
            goals = stats.get("goals") or {}
            passes = stats.get("passes") or {}
            tackles = stats.get("tackles") or {}
            duels = stats.get("duels") or {}
            dribbles = stats.get("dribbles") or {}
            fouls = stats.get("fouls") or {}
            cards = stats.get("cards") or {}
            penalties = stats.get("penalty") or {}
            duels_total = _safe_int(duels.get("total"))
            duels_won = _safe_int(duels.get("won"))
            duels_lost = (
                max(0, duels_total - duels_won)
                if duels_total is not None and duels_won is not None
                else ""
            )
            rows.append({
                **_base(fixture_info),
                "team_id": team.get("id", ""),
                "team": team.get("name", ""),
                "player_id": player.get("id", ""),
                "player": player.get("name", ""),
                "minutes": games.get("minutes", ""),
                "position": games.get("position", ""),
                "rating": games.get("rating", ""),
                "started": (
                    str(not bool(games.get("substitute"))).lower()
                    if games.get("substitute") is not None else ""
                ),
                "substitute": (
                    str(bool(games.get("substitute"))).lower()
                    if games.get("substitute") is not None else ""
                ),
                "shots_total": shots.get("total", ""),
                "shots_on_target": shots.get("on", ""),
                "goals": goals.get("total", ""),
                "assists": goals.get("assists", ""),
                "passes_total": passes.get("total", ""),
                "key_passes": passes.get("key", ""),
                "pass_accuracy": passes.get("accuracy", ""),
                "tackles_total": tackles.get("total", ""),
                "tackles_blocks": tackles.get("blocks", ""),
                "interceptions": tackles.get("interceptions", ""),
                "duels_total": duels_total if duels_total is not None else "",
                "duels_won": duels_won if duels_won is not None else "",
                "duels_lost": duels_lost,
                "dribble_attempts": dribbles.get("attempts", ""),
                "dribbles_successful": dribbles.get("success", ""),
                "dribbles_past_opponent": dribbles.get("past", ""),
                "fouls_drawn": fouls.get("drawn", ""),
                "fouls_committed": fouls.get("committed", ""),
                "yellow_cards": cards.get("yellow", ""),
                "red_cards": cards.get("red", ""),
                "penalties_won": penalties.get("won", ""),
                "penalties_committed": penalties.get("committed", ""),
                "penalties_scored": penalties.get("scored", ""),
                "penalties_missed": penalties.get("missed", ""),
                "penalties_saved": penalties.get("saved", ""),
            })
    return rows


def normalize_h2h_fixture(item: dict, pair_key: str) -> dict | None:
    fixture = item.get("fixture") or {}
    league = item.get("league") or {}
    teams = item.get("teams") or {}
    goals = item.get("goals") or {}
    home = teams.get("home") or {}
    away = teams.get("away") or {}
    status = (fixture.get("status") or {}).get("short", "")
    return {
        "fixture_id": fixture.get("id", ""),
        "match_date": str(fixture.get("date") or "")[:10],
        "league_id": league.get("id", ""),
        "league_name": league.get("name", ""),
        "season": league.get("season", ""),
        "home_team_id": home.get("id", ""),
        "home_team": home.get("name", ""),
        "away_team_id": away.get("id", ""),
        "away_team": away.get("name", ""),
        "home_goals": goals.get("home") if goals.get("home") is not None else "",
        "away_goals": goals.get("away") if goals.get("away") is not None else "",
        "status": status,
        "h2h_pair_key": pair_key,
        "source_scope": "H2H_LAST5_ALL_SEASONS",
    }


def _merge_rows(path: Path, new_rows: list[dict], key_fields: tuple[str, ...]) -> None:
    if not new_rows:
        if not path.exists():
            write_csv_rows(path, [], list(key_fields))
        return
    merged = {}
    for row in read_csv_rows(path):
        key = tuple(str(row.get(field, "")) for field in key_fields)
        merged[key] = row
    for row in new_rows:
        key = tuple(str(row.get(field, "")) for field in key_fields)
        if key not in merged:
            merged[key] = row
            continue
        # A partial or delayed API response must not erase previously collected
        # values. Only non-empty new fields replace cached values.
        merged[key] = {
            **merged[key],
            **{name: value for name, value in row.items() if value not in ("", None)},
        }
    rows = list(merged.values())
    rows.sort(key=lambda r: tuple(str(r.get(k, "")) for k in key_fields))
    write_csv_rows(path, rows)


def _fixture_order(row: dict) -> tuple:
    group_order = {"A": 0, "B": 1, "C": 2}
    return (
        group_order.get(row.get("competition_group", "C"), 3),
        row.get("match_date", ""),
        str(row.get("fixture_id", "")),
    )


def _match_detail_batch(client, rows: list[dict], state: dict) -> tuple[int, list[str]]:
    ids = [str(row["fixture_id"]) for row in rows]
    payload = client.get("fixtures", {"ids": "-".join(ids)})
    response = payload.get("response") or []
    response_by_id = {
        str((item.get("fixture") or {}).get("id")): item for item in response
        if (item.get("fixture") or {}).get("id") is not None
    }
    by_fixture = {str(r["fixture_id"]): r for r in rows}
    stats_rows, event_rows, lineup_rows, player_rows = [], [], [], []
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    processed = state.setdefault("processed_fixture_ids", {})
    processed_count = 0
    for fixture_id in ids:
        item = response_by_id.get(fixture_id)
        previous = processed.get(fixture_id, {})
        attempts = int(previous.get("attempts", 0) or 0) + 1
        if item is None:
            # Retry a missing API response a maximum of three daily attempts.
            processed[fixture_id] = {
                "status": "not_returned" if attempts < 3 else "not_returned_final",
                "attempts": attempts,
                "last_attempt_at": now,
            }
            continue
        info = by_fixture[fixture_id]
        stat_row = normalize_statistics(item, info)
        fixture_events = item.get("events")
        event_batch = normalize_events(item, info)
        if fixture_events is not None:
            event_card_counts = {
                "home": {"yellow": 0, "red": 0},
                "away": {"yellow": 0, "red": 0},
            }
            for event in event_batch:
                if str(event.get("type", "")).casefold() != "card":
                    continue
                detail = str(event.get("detail", "")).casefold()
                card_type = "yellow" if "yellow" in detail else (
                    "red" if "red" in detail else ""
                )
                if not card_type:
                    continue
                team_id = str(event.get("team_id", ""))
                side = "home" if team_id == str(info.get("home_team_id", "")) else (
                    "away" if team_id == str(info.get("away_team_id", "")) else ""
                )
                if side:
                    event_card_counts[side][card_type] += 1
            for side in ("home", "away"):
                for card_type in ("yellow", "red"):
                    field = f"{side}_{card_type}_cards"
                    if stat_row.get(field) in ("", None):
                        stat_row[field] = event_card_counts[side][card_type]
        stats_rows.append(stat_row)
        event_rows.extend(event_batch)
        lineup_rows.extend(normalize_lineups(item, info))
        player_rows.extend(normalize_player_statistics(item, info))
        processed_count += 1
        processed[fixture_id] = {
            "status": "processed",
            "attempts": attempts,
            "processed_at": now,
            "has_statistics": bool(item.get("statistics")),
            "has_events": bool(item.get("events")),
            "has_lineups": bool(item.get("lineups")),
            "has_player_statistics": bool(item.get("players")),
        }

    _merge_rows(OUT / "match_statistics.csv", stats_rows, ("fixture_id",))
    _merge_rows(OUT / "match_events.csv", event_rows, ("fixture_id", "event_no"))
    _merge_rows(OUT / "match_lineups.csv", lineup_rows, ("fixture_id", "team_id"))
    _merge_rows(OUT / "match_player_statistics.csv", player_rows, ("fixture_id", "player_id"))
    return processed_count, ids


def _sync_h2h(client, upcoming: list[dict], state: dict, max_requests: int) -> tuple[int, list[str]]:
    h2h_state = state.setdefault("h2h_pairs", {})
    existing = read_csv_rows(OUT / "h2h_fixtures.csv")
    merged = {str(r.get("fixture_id")): r for r in existing if r.get("fixture_id")}
    pairs = {}
    for fixture in upcoming:
        home_id = str(fixture.get("home_team_id", ""))
        away_id = str(fixture.get("away_team_id", ""))
        if not home_id or not away_id:
            continue
        pair_key = "-".join(sorted((home_id, away_id)))
        cached = h2h_state.get(pair_key, {})
        now = datetime.now(timezone.utc)
        synced_at = cached.get("synced_at")
        last_attempt_at = cached.get("last_attempt_at")
        cache_is_fresh = False
        retry_cooldown = False
        attempts = int(cached.get("attempts", 0) or 0)
        if synced_at and cached.get("status") == "synced":
            try:
                cache_is_fresh = (
                    now - datetime.fromisoformat(synced_at)
                ).total_seconds() < 7 * 86400
            except ValueError:
                cache_is_fresh = False
        if last_attempt_at and cached.get("status") == "error":
            try:
                retry_cooldown = (
                    now - datetime.fromisoformat(last_attempt_at)
                ).total_seconds() < 24 * 3600
            except ValueError:
                retry_cooldown = False
        retry_exhausted = False
        if cached.get("status") in {"error", "error_final"} and attempts >= 3:
            try:
                retry_exhausted = (
                    last_attempt_at is not None
                    and (now - datetime.fromisoformat(last_attempt_at)).total_seconds() < 7 * 86400
                )
            except ValueError:
                retry_exhausted = False
        if cache_is_fresh or retry_cooldown or retry_exhausted or pair_key in pairs:
            continue
        pairs[pair_key] = fixture
    ordered = sorted(pairs.items(), key=lambda item: _fixture_order(item[1]))
    errors = []
    requests_used = 0
    for pair_key, fixture in ordered[:max_requests]:
        if client.requests_used >= client.daily_budget:
            break
        requests_used += 1
        try:
            payload = client.get("fixtures/headtohead", {
                "h2h": f'{fixture["home_team_id"]}-{fixture["away_team_id"]}',
                "last": 5,
            })
            response = payload.get("response") or []
            for item in response:
                row = normalize_h2h_fixture(item, pair_key)
                if row and row.get("fixture_id"):
                    merged[str(row["fixture_id"])] = row
            h2h_state[pair_key] = {
                "status": "synced",
                "attempts": 0,
                "synced_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "matches_returned": len(response),
            }
        except Exception as exc:
            previous = h2h_state.get(pair_key, {})
            attempts = int(previous.get("attempts", 0) or 0)
            previous_attempt_at = previous.get("last_attempt_at")
            try:
                elapsed = (
                    datetime.now(timezone.utc) - datetime.fromisoformat(previous_attempt_at)
                ).total_seconds() if previous_attempt_at else float("inf")
            except ValueError:
                elapsed = float("inf")
            if elapsed >= 7 * 86400:
                attempts = 0
            attempts += 1
            h2h_state[pair_key] = {
                "status": "error" if attempts < 3 else "error_final",
                "attempts": attempts,
                "last_attempt_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "last_error": str(exc)[:500],
            }
            save_state(state)
            errors.append(f"{pair_key}: {exc}")
            continue
        write_csv_rows(
            OUT / "h2h_fixtures.csv",
            sorted(merged.values(), key=lambda r: (r.get("match_date", ""), str(r.get("fixture_id", "")))),
        )
        save_state(state)
    return requests_used, errors


def _team_token(team_id, team_name):
    if team_id not in ("", None):
        return "id:" + str(team_id)
    return "name:" + str(team_name or "").strip().casefold()


def build_insights() -> dict:
    upcoming = read_csv_rows(OUT / "upcoming_fixtures.csv")
    history = read_csv_rows(OUT / "historical_fixtures.csv")
    h2h = read_csv_rows(OUT / "h2h_fixtures.csv")
    stats_rows = read_csv_rows(OUT / "match_statistics.csv")
    player_rows = read_csv_rows(OUT / "match_player_statistics.csv")

    # Index once, then pass only the relevant team's recent matches and H2H
    # rows to the insight generator. This avoids scanning all league history
    # again for every upcoming fixture.
    team_history = {}
    pair_history = {}
    fixture_info_by_id = {}

    def add_to_index(index, key, row):
        if not key:
            return
        index.setdefault(key, {})[str(row.get("fixture_id", ""))] = row

    for row in history:
        fixture_id = str(row.get("fixture_id", ""))
        if not fixture_id:
            continue
        fixture_info_by_id[fixture_id] = row
        home_token = _team_token(row.get("home_team_id"), row.get("home_team"))
        away_token = _team_token(row.get("away_team_id"), row.get("away_team"))
        add_to_index(team_history, home_token, row)
        add_to_index(team_history, away_token, row)

    for row in history + h2h:
        fixture_id = str(row.get("fixture_id", ""))
        if not fixture_id:
            continue
        home_token = _team_token(row.get("home_team_id"), row.get("home_team"))
        away_token = _team_token(row.get("away_team_id"), row.get("away_team"))
        pair_key = "|".join(sorted((home_token, away_token)))
        add_to_index(pair_history, pair_key, row)

    stats_map = {
        str(row.get("fixture_id")): dict(row)
        for row in stats_rows if row.get("fixture_id")
    }

    # Aggregate duels only when every player who may have appeared has
    # duel coverage. A partial sum must never look like a team total.
    duel_groups = {}
    for player in player_rows:
        fixture_id = str(player.get("fixture_id", ""))
        fixture_info = fixture_info_by_id.get(fixture_id)
        if not fixture_info:
            continue
        team_id = str(player.get("team_id", ""))
        home_id = str(fixture_info.get("home_team_id", ""))
        away_id = str(fixture_info.get("away_team_id", ""))
        side = "home" if team_id == home_id else ("away" if team_id == away_id else "")
        if not side:
            continue
        try:
            minutes = float(player.get("minutes")) if player.get("minutes") not in ("", None) else None
        except (TypeError, ValueError):
            minutes = None
        # Unused substitutes (0 minutes) do not need duel values.
        if minutes == 0:
            continue
        duel_groups.setdefault((fixture_id, side), []).append(player)

    for (fixture_id, side), players in duel_groups.items():
        complete_rows = []
        complete = True
        for player in players:
            total = _safe_int(player.get("duels_total"))
            won = _safe_int(player.get("duels_won"))
            lost = _safe_int(player.get("duels_lost"))
            if total is None or won is None or lost is None:
                complete = False
                break
            complete_rows.append((won, lost))
        if not complete or not complete_rows:
            continue
        target = stats_map.setdefault(fixture_id, {"fixture_id": fixture_id})
        target[f"{side}_duels_won"] = sum(row[0] for row in complete_rows)
        target[f"{side}_duels_lost"] = sum(row[1] for row in complete_rows)

    output = []
    for fixture in upcoming:
        home_token = _team_token(fixture.get("home_team_id"), fixture.get("home_team"))
        away_token = _team_token(fixture.get("away_team_id"), fixture.get("away_team"))
        pair_key = "|".join(sorted((home_token, away_token)))
        relevant = {}
        for row in team_history.get(home_token, {}).values():
            relevant[str(row.get("fixture_id"))] = row
        for row in team_history.get(away_token, {}).values():
            relevant[str(row.get("fixture_id"))] = row
        for row in pair_history.get(pair_key, {}).values():
            relevant[str(row.get("fixture_id"))] = row

        insights = generate_match_insights(
            fixture, list(relevant.values()), stats_map, top_n=3
        )
        row = {
            "fixture_id": fixture.get("fixture_id", ""),
            "match_date": fixture.get("match_date", ""),
            "competition": fixture.get("league_name", ""),
            "competition_group": fixture.get("competition_group", ""),
            "category": fixture.get("category", ""),
            "home_team": fixture.get("home_team", ""),
            "away_team": fixture.get("away_team", ""),
        }
        for slot in range(1, 4):
            item = insights[slot - 1] if len(insights) >= slot else {}
            row[f"insight_{slot}"] = item.get("insight", "")
            row[f"insight_{slot}_category"] = item.get("category", "")
            row[f"insight_{slot}_evidence"] = (
                f'{item.get("hits")}/{item.get("sample")}' if item else ""
            )
            row[f"insight_{slot}_scope"] = item.get("source_scope", "")
            row[f"insight_{slot}_season_split"] = item.get("season_split", "")
            row[f"insight_{slot}_confidence"] = item.get("confidence", "")
        row["insights_json"] = json.dumps(insights, ensure_ascii=False)
        output.append(row)

    insight_fields = [
        "fixture_id", "match_date", "competition", "competition_group", "category",
        "home_team", "away_team",
    ]
    for slot in range(1, 4):
        insight_fields.extend([
            f"insight_{slot}", f"insight_{slot}_category",
            f"insight_{slot}_evidence", f"insight_{slot}_scope",
            f"insight_{slot}_season_split", f"insight_{slot}_confidence",
        ])
    insight_fields.append("insights_json")
    write_csv_rows(OUT / "match_insights.csv", output, insight_fields)
    return {
        "upcoming_matches_with_insights": len(output),
        "h2h_fixtures_cached": len(h2h),
    }


def _needs_detail_retry(row: dict, record: dict) -> bool:
    status = record.get("status", "")
    attempts = int(record.get("attempts", 0) or 0)
    if status == "not_returned":
        return attempts < 3
    if status != "processed" or attempts >= 2:
        return False

    try:
        match_day = datetime.fromisoformat(str(row.get("match_date", ""))[:10]).date()
    except ValueError:
        return False
    age_days = (datetime.now(timezone.utc).date() - match_day).days
    if age_days < 0 or age_days > 7:
        return False

    expected_blocks = (
        ("statistics_fixtures_available", "has_statistics"),
        ("statistics_players_available", "has_player_statistics"),
        ("events_available", "has_events"),
        ("lineups_available", "has_lineups"),
    )
    return any(
        str(row.get(coverage_field, "")).lower() == "true"
        and not record.get(available_field, False)
        for coverage_field, available_field in expected_blocks
    )


def sync_match_details(client, max_requests: int | None = None) -> dict:
    state = read_state()
    fixtures = read_csv_rows(OUT / "historical_fixtures.csv")
    upcoming = read_csv_rows(OUT / "upcoming_fixtures.csv")
    processed = state.setdefault("processed_fixture_ids", {})
    candidates = []
    for row in fixtures:
        fixture_id = str(row.get("fixture_id", ""))
        if not fixture_id:
            continue
        if not any(str(row.get(flag, "")).lower() == "true" for flag in (
            "statistics_fixtures_available", "statistics_players_available",
            "events_available", "lineups_available",
        )):
            continue
        record = processed.get(fixture_id, {})
        if fixture_id not in processed or _needs_detail_retry(row, record):
            candidates.append(row)
    candidates.sort(key=_fixture_order)

    available_now = max(0, client.daily_budget - client.requests_used)
    budget = (
        min(max(0, max_requests), available_now)
        if max_requests is not None else available_now
    )
    # Reserve roughly one fifth of the remaining budget for all-season H2H queries.
    h2h_budget = min(max(0, len(upcoming)), int(math.ceil(budget * 0.2)))
    detail_budget = max(0, budget - h2h_budget)
    request_start = client.requests_used
    errors = []
    batches_done = 0
    fixtures_processed = 0

    # Each /fixtures?ids= call returns details for up to 20 completed matches.
    failed_batches = state.setdefault("failed_batches", {})
    index = 0
    while (
        index < len(candidates)
        and client.requests_used - request_start < detail_budget
        and client.requests_used < client.daily_budget
    ):
        batch = candidates[index:index + BATCH_SIZE]
        batch_key = ",".join(str(row.get("fixture_id")) for row in batch)
        previous = failed_batches.get(batch_key, {})
        previous_status = previous.get("status", "")
        previous_attempt_at = previous.get("last_attempt_at")
        try:
            elapsed = (
                datetime.now(timezone.utc) - datetime.fromisoformat(previous_attempt_at)
            ).total_seconds() if previous_attempt_at else float("inf")
        except ValueError:
            elapsed = float("inf")

        # Keep a broken batch from blocking the rest of the queue. Retry a
        # normal error after 24h and a three-attempt failure after 7 days.
        in_cooldown = (
            previous_status == "error" and elapsed < 24 * 3600
        ) or (
            previous_status == "error_final" and elapsed < 7 * 86400
        )
        if in_cooldown:
            index += BATCH_SIZE
            continue

        try:
            processed_count, _ = _match_detail_batch(client, batch, state)
            batches_done += 1
            fixtures_processed += processed_count
            failed_batches.pop(batch_key, None)
            save_state(state)
        except Exception as exc:
            attempts = int(previous.get("attempts", 0) or 0)
            if elapsed >= 7 * 86400:
                attempts = 0
            attempts += 1
            failed_batches[batch_key] = {
                "status": "error" if attempts < 3 else "error_final",
                "attempts": attempts,
                "last_attempt_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "last_error": str(exc)[:500],
            }
            save_state(state)
            errors.append(f'fixture batch {batch_key}: {exc}')
            # Avoid hammering the API after an endpoint-level failure; later
            # batches will be processed on the next scheduled run.
            break
        index += BATCH_SIZE

    details_requests_used = client.requests_used - request_start
    remaining_h2h_budget = min(
        max(0, budget - details_requests_used),
        max(0, client.daily_budget - client.requests_used),
    )
    h2h_requests_used, h2h_errors = _sync_h2h(
        client, upcoming, state, remaining_h2h_budget
    )
    errors.extend(h2h_errors)
    insight_status = build_insights()
    remaining_detail_fixtures = 0
    for row in fixtures:
        fixture_id = str(row.get("fixture_id", ""))
        if not fixture_id:
            continue
        if not any(str(row.get(flag, "")).lower() == "true" for flag in (
            "statistics_fixtures_available", "statistics_players_available",
            "events_available", "lineups_available",
        )):
            continue
        record = processed.get(fixture_id, {})
        if fixture_id not in processed or _needs_detail_retry(row, record):
            remaining_detail_fixtures += 1

    return {
        "detail_batches": batches_done,
        "detail_fixtures_processed": fixtures_processed,
        "h2h_requests": h2h_requests_used,
        "match_insights": insight_status,
        "requests_used": client.requests_used - request_start,
        "remaining_detail_fixtures": remaining_detail_fixtures,
        "errors": errors[:20],
    }
