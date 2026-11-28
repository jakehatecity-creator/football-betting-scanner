# Football Betting Analytics v3.1 — scheduled scanner + historical enrichment

The original goals model covers seven major competitions. The enrichment layer in
`feature/all-leagues-history-insights` discovers all API-Football competitions
with a current season, including men's, women's, youth and reserve football,
and builds a current-season match database where the API exposes it. Coverage
varies by competition and season; discovery does not imply full statistics for
every match.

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

## All-league enrichment + Match Insights

The feature branch `feature/all-leagues-history-insights` adds a non-destructive API-Football enrichment layer:

- `scripts/discover_leagues.py` discovers competitions with a current season via API-Football, resumes pagination between GitHub Actions runs, and writes `output/league_database.csv` plus JSON progress/status files.
- Each competition is tagged as `men`, `women`, `youth` or `reserve`, and grouped A/B/C by the current season's advertised coverage. Category detection is heuristic; the original API league name and type are retained for review.
- `scripts/match_insights.py` generates up to three evidence-ranked insights. Team form is restricted to the upcoming fixture's league and season. H2H is the latest five meetings across seasons, with the current-season versus earlier/other-season split recorded separately.
- `tests/test_match_insights.py` checks the H2H season split, current-season-only form and three-insight limit.

The scheduled workflow runs the legacy scanner first, waits for the previous API request window to cool down, then runs the enrichment orchestrator. The enrichment budget is capped at 80 requests per UTC day and is additionally tracked in `output/api_enrichment_usage.json` across repeat workflow runs. The ledger counts the legacy scanner's API-Football odds requests from `run_status.json`, so repeated manual runs cannot each spend a fresh 80-request allowance. The discovery and import queues are resumable. Discovery refreshes its catalogue weekly after a completed pass. Fixture import rotates through leagues and re-fetches the full current season (plus 14 days of scheduled fixtures ahead) to update results, postponements and rescheduled matches. Remaining daily requests are used for batched match details and H2H refreshes.

API-Football's coverage metadata is season-specific and explicitly does not guarantee that every fixture contains all advertised fields. See the [API documentation](https://www.api-football.com/documentation-v3) and [coverage matrix](https://www.api-football.com/coverage).

### Current-season fixture/result backfill

The enrichment runner is `scripts/api_football_enrichment.py`. It shares one API request budget across league discovery and fixture imports:

- `output/league_database.csv` — discovered current-season competitions, category and coverage group.
- `output/fixtures.csv` — normalized current-season fixture list.
- `output/historical_fixtures.csv` — completed matches only (FT/AET/PEN/AWD/WO).
- `output/upcoming_fixtures.csv` — scheduled fixtures (NS/TBD).
- `output/fixture_sync_state.json` — resumable league-season import progress.

Every league-season is backfilled and keyed by `league_id:season`. A fixture is retained only when its match date is on or after that league's API-provided season start date. When the initial backfill is complete, a rotating daily queue re-fetches the full current-season fixture list (plus 14 days of scheduled fixtures ahead) for selected leagues. This catches results, postponements and rescheduled matches even when their original dates are no longer recent. All requests share one client-side daily budget.

The enrichment runner then processes completed match details in batches of up to 20 fixture IDs using `/fixtures?ids=...`. When the league-season coverage allows, each batch can populate all of the following from one API request:

- `output/match_statistics.csv` — team shots, shots on target/off target, blocked shots, possession, corners, fouls, offsides, yellow/red cards, saves and passing statistics.
- `output/match_events.csv` — goals, cards, substitutions, VAR events, player/assist and minute (including added time).
- `output/match_lineups.csv` — formations, coaches, starting XI and substitutes.
- `output/match_player_statistics.csv` — player minutes, rating, goals, assists, passing, tackles, duels won/total/lost, dribbles, fouls drawn/committed and cards.
- `output/h2h_fixtures.csv` — latest five meetings across competitions/seasons, fetched once per distinct team pair.
- `output/match_insights.csv` — up to three evidence-ranked insights for each upcoming match. Team form is based only on the current league season; H2H is across the latest five meetings and marks the current-season versus earlier/other-season split.
- `output/api_enrichment_usage.json` — persisted UTC-day API request ledger shared across workflow runs.

Progress is tracked in `output/match_details_state.json`. The detail queue prioritizes A/B/C league groups and does not invent missing fields. A missing fixture response is retried on a later run; successful detail responses are cached. H2H pairs are refreshed at least weekly. If coverage is unavailable for a particular competition or match, the corresponding values remain blank.

### Current implementation boundary

This branch builds the all-league catalogue, current-season results/statistics, H2H cache and Match Insights output. It does **not yet** add a calibrated probability model for corners/cards/fouls, a historical odds archive, or the live scanner. Those require separate model calibration and odds collection. The current Match Insights are factual statistical patterns, not guaranteed betting signals.
