from flask import Flask, jsonify
import requests
import os
import threading
import time

app = Flask(__name__)

STANDINGS_URL = "https://api.football-data.org/v4/competitions/PL/standings"
CACHE_TTL_SECONDS = 300
UPSTREAM_TIMEOUT_SECONDS = 10
RETRY_PAUSE_SECONDS = 60

# In-memory cache shared by all threads of this process.
# retry_after: after an upstream failure, don't call upstream again until this time.
_cache = {"teams": None, "fetched_at": 0.0, "retry_after": 0.0}
_cache_lock = threading.Lock()


def _fetch_teams():
    headers = {"X-Auth-Token": os.environ.get("FOOTBALL_API_KEY", "")}
    response = requests.get(STANDINGS_URL, headers=headers, timeout=UPSTREAM_TIMEOUT_SECONDS)
    response.raise_for_status()
    data = response.json()

    teams = []
    for entry in data["standings"][0]["table"]:
        teams.append(entry["team"]["name"])
    return teams


def _with_cors(response):
    response.headers.add('Access-Control-Allow-Origin', '*')
    return response


@app.route('/', methods=["GET"])
def table():
    with _cache_lock:
        now = time.monotonic()
        if _cache["teams"] is not None and now - _cache["fetched_at"] < CACHE_TTL_SECONDS:
            return _with_cors(jsonify(_cache["teams"]))

        if now < _cache["retry_after"]:
            return _fallback()

        try:
            teams = _fetch_teams()
        except (requests.RequestException, ValueError, KeyError, IndexError, TypeError) as exc:
            app.logger.warning("Upstream standings request failed: %s", type(exc).__name__)
            _cache["retry_after"] = time.monotonic() + RETRY_PAUSE_SECONDS
            return _fallback()

        _cache["teams"] = teams
        _cache["fetched_at"] = now
        _cache["retry_after"] = 0.0
        return _with_cors(jsonify(teams))


def _fallback():
    """Serve the last good data if there is any, otherwise a 502 JSON error."""
    if _cache["teams"] is not None:
        return _with_cors(jsonify(_cache["teams"]))
    return _with_cors(jsonify({"error": "Upstream standings service unavailable"})), 502


if __name__ == "__main__":
    debug = os.environ.get("FLASK_DEBUG", "0").strip().lower() in ("1", "true", "yes", "on")
    app.run(debug=debug)
