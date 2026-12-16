"""Safely inspect API-Football account status without displaying credentials."""
import json
from football_engine.providers.api_football import ApiFootballClient

def main():
    status = ApiFootballClient().status()
    subscription = status.get("subscription") or {}
    requests = status.get("requests") or {}
    safe = {
        "plan": subscription.get("plan"),
        "active": subscription.get("active"),
        "requests_used_today": requests.get("current"),
        "daily_request_limit": requests.get("limit_day"),
    }
    print(json.dumps(safe, indent=2))

if __name__ == "__main__":
    main()
