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
