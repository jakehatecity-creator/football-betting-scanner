"""Environment-backed configuration with safe defaults."""
import os
from dataclasses import dataclass

@dataclass(frozen=True, slots=True)
class Settings:
    environment: str = "development"
    database_url: str = "sqlite:///./football_engine.db"
    api_football_key: str | None = None

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            environment=os.getenv("FOOTBALL_ENGINE_ENV", "development"),
            database_url=os.getenv("DATABASE_URL", "sqlite:///./football_engine.db"),
            api_football_key=os.getenv("API_FOOTBALL_KEY") or None,
        )
