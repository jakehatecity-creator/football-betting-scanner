# API-Football integration

## Secret setup

Set API_FOOTBALL_KEY in the process environment or in the hosting platform's
secret manager. Never paste the key into source files, commits, logs, screenshots,
or chat. The client sends it only in the x-apisports-key request header.

The repository's existing daily workflow already references the GitHub Actions
secret named API_FOOTBALL_KEY. The new adapter uses the same variable name.
This does not prove that the secret exists or that the key is active.

## First checks

- GET /status: inspect account/subscription status and daily quota.
- GET /fixtures?date=YYYY-MM-DD&timezone=Europe/Sofia: retrieve fixtures for a date.
- GET /fixtures?league=LEAGUE_ID&season=SEASON: retrieve a competition season.

The adapter intentionally exposes a generic GET method so further endpoints
(odds, lineups, player statistics, injuries, fixture statistics) can be added
without embedding provider-specific logic in the domain model.

## Quota and coverage

Read x-ratelimit-requests-remaining and X-RateLimit-Remaining response headers
in a future quota-monitoring layer. Do not poll live endpoints continuously.
Provider coverage varies by competition, season, and subscription. Missing data
must stay null; an unavailable endpoint must not be interpreted as zero.

## Local smoke test

    export API_FOOTBALL_KEY="your-key"
    python -c "from football_engine.providers.api_football import ApiFootballClient; print(ApiFootballClient().status())"

Do not print the key. Review the returned account plan and request allowance
before scheduling ingestion.
