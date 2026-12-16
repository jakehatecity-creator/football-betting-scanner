# Data contract

A canonical match contains match_date, home_team, away_team, optional competition,
optional home_goals and away_goals, and source provenance.

Rules:
- A fixture key is date + competition + normalized home and away team.
- Scores are either both present or both absent.
- Missing statistics are null; never coerce missing values to zero.
- Preserve provider identifiers and raw payload snapshots when adding API adapters.
- Store fetched_at and source_updated_at separately from kickoff time.
- Do not use post-kickoff information in pre-match features.
