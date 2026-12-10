from __future__ import annotations

import pytest

from engagement_engine.errors import EngagementEngineError
from engagement_engine.integrations.http import (
    HttpError,
    HttpTransportError,
    UrllibHttpClient,
    bearer,
    json_headers,
    redact_url,
    with_query,
)


def test_http_get_json_and_utf8(live_http_server):
    live_http_server.routes[("GET", "/hello")] = (
        200,
        {"Content-Type": "application/json"},
        {"text": "مرحبا"},
    )
    client = UrllibHttpClient(max_retries=0)
    response = client.request("GET", live_http_server.base_url + "/hello")
    assert response.status == 200
    assert response.json() == {"text": "مرحبا"}


def test_http_post_json_has_content_type(live_http_server):
    live_http_server.routes[("POST", "/echo")] = (
        200,
        {"Content-Type": "application/json"},
        {"ok": True},
    )
    client = UrllibHttpClient(max_retries=0)
    response = client.request(
        "POST",
        live_http_server.base_url + "/echo",
        json_body={"answer": "٧"},
    )
    assert response.json()["ok"] is True
    request = live_http_server.requests[-1]
    assert b'"answer"' in request["body"]
    assert request["headers"]["Content-Type"] == "application/json"


def test_http_retries_429_then_succeeds(live_http_server):
    calls = {"count": 0}

    def route(_handler):
        calls["count"] += 1
        if calls["count"] == 1:
            return 429, {"Retry-After": "0"}, {"error": "slow down"}
        return 200, {}, {"ok": True}

    live_http_server.routes[("GET", "/retry")] = route
    client = UrllibHttpClient(max_retries=1, backoff_s=0.0)
    response = client.request("GET", live_http_server.base_url + "/retry")
    assert response.json() == {"ok": True}
    assert calls["count"] == 2


def test_http_4xx_is_not_retried(live_http_server):
    calls = {"count": 0}

    def route(_handler):
        calls["count"] += 1
        return 400, {}, {"error": "bad"}

    live_http_server.routes[("GET", "/bad")] = route
    client = UrllibHttpClient(max_retries=2, backoff_s=0.0)
    with pytest.raises(HttpError, match="HTTP 400"):
        client.request("GET", live_http_server.base_url + "/bad")
    assert calls["count"] == 1


def test_http_non_idempotent_request_is_not_retried(live_http_server):
    calls = {"count": 0}

    def route(_handler):
        calls["count"] += 1
        return 500, {}, {"error": "down"}

    live_http_server.routes[("POST", "/once")] = route
    client = UrllibHttpClient(max_retries=2, backoff_s=0.0)
    with pytest.raises(HttpError):
        client.request(
            "POST", live_http_server.base_url + "/once", json_body={}, idempotent=False
        )
    assert calls["count"] == 1


def test_http_rejects_bad_scheme_and_ambiguous_body():
    client = UrllibHttpClient()
    with pytest.raises(HttpTransportError, match="unsupported URL"):
        client.request("GET", "file:///etc/passwd")
    with pytest.raises(ValueError, match="mutually exclusive"):
        client.request("POST", "https://example.com", json_body={}, data=b"x")


def test_http_invalid_json_and_oversized_response(live_http_server):
    live_http_server.routes[("GET", "/text")] = (200, {}, "not-json")
    client = UrllibHttpClient(max_retries=0)
    with pytest.raises(EngagementEngineError, match="valid UTF-8 JSON"):
        client.request("GET", live_http_server.base_url + "/text").json()

    live_http_server.routes[("GET", "/large")] = (200, {}, "x" * 100)
    with pytest.raises(HttpTransportError, match="exceeds"):
        UrllibHttpClient(max_retries=0, max_body_bytes=10).request(
            "GET", live_http_server.base_url + "/large"
        )


def test_http_redacts_credentials_in_urls():
    url = "https://x.test/a?access_token=secret&key=abc&q=1"
    redacted = redact_url(url)
    assert "secret" not in redacted
    assert "abc" not in redacted
    assert "q=1" in redacted
    error = HttpError("GET", url, 500, "boom")
    assert "secret" not in str(error)
    assert "access_token=" in str(error)


def test_http_helpers():
    assert with_query("https://x.test/a", {"a": 1, "b": None}) == "https://x.test/a?a=1"
    assert with_query("https://x.test/a?z=1", {"a": 1}) == "https://x.test/a?z=1&a=1"
    assert bearer(" token ") == {"Authorization": "Bearer  token "}
    with pytest.raises(EngagementEngineError):
        bearer(" ")
    assert "Accept" in json_headers("abc")
    assert "Authorization" in json_headers("abc")
    assert "Authorization" not in json_headers()
