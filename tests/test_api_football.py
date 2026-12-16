import json
from datetime import date
from io import BytesIO

import pytest

from football_engine.providers.api_football import (
    ApiFootballClient, ApiFootballError, ApiFootballFixtureProvider,
)


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload
    def __enter__(self):
        return self
    def __exit__(self, *args):
        return False
    def read(self):
        return json.dumps(self.payload).encode()


def test_client_sends_key_in_header_and_get_only():
    seen = {}
    def fake_open(request, timeout):
        seen["method"] = request.get_method()
        seen["key"] = request.get_header("X-apisports-key")
        seen["url"] = request.full_url
        return FakeResponse({"errors": [], "response": []})
    client = ApiFootballClient("test-secret", opener=fake_open)
    assert client.fixtures(date="2026-12-16") == []
    assert seen["method"] == "GET"
    assert seen["key"] == "test-secret"
    assert "date=2026-12-16" in seen["url"]


def test_fixture_provider_normalizes_finished_and_upcoming():
    data = [
        {
            "fixture": {"date": "2026-12-16T18:00:00+00:00"},
            "league": {"name": "Premier League"},
            "teams": {"home": {"name": "Arsenal"}, "away": {"name": "Chelsea"}},
            "goals": {"home": 2, "away": 1},
        },
        {
            "fixture": {"date": "2026-12-17T18:00:00+00:00"},
            "league": {"name": "Premier League"},
            "teams": {"home": {"name": "Leeds"}, "away": {"name": "Everton"}},
            "goals": {"home": None, "away": None},
        },
    ]
    class FakeClient:
        def fixtures(self, **params):
            return data
    matches = ApiFootballFixtureProvider(FakeClient()).load_fixtures(date="2026-12-16")
    assert matches[0].match_date == date(2026, 12, 16)
    assert matches[0].home_goals == 2
    assert matches[1].home_goals is None


def test_missing_key_fails_closed(monkeypatch):
    monkeypatch.delenv("API_FOOTBALL_KEY", raising=False)
    with pytest.raises(ValueError, match="API_FOOTBALL_KEY"):
        ApiFootballClient()


def test_provider_errors_are_not_silently_ignored():
    def fake_open(request, timeout):
        return FakeResponse({"errors": {"token": "invalid"}, "response": []})
    client = ApiFootballClient("dummy", opener=fake_open)
    with pytest.raises(ApiFootballError, match="provider error"):
        client.get("status")
