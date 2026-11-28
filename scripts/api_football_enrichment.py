#!/usr/bin/env python3
"""Daily, quota-aware API-Football enrichment orchestrator."""
from __future__ import annotations

import json
import os

try:
    from .discover_leagues import ApiFootballClient, discover
    from .sync_historical_fixtures import sync_fixture_lists
    from .sync_match_details import sync_match_details
except ImportError:  # Running this file directly from the scripts directory.
    from discover_leagues import ApiFootballClient, discover
    from sync_historical_fixtures import sync_fixture_lists
    from sync_match_details import sync_match_details


def main():
    budget = int(os.getenv("API_ENRICHMENT_DAILY_BUDGET", "80"))
    client = ApiFootballClient(budget)

    catalogue_status = discover(client=client)
    if catalogue_status.get("catalogue_complete"):
        remaining = max(0, budget - client.requests_used)
        fixture_status = sync_fixture_lists(client, max_requests=remaining)
        remaining = max(0, budget - client.requests_used)
        detail_status = sync_match_details(client, max_requests=remaining)
    else:
        # Never replace a complete fixture database with a partially refreshed
        # league catalogue. Wait until discovery finishes its pagination.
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

    summary = {
        "api_requests_used_by_enrichment": client.requests_used,
        "api_request_budget": budget,
        "requests_remaining": max(0, budget - client.requests_used),
        "catalogue": catalogue_status,
        "fixture_backfill": fixture_status,
        "match_details": detail_status,
        "next_stage": "live statistics, odds and prediction model calibration",
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))

    errors = []
    errors.extend(catalogue_status.get("errors", []) or [])
    errors.extend(fixture_status.get("errors", []) or [])
    errors.extend(detail_status.get("errors", []) or [])
    if errors:
        raise RuntimeError(
            f"Enrichment finished with {len(errors)} error(s); "
            "partial progress was saved for the next run."
        )


if __name__ == "__main__":
    main()
