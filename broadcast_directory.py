"""Short-lived match routes from the public broadcast directory."""

import json
import re
import threading
from http.client import HTTPException
from time import monotonic
from urllib.parse import urlsplit
from urllib.request import Request
import urllib.request


DIRECTORY = "https://api.deadlock-api.com/v1/matches/live/urls"
_TTL_SECONDS = 300
_MAX_BYTES = 4 * 1024 * 1024
_routes: dict[int, tuple[float, str]] = {}
_lock = threading.Lock()


def current_url(match_id: int) -> str | None:
    """Return a previously verified route for this match until its expiry."""
    now = monotonic()
    with _lock:
        for key in [key for key, (expiry, _) in _routes.items() if expiry <= now]:
            _routes.pop(key)
        route = _routes.get(match_id)
        return route[1] if route else None


def _valve_url(value: object) -> bool:
    if not isinstance(value, str) or any(c.isspace() or c == "\\" for c in value):
        return False
    try:
        url = urlsplit(value)
        return (url.scheme in {"http", "https"} and url.username is None
                and url.port is None and not url.fragment
                and bool(re.fullmatch(r"(?:[a-z0-9-]+\.)+valve\.net", url.hostname or "")))
    except ValueError:
        return False


def resolve_url(match_id: int, timeout: float) -> str | None:
    """Look up one exact match. Failed requests and malformed listings yield no route."""
    if timeout <= 0:
        return None
    request = Request(DIRECTORY, headers={"Accept": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            data = response.read(_MAX_BYTES + 1)
        if len(data) > _MAX_BYTES:
            return None
        rows = json.loads(data)
    except (OSError, HTTPException, ValueError, RecursionError):
        return None
    if not isinstance(rows, list):
        return None
    for row in rows:
        if not isinstance(row, dict) or str(row.get("match_id")) != str(match_id):
            continue
        url = row.get("broadcast_url")
        if _valve_url(url):
            with _lock:
                _routes[match_id] = (monotonic() + _TTL_SECONDS, url)
            return url
    return None
