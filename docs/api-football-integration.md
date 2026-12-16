# API-Football integration

## Secret setup

Set API_FOOTBALL_KEY in the process environment or in the hosting platform's
secret manager. Never paste the key into source files, commits, logs, screenshots,
or chat. The client sends it only in the x-apisports-key request header.

The repository's existing daily workflow references the GitHub Actions secret
named API_FOOTBALL_KEY for the legacy scanner. The new adapter uses the same
variable name. This does not prove that the secret exists or that the key is active.

## First checks

Run the account check (prints only plan and quota metadata):

    python scripts/check_api_football.py

Fetch fixtures for today in the user's local timezone:

    python scripts/sync_api_football.py

Or specify a date:

    python scripts/sync_api_football.py --date 2026-12-16

The output is written to output/api_football_fixtures.json. No API key is printed
or written to the output file.

## API endpoints

- GET /status: inspect account/subscription status and daily quota.
- GET /fixtures?date=YYYY-MM-DD&timezone=Europe/Sofia: retrieve fixtures for a date.
- GET /fixtures?league=LEAGUE_ID&season=SEASON: retrieve a competition season.

The adapter exposes a generic GET method so further endpoints (odds, lineups,
player statistics, injuries, fixture statistics) can be added without embedding
provider-specific logic in the domain model.

## Quota and coverage

API-Football returns daily and per-minute rate-limit headers. Check the dashboard
and account status before scheduling frequent ingestion. Do not poll live
endpoints continuously. Provider coverage varies by competition, season, and
subscription. Missing data must stay null; an unavailable endpoint must not
be interpreted as zero.

## Local setup and smoke test

Install the project first so the scripts can import the package:

    python -m pip install -e ".[dev]"

Then configure the key in your local environment and run:

    export API_FOOTBALL_KEY="your-key"
    python scripts/check_api_football.py

The key must be configured locally or in a secret manager. Do not commit it.
