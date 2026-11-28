#!/usr/bin/env python3
"""Quota-aware API-Football enrichment orchestrator with a persisted UTC-day ledger."""

# Also serves as the narrowly scoped trigger for a one-off feature-branch data refresh.
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path

try:
    from .discover_leagues import ApiFootballClient, discover
    from .sync_historical_fixtures import sync_fixture_lists
    from .sync_match_details import sync_match_details
except ImportError:  # Running this file directly from the scripts directory.
    from discover_leagues import ApiFootballClient, discover
    from sync_historical_fixtures import sync_fixture_lists
    from sync_match_details import sync_match_details


ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "output"
OUT.mkdir(exist_ok=True)
USAGE_FILE = OUT / "api_enrichment_usage.json"
DEFAULT_DAILY_LIMIT = 100
DEFAULT_ENRICHMENT_BUDGET = 80


def read_json(path: Path, default: dict) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def save_json(path: Path, value: dict) -> None:
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def empty_daily_usage(today: str) -> dict:
    return {
        "utc_date": today,
        "enrichment_requests": 0,
        "legacy_scanner_requests": 0,
        "last_legacy_generated_utc": "",
        "last_legacy_run_id": "",
    }


def current_daily_usage(path: Path, today: str) -> dict:
    state = read_json(path, {})
    if state.get("utc_date") != today:
        return empty_daily_usage(today)
    return {
        **empty_daily_usage(today),
        **state,
    }


def current_legacy_request_count(
    run_status_path: Path, usage: dict, today: str, run_id: str = ""
) -> tuple[int, str, str]:
    """Count each GitHub workflow execution once; use timestamp outside Actions."""
    status = read_json(run_status_path, {})
    generated = str(status.get("generated_utc", "") or "")
    identity = run_id or generated
    previous_identity = (
        usage.get("last_legacy_run_id", "")
        if run_id else usage.get("last_legacy_generated_utc", "")
    )
    if not generated or (identity and identity == previous_identity):
        return 0, str(usage.get("last_legacy_generated_utc", "") or ""), str(
            usage.get("last_legacy_run_id", "") or ""
        )
    try:
        generated_day = datetime.fromisoformat(generated.replace("Z", "+00:00")).astimezone(
            timezone.utc
        ).date().isoformat()
    except ValueError:
        return 0, str(usage.get("last_legacy_generated_utc", "") or ""), str(
            usage.get("last_legacy_run_id", "") or ""
        )
    if generated_day != today:
        return 0, str(usage.get("last_legacy_generated_utc", "") or ""), str(
            usage.get("last_legacy_run_id", "") or ""
        )
    odds = status.get("api_football_odds") or {}
    try:
        requests = max(0, int(odds.get("requests", 0) or 0))
    except (TypeError, ValueError):
        requests = 0
    return requests, generated, run_id


def available_daily_budget(
    requested_budget: int,
    daily_limit: int,
    legacy_requests_used: int,
    enrichment_requests_used: int,
) -> int:
    remaining = max(0, daily_limit - legacy_requests_used - enrichment_requests_used)
    return max(0, min(requested_budget, remaining))


def main():
    now = datetime.now(timezone.utc)
    today = now.date().isoformat()
    configured_budget = max(
        0, int(os.getenv("API_ENRICHMENT_DAILY_BUDGET", DEFAULT_ENRICHMENT_BUDGET))
    )
    daily_limit = max(0, int(os.getenv("API_FOOTBALL_DAILY_LIMIT", DEFAULT_DAILY_LIMIT)))

    usage = current_daily_usage(USAGE_FILE, today)
    github_run_id = os.getenv("GITHUB_RUN_ID", "").strip()
    github_run_attempt = os.getenv("GITHUB_RUN_ATTEMPT", "1").strip()
    run_identity = (
        f"{github_run_id}:{github_run_attempt}" if github_run_id else ""
    )
    new_legacy_requests, legacy_timestamp, legacy_run_id = current_legacy_request_count(
        OUT / "run_status.json", usage, today, run_identity
    )
    usage["legacy_scanner_requests"] = (
        int(usage.get("legacy_scanner_requests", 0) or 0) + new_legacy_requests
    )
    if legacy_timestamp:
        usage["last_legacy_generated_utc"] = legacy_timestamp
    if legacy_run_id:
        usage["last_legacy_run_id"] = legacy_run_id

    budget = available_daily_budget(
        configured_budget,
        daily_limit,
        int(usage.get("legacy_scanner_requests", 0) or 0),
        int(usage.get("enrichment_requests", 0) or 0),
    )
    client = ApiFootballClient(budget)

    try:
        catalogue_status = discover(client=client)
        if catalogue_status.get("catalogue_complete"):
            remaining = max(0, budget - client.requests_used)
            fixture_status = sync_fixture_lists(client, max_requests=remaining)
            remaining = max(0, budget - client.requests_used)
            detail_status = sync_match_details(client, max_requests=remaining)
        else:
            # Never refresh or prune fixture data using a partial league catalogue.
            fixture_status = {
                "requests_used": 0,
                "skipped": "League discovery is still in progress.",
                "errors": [],
            }
            detail_status = {
                "requests_used": 0,
                "skipped": "Waiting for a complete league catalogue.",
                "errors": [],
            }

        total_used_today = (
            int(usage.get("legacy_scanner_requests", 0) or 0)
            + int(usage.get("enrichment_requests", 0) or 0)
            + client.requests_used
        )
        summary = {
            "utc_date": today,
            "api_requests_used_by_enrichment_this_run": client.requests_used,
            "api_requests_used_by_legacy_scanner_today": usage["legacy_scanner_requests"],
            "api_enrichment_requests_used_today_before_this_run": usage["enrichment_requests"],
            "api_daily_limit": daily_limit,
            "api_requests_total_today_including_this_run": total_used_today,
            "api_enrichment_budget_this_run": budget,
            "api_enrichment_effective_budget_after_server_headers": client.daily_budget,
            "api_server_reported_daily_remaining": client.server_daily_remaining,
            "requests_remaining_today": (
                client.server_daily_remaining
                if client.server_daily_remaining is not None
                else max(0, daily_limit - total_used_today)
            ),
            "catalogue": catalogue_status,
            "fixture_backfill": fixture_status,
            "match_details": detail_status,
            "next_stage": "calibrated prediction model, historical odds archive and live scanner",
        }
        print(json.dumps(summary, ensure_ascii=False, indent=2))

        errors = []
        errors.extend(catalogue_status.get("errors", []) or [])
        errors.extend(fixture_status.get("errors", []) or [])
        errors.extend(detail_status.get("errors", []) or [])
        if errors:
            raise RuntimeError(
                f"Enrichment finished with {len(errors)} error(s); "
                "partial progress and daily API usage were saved."
            )
    finally:
        usage["enrichment_requests"] = (
            int(usage.get("enrichment_requests", 0) or 0) + client.requests_used
        )
        usage["updated_utc"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        save_json(USAGE_FILE, usage)


if __name__ == "__main__":
    main()
