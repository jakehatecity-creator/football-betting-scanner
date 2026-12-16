"""Provider contract shared by all ingestion adapters."""
from typing import Iterable, Protocol
from football_engine.domain import Match

class MatchProvider(Protocol):
    name: str
    def load_matches(self) -> Iterable[Match]:
        """Return normalized matches from the provider."""
        ...
