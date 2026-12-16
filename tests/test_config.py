from football_engine.config import Settings

def test_defaults_are_safe(monkeypatch):
    monkeypatch.delenv("API_FOOTBALL_KEY", raising=False)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    settings = Settings.from_env()
    assert settings.database_url.startswith("sqlite:")
    assert settings.api_football_key is None
