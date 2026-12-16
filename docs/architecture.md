# Architecture

The engine is separated from the legacy v3 scanner and will expose one backend
to both a web client and a desktop client.

Data providers -> normalization -> validation -> persistence -> statistical
models -> market pricing/value analysis -> AI narrative -> API/UI.

Core rules:
- Statistical code calculates probabilities; the language model never invents them.
- Every observation carries provider/source provenance and an observed-at timestamp.
- Unknown values are null, not zero.
- Historical evaluation uses time-ordered snapshots to prevent leakage.
- Paid feeds remain disabled unless the operator explicitly approves the cost.
- Web and desktop clients share the same API and business logic.

Initial implementation order:
1. Match ingestion and data contracts.
2. Persistence and provider registry.
3. Goal, BTTS and 1X2 baseline.
4. Walk-forward validation and calibration.
5. Additional markets only after provider coverage is measured.
