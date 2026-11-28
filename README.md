# Football Betting Analytics v3.0 — free scheduled scanner

This package builds a daily, no-paid-API scanner for seven competitions:
Premier League, Bundesliga, La Liga, Serie A, Ligue 1, Eredivisie and Champions League.

## What it does
- Downloads all future fixtures in the current season and completed match CSVs from [open-matchday](https://github.com/oladeeayo/open-matchday).
- Builds home/away team goal profiles from recent results.
- Estimates goal expectations (lambda) and probabilities for 1X2, Over/Under 2.5 and BTTS Yes using a basic independent Poisson model.
- Tries to match free pre-match 1X2 and Over/Under odds from [football-data.co.uk](https://football-data.co.uk/).
- Calculates EV only where a real odds quote is present.
- Writes `output/upcoming_scanner.csv`, `output/team_metrics.csv`, `output/historical_results.csv`, and `output/run_status.json`.
- GitHub Actions runs it daily at 06:15 UTC and commits refreshed output.

## Deploy once
1. Create a GitHub repository named `football-betting-scanner` (public is simplest for free raw CSV access).
2. Upload the contents of this package to the repository root, preserving `.github/workflows/` and `scripts/`.
3. Open the repository → Actions → enable workflows if prompted.
4. Open Actions → `Scheduled Football Betting Scanner` → `Run workflow` for the first run.
5. After a successful run, open `output/` and confirm `upcoming_scanner.csv` and `run_status.json` exist.
6. In Excel, connect Power Query to the raw URL of `output/upcoming_scanner.csv` in YOUR repository. Replace `YOUR_USERNAME` with your GitHub username.

## Schedule
GitHub Actions runs once daily at 06:15 UTC. The schedule can be changed in `.github/workflows/daily-scan.yml`.
GitHub scheduled jobs are not guaranteed to start at the exact minute. The source data itself is refreshed daily, while football-data odds may be updated less frequently.

## Excel connection
Use Data → Get Data → From Web and paste:
`https://raw.githubusercontent.com/YOUR_USERNAME/football-betting-scanner/main/output/upcoming_scanner.csv`
Load it as a table named `tblScanner`. Then Refresh All loads the latest generated scanner file.

## Data limits — read this
- Open Matchday has fixtures and historical results for 75 competitions but does **not** provide xG, odds, injuries, lineups or live data.
- Its detailed match-stat coverage (shots, corners, cards) is uneven; blank means unavailable, not zero.
- football-data.co.uk supplies free odds/history for supported competitions, but availability and update timing vary. Champions League and some markets may have no odds quote.
- This v3 baseline estimates goals from results, not xG. It calculates 1X2 and O/U 2.5 EV where matching odds exist. It does **not** invent odds for BTTS, corners, cards, Asian handicap or first-half markets.
- No betting model guarantees profit. Evaluate performance out-of-sample and record closing-line value.

## Sources and attribution
- [open-matchday](https://github.com/oladeeayo/open-matchday) — free non-commercial informational data, attribution required. Review its disclaimer and upstream provider terms.
- [football-data.co.uk](https://football-data.co.uk/) — free data for private/personal analysis; check its current terms and attribution requirements.

## Local test
Python 3.10+; standard library only:
`python scripts/run_scanner.py`

## Enrichment branch: all current leagues + Match Insights

The feature branch `feature/all-leagues-history-insights` adds a first, non-destructive enrichment layer:

- `scripts/discover_leagues.py` discovers competitions with a current season via API-Football, resumes pagination between GitHub Actions runs, and writes `output/league_database.csv` plus JSON progress/status files.
- Each competition is tagged as `men`, `women`, `youth` or `reserve`, and grouped A/B/C by the current season's advertised coverage. Category detection is heuristic; the original API league name and type are retained for review.
- `scripts/match_insights.py` generates up to three evidence-ranked insights. Team form is restricted to the upcoming fixture's league and season. H2H is the latest five meetings across seasons, with the current-season versus earlier/other-season split recorded separately.
- `tests/test_match_insights.py` checks the H2H season split, current-season-only form and three-insight limit.

The scheduled workflow runs league discovery after the existing scanner and reserves 20 daily API requests by default (the new discovery job is capped at 80; the existing odds scan runs first). Discovery is resumable and the catalogue is refreshed weekly after its first complete pass.

### Important implementation boundary

This is the catalogue and insight-engine foundation, not yet the complete historical-statistics importer. The next stage is a resumable fixture/statistics queue that pulls completed fixtures from each league's own current-season start date, then enriches matches with fixture statistics, events and lineups where coverage exists. API-Football returns fixture statistics, events and lineups through separate endpoints, so those details consume additional requests per match. A match with missing coverage remains blank/unknown, never zero.

API-Football's coverage metadata is season-specific and explicitly does not guarantee that every fixture contains all advertised fields. See the [API documentation](https://www.api-football.com/documentation-v3) and [coverage matrix](https://www.api-football.com/coverage).

### Current-season fixture/result backfill

The enrichment runner is `scripts/api_football_enrichment.py`. It shares one API request budget across league discovery and fixture imports:

- `output/league_database.csv` — discovered current-season competitions, category and coverage group.
- `output/fixtures.csv` — normalized current-season fixture list.
- `output/historical_fixtures.csv` — completed matches only (FT/AET/PEN/AWD/WO).
- `output/upcoming_fixtures.csv` — scheduled fixtures (NS/TBD).
- `output/fixture_sync_state.json` — resumable league-season import progress.

Every league-season is requested once during the initial backfill and keyed by `league_id:season`. A fixture is retained only when its match date is on or after that league's API-provided season start date. The daily run processes only as many league-seasons as fit inside the shared request budget.

The enrichment runner then processes completed match details in batches of up to 20 fixture IDs using `/fixtures?ids=...`. When the league-season coverage allows, each batch can populate all of the following from one API request:

- `output/match_statistics.csv` — team shots, shots on target/off target, blocked shots, possession, corners, fouls, offsides, yellow/red cards, saves and passing statistics.
- `output/match_events.csv` — goals, cards, substitutions, VAR events, player/assist and minute (including added time).
- `output/match_lineups.csv` — formations, coaches, starting XI and substitutes.
- `output/match_player_statistics.csv` — player minutes, rating, goals, assists, passing, tackles, duels won/total/lost, dribbles, fouls drawn/committed and cards.
- `output/h2h_fixtures.csv` — latest five meetings across competitions/seasons, fetched once per distinct team pair.
- `output/match_insights.csv` — up to three evidence-ranked insights for each upcoming match. Team form is based only on the current league season; H2H is across the latest five meetings and marks the current-season versus earlier/other-season split.

Progress is tracked in `output/match_details_state.json`. The detail queue prioritizes A/B/C league groups and does not invent missing fields. If coverage is unavailable for a particular competition or match, the corresponding values remain blank.
