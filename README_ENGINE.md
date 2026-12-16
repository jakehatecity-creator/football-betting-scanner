# Football Analytics Engine (new foundation)

This engine is being built alongside the legacy v3 scanner. The legacy workflow
and files are intentionally untouched.

## Current vertical slice

- Canonical match domain model.
- Provider contract.
- Deterministic local CSV adapter for the football-data.co.uk format.
- Validation and ingestion summary.
- Unit tests for completed and unplayed fixtures, duplicates, and partial scores.

## Run locally

    python -m pip install -e ".[dev]"
    pytest

The CSV adapter reads a file supplied by the operator. It performs no scraping
and makes no network requests. Missing scores remain null/None, not zero.

## Provider strategy

The architecture is premium-provider-ready, but zero-budget operation starts
with public historical datasets and free API tiers where permitted. Paid feeds
must not be enabled without explicit approval. Provider coverage, licensing,
rate limits, and historical depth must be verified before activation.

## Next milestones

1. Provider registry and API-Football adapter behind optional credentials.
2. Fixture/team/competition persistence and source provenance.
3. Goal/BTTS/1X2 baseline model and walk-forward evaluation.
4. Corners, shots, player props, fouls and cards only after coverage audits.
5. Shared FastAPI backend with web and desktop clients.
