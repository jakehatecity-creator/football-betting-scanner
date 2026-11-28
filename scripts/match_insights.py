#!/usr/bin/env python3
"""Deterministic, auditable Match Insights generator.

The primary team-form window is the current league season. H2H deliberately
uses the latest five meetings across seasons and reports the season split.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date
import math


def _as_date(value):
    if isinstance(value, date):
        return value
    if not value:
        return None
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def _number(value):
    try:
        if value in ("", None):
            return None
        return float(str(value).replace("%", "").strip())
    except (TypeError, ValueError):
        return None


def _completed_before(row, cutoff):
    match_date = _as_date(row.get("match_date") or row.get("date"))
    status = str(row.get("status") or row.get("status_short") or "FT").upper()
    completed = status in {"FT", "AET", "PEN", "AWD", "WO"} or (
        row.get("home_goals") not in ("", None) and row.get("away_goals") not in ("", None)
    )
    return completed and match_date is not None and cutoff is not None and match_date < cutoff


def _goals(row):
    home = _number(row.get("home_goals"))
    away = _number(row.get("away_goals"))
    return home, away


def _h2h_rows(upcoming, fixtures):
    home_id = str(upcoming.get("home_team_id", ""))
    away_id = str(upcoming.get("away_team_id", ""))
    home_name = str(upcoming.get("home_team", "")).casefold()
    away_name = str(upcoming.get("away_team", "")).casefold()
    cutoff = _as_date(upcoming.get("match_date") or upcoming.get("date"))
    candidates = []
    for row in fixtures:
        row_home_id = str(row.get("home_team_id", ""))
        row_away_id = str(row.get("away_team_id", ""))
        row_home = str(row.get("home_team", "")).casefold()
        row_away = str(row.get("away_team", "")).casefold()
        upcoming_ids_available = bool(home_id and away_id)
        row_ids_available = bool(row_home_id and row_away_id)
        if upcoming_ids_available:
            same_pair = row_ids_available and {home_id, away_id} == {row_home_id, row_away_id}
        else:
            same_pair = bool(
                home_name and away_name and row_home and row_away
                and {home_name, away_name} == {row_home, row_away}
            )
        if same_pair and _completed_before(row, cutoff):
            candidates.append(row)
    candidates.sort(key=lambda r: _as_date(r.get("match_date") or r.get("date")), reverse=True)
    return candidates[:5]


def _team_recent(upcoming, fixtures, side):
    team_id = str(upcoming.get(f"{side}_team_id", ""))
    team_name = str(upcoming.get(f"{side}_team", "")).casefold()
    league_id = str(upcoming.get("league_id", ""))
    season = str(upcoming.get("season", ""))
    cutoff = _as_date(upcoming.get("match_date") or upcoming.get("date"))
    rows = []
    for row in fixtures:
        row_home_id = str(row.get("home_team_id", ""))
        row_away_id = str(row.get("away_team_id", ""))
        ids_available = bool(team_id and (row_home_id or row_away_id))
        same_team = (
            team_id in {row_home_id, row_away_id}
            if ids_available
            else bool(team_name and team_name in {
                str(row.get("home_team", "")).casefold(),
                str(row.get("away_team", "")).casefold(),
            })
        )
        if not same_team or not _completed_before(row, cutoff):
            continue
        if str(row.get("league_id", "")) != league_id or str(row.get("season", "")) != season:
            continue
        rows.append(row)
    rows.sort(key=lambda r: _as_date(r.get("match_date") or r.get("date")), reverse=True)
    return rows[:5]


def _team_values(row, team_id, team_name, metric):
    home_id = str(row.get("home_team_id", ""))
    home_name = str(row.get("home_team", "")).casefold()
    if team_id and home_id:
        is_home = team_id == home_id
    else:
        is_home = bool(team_name and team_name == home_name)
    prefix = "home" if is_home else "away"
    if metric == "goals_for":
        home_goals, away_goals = _goals(row)
        return home_goals if is_home else away_goals
    if metric == "goals_against":
        home_goals, away_goals = _goals(row)
        return away_goals if is_home else home_goals
    if metric == "cards_total":
        yellow = _number(row.get(f"{prefix}_yellow_cards"))
        red = _number(row.get(f"{prefix}_red_cards"))
        if yellow is None or red is None:
            return None
        return yellow + red
    return _number(row.get(f"{prefix}_{metric}"))


def _rate_insight(text, hits, sample, category, source_scope, season_split=None):
    # Avoid promoting one- or two-match coincidences as a useful pattern.
    if sample < 3:
        return None
    rate = hits / sample
    # Extreme rates with a larger sample rank above small-sample coincidences.
    score = abs(rate - 0.5) * math.log1p(sample)
    return {
        "insight": text,
        "category": category,
        "hits": hits,
        "sample": sample,
        "rate_pct": round(rate * 100, 1),
        "source_scope": source_scope,
        "season_split": season_split or "",
        "rank_score": round(score, 4),
        "confidence": "LOW_SAMPLE" if sample < 4 else "STANDARD",
    }


def generate_match_insights(upcoming, fixtures, statistics=None, top_n=3):
    """Return up to top_n strongest grounded observations for one upcoming match."""
    statistics = statistics or {}
    fixture_stats = {}
    if isinstance(statistics, dict):
        fixture_stats = {str(k): v for k, v in statistics.items()}
    else:
        fixture_stats = {str(row.get("fixture_id")): row for row in statistics}

    insights = []
    h2h = _h2h_rows(upcoming, fixtures)
    if h2h:
        btts_hits = over_hits = 0
        current_count = previous_count = 0
        current_season = str(upcoming.get("season", ""))
        current_league = str(upcoming.get("league_id", ""))
        for row in h2h:
            hg, ag = _goals(row)
            if hg is None or ag is None:
                continue
            btts_hits += int(hg > 0 and ag > 0)
            over_hits += int(hg + ag > 2.5)
            row_date = _as_date(row.get("match_date") or row.get("date"))
            current_start = _as_date(upcoming.get("season_start"))
            same_season_window = (
                str(row.get("season", "")) == current_season
                and (current_start is None or (row_date is not None and row_date >= current_start))
            )
            if same_season_window:
                current_count += 1
            else:
                previous_count += 1
        sample = len([r for r in h2h if all(x is not None for x in _goals(r))])
        if sample:
            split = f"{current_count} текущ сезон; {previous_count} предишни/други сезони"
            item = _rate_insight(
                f"BTTS в {btts_hits} от последните {sample} директни срещи",
                btts_hits, sample, "H2H_BTTS", "H2H_LAST5_ALL_SEASONS", split)
            if item: insights.append(item)
            item = _rate_insight(
                f"Над 2.5 гола в {over_hits} от последните {sample} директни срещи",
                over_hits, sample, "H2H_OVER_2_5", "H2H_LAST5_ALL_SEASONS", split)
            if item: insights.append(item)

    for side in ("home", "away"):
        team = str(upcoming.get(f"{side}_team", ""))
        team_id = str(upcoming.get(f"{side}_team_id", ""))
        recent = _team_recent(upcoming, fixtures, side)
        if not team or not recent:
            continue
        valid_goals = [(r, *_goals(r)) for r in recent]
        valid_goals = [(r, h, a) for r, h, a in valid_goals if h is not None and a is not None]
        if valid_goals:
            scored_hits = sum(
                1 for r, h, a in valid_goals
                if (h if ((team_id and str(r.get("home_team_id", "")) == team_id)
                          or str(r.get("home_team", "")).casefold() == team.casefold()) else a) > 0
            )
            item = _rate_insight(
                f"{team} отбеляза гол в {scored_hits} от последните {len(valid_goals)} мача през сезона",
                scored_hits, len(valid_goals), f"{side.upper()}_TEAM_SCORING",
                "CURRENT_SEASON_LAST5")
            if item: insights.append(item)

            over_hits = sum(1 for _, h, a in valid_goals if h + a > 2.5)
            item = _rate_insight(
                f"Над 2.5 гола в {over_hits} от последните {len(valid_goals)} мача на {team}",
                over_hits, len(valid_goals), f"{side.upper()}_OVER_2_5",
                "CURRENT_SEASON_LAST5")
            if item: insights.append(item)

        # Match-stat trends use the team's own side of each stored fixture.
        stat_metrics = [
            ("corners", "корнера", "CORNERS", 4.5),
            ("cards_total", "картона", "CARDS", 2.5),
            ("fouls", "фала", "FOULS", 10.5),
            ("total_shots", "удара", "SHOTS", 12.5),
            ("shots_on_target", "точни удара", "SHOTS_ON_TARGET", 4.0),
            ("possession_pct", "процента притежание", "POSSESSION", 55.0),
            ("duels_won", "спечелени дуела", "DUELS_WON", 25.0),
            ("duels_lost", "загубени дуела", "DUELS_LOST", 25.0),
        ]
        for metric, label, category, threshold in stat_metrics:
            values = []
            for match in recent:
                stat = fixture_stats.get(str(match.get("fixture_id")), {})
                value = _team_values(
                    {**match, **stat}, team_id, team, metric)
                if value is not None:
                    values.append(value)
            if len(values) >= 3:
                avg = sum(values) / len(values)
                # Show clear above/below-threshold patterns, not arbitrary averages.
                hits = sum(1 for v in values if v >= threshold)
                item = _rate_insight(
                    f"{team} има средно {avg:.1f} {label} в последните {len(values)} мача",
                    hits, len(values), f"{side.upper()}_{category}",
                    "CURRENT_SEASON_LAST5")
                if item:
                    item["average"] = round(avg, 2)
                    insights.append(item)

    # Deduplicate and rank. The rank score is internal evidence weighting, not a probability.
    unique = {}
    for item in insights:
        key = (item["category"], item["insight"])
        if key not in unique or item["rank_score"] > unique[key]["rank_score"]:
            unique[key] = item
    ranked = sorted(
        unique.values(),
        key=lambda x: (-x["rank_score"], -x["sample"], x["category"], x["insight"]),
    )[:max(1, int(top_n))]
    for rank, item in enumerate(ranked, start=1):
        item["rank"] = rank
    return ranked
