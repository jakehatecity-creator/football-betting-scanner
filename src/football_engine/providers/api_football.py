"""API-Football v3 client and fixture adapter.

The API key is read from API_FOOTBALL_KEY and is never logged or serialized.
Only GET requests are made, as required by API-Football.
"""
import json
import os
from datetime import datetime
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from football_engine.domain import Match


class ApiFootballError(RuntimeError):
    """Raised for transport, HTTP, or provider-level API errors."""


class ApiFootballClient:
    BASE_URL = "https://v3.football.api-sports.io"

    def __init__(self, api_key: str | None = None, timeout: int = 20, opener=None):
        self.api_key = api_key if api_key is not None else os.getenv("API_FOOTBALL_KEY")
        self.timeout = timeout
        self.opener = opener or urlopen
        if not self.api_key:
            raise ValueError("API_FOOTBALL_KEY is not configured")

    def get(self, endpoint: str, params: dict[str, Any] | None = None) -> dict:
        endpoint = endpoint.strip("/")
        if not endpoint or ".." in endpoint:
            raise ValueError("Invalid API endpoint")
        query = urlencode({k: v for k, v in (params or {}).items() if v is not None})
        url = f"{self.BASE_URL}/{endpoint}" + (f"?{query}" if query else "")
        request = Request(url, headers={"x-apisports-key": self.api_key}, method="GET")
        try:
            with self.opener(request, timeout=self.timeout) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except HTTPError as exc:
            raise ApiFootballError(f"API-Football HTTP error: {exc.code}") from exc
        except (URLError, TimeoutError, OSError) as exc:
            raise ApiFootballError(f"API-Football transport error: {type(exc).__name__}") from exc
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ApiFootballError("API-Football returned invalid JSON") from exc

        if not isinstance(payload, dict):
            raise ApiFootballError("API-Football returned an unexpected response")
        errors = payload.get("errors")
        if errors:
            # Do not include request headers or credentials in error messages.
            raise ApiFootballError(f"API-Football provider error: {errors}")
        return payload

    def status(self) -> dict:
        """Check account status; API-Football documents this call as quota-free."""
        payload = self.get("status")
        return payload.get("response") or {}

    def fixtures(self, **params) -> list[dict]:
        payload = self.get("fixtures", params)
        response = payload.get("response")
        if not isinstance(response, list):
            raise ApiFootballError("API-Football fixtures response is not a list")
        return response


class ApiFootballFixtureProvider:
    name = "api-football"

    def __init__(self, client: ApiFootballClient | None = None):
        self.client = client or ApiFootballClient()

    @staticmethod
    def _parse_fixture(item: dict) -> Match:
        fixture = item.get("fixture") or {}
        league = item.get("league") or {}
        teams = item.get("teams") or {}
        goals = item.get("goals") or {}
        home = (teams.get("home") or {}).get("name")
        away = (teams.get("away") or {}).get("name")
        kickoff = fixture.get("date")
        if not home or not away or not kickoff:
            raise ValueError("Fixture is missing date or team names")
        try:
            match_date = datetime.fromisoformat(kickoff.replace("Z", "+00:00")).date()
        except (ValueError, AttributeError) as exc:
            raise ValueError(f"Invalid fixture date: {kickoff!r}") from exc
        home_goals, away_goals = goals.get("home"), goals.get("away")
        if (home_goals is None) != (away_goals is None):
            raise ValueError("Fixture has a partial score")
        return Match(
            match_date=match_date,
            home_team=home,
            away_team=away,
            home_goals=home_goals,
            away_goals=away_goals,
            competition=league.get("name"),
            source=ApiFootballFixtureProvider.name,
        )

    def load_fixtures(self, **params) -> list[Match]:
        fixtures = self.client.fixtures(**params)
        matches = []
        for index, item in enumerate(fixtures, start=1):
            try:
                matches.append(self._parse_fixture(item))
            except (TypeError, ValueError) as exc:
                raise ApiFootballError(f"Invalid fixture record #{index}: {exc}") from exc
        return matches
