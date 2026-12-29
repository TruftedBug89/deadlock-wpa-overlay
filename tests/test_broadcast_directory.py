"""Offline tests for broadcast lookup and expiration."""

import io
import json

import broadcast_directory as directory


def test_routes_expire_and_do_not_cross_matches(monkeypatch):
    time = [100]
    monkeypatch.setattr(directory, "_routes", {})
    monkeypatch.setattr(directory, "monotonic", lambda: time[0])
    url = "https://relay.valve.net/demo/7"
    rows = [{"match_id": 7, "broadcast_url": url}]
    monkeypatch.setattr(directory.urllib.request, "urlopen",
                        lambda *a, **kw: io.BytesIO(json.dumps(rows).encode()))
    assert directory.resolve_url(7, 2) == url
    assert directory.current_url(8) is None
    time[0] += 299
    assert directory.current_url(7) == url
    time[0] += 1
    assert directory.current_url(7) is None


def test_failed_or_untrusted_listing_is_not_cached(monkeypatch):
    monkeypatch.setattr(directory, "_routes", {})
    rows = [{"match_id": 7, "broadcast_url": url} for url in (
        "https://relay.valve.net.example.org/demo/7",
        "https://relay.valve.net@other.example/demo/7",
        "https://[invalid",
    )]
    for payload in [b"not JSON", b"{}", json.dumps(rows).encode()]:
        monkeypatch.setattr(directory.urllib.request, "urlopen",
                            lambda *a, **kw: io.BytesIO(payload))
        assert directory.resolve_url(7, 2) is None
    assert directory.current_url(7) is None
