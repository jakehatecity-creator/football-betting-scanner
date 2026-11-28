#!/usr/bin/env python3
"""Daily, quota-aware API-Football enrichment orchestrator."""
from __future__ import annotations

import json
import os

from discover_leagues import ApiFootballClient, discover
from sync_historical_fixtures import sync_fixture_lists


def main():
    budget = int(os.getenv("API_ENRICHMENT_DAILY_BUDGET", "80"))
    client = ApiFootballClient(budget)

    catalogue_status = discover(client=client)
    remaining = max(0, budget - client.requests_used)
    fixture_status = sync_fixture_lists(client, max_requests=remaining)

    summary = {
        "api_requests_used_by_enrichment": client.requests_used,
        "api_request_budget": budget,
        "requests_remaining": max(0, budget - client.requests_used),
        "catalogue": catalogue_status,
        "fixture_backfill": fixture_status,
        "next_stage": "fixture statistics, events, lineups, H2H cache and Match Insights export",
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
