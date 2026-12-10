"""Small HTTP boundary used by production Puzzle Studio and platform adapters.

The engine deliberately depends on the ``HttpClient`` protocol rather than a
third-party HTTP library. This keeps the core install dependency-free and lets
tests exercise the real request/retry code against a local HTTP server.
"""

from __future__ import annotations

import json
import time
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Protocol
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse
from urllib.request import Request, urlopen

from ..errors import EngagementEngineError


class HttpError(EngagementEngineError):
    """A non-success HTTP response with a safe, bounded error body."""

    def __init__(self, method: str, url: str, status: int, body: str) -> None:
        self.method = method
        self.url = redact_url(url)
        self.status = status
        self.body = body[-2000:]
        super().__init__(f"{method} {self.url} -> HTTP {status}: {self.body}")


class HttpTransportError(EngagementEngineError):
    """The request could not reach the remote service."""


@dataclass(frozen=True)
class HttpResponse:
    status: int
    headers: Mapping[str, str]
    body: bytes

    def json(self) -> Any:
        if not self.body:
            return None
        try:
            return json.loads(self.body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise EngagementEngineError(
                f"response is not valid UTF-8 JSON: {exc}"
            ) from exc


class HttpClient(Protocol):
    def request(
        self,
        method: str,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        json_body: Any = None,
        data: bytes | None = None,
        timeout: float | None = None,
        idempotent: bool = True,
    ) -> HttpResponse: ...


@dataclass
class UrllibHttpClient:
    """Bounded, retrying HTTP client built on the standard library.

    Retries are limited to transport failures, HTTP 429 and HTTP 5xx. A 4xx
    response is returned to the caller as an error and is never retried.
    """

    timeout: float = 30.0
    max_retries: int = 2
    backoff_s: float = 0.25
    max_body_bytes: int = 16 * 1024 * 1024
    user_agent: str = "puzzle-engagement-engine/0.2"
    sleep: Any = field(default=time.sleep)

    def request(
        self,
        method: str,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        json_body: Any = None,
        data: bytes | None = None,
        timeout: float | None = None,
        idempotent: bool = True,
    ) -> HttpResponse:
        parsed = urlparse(url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise HttpTransportError(f"unsupported URL: {redact_url(url)!r}")
        if json_body is not None and data is not None:
            raise ValueError("json_body and data are mutually exclusive")

        request_headers = {"User-Agent": self.user_agent, **(headers or {})}
        payload = data
        if json_body is not None:
            payload = json.dumps(json_body, ensure_ascii=False).encode("utf-8")
            request_headers.setdefault("Content-Type", "application/json")

        attempts = self.max_retries + 1 if idempotent else 1
        last_error: Exception | None = None
        for attempt in range(attempts):
            request = Request(
                url,
                data=payload,
                headers=request_headers,
                method=method.upper(),
            )
            try:
                with urlopen(request, timeout=timeout or self.timeout) as response:
                    body = response.read(self.max_body_bytes + 1)
                    if len(body) > self.max_body_bytes:
                        raise HttpTransportError(
                            f"response from {redact_url(url)} exceeds {self.max_body_bytes} bytes"
                        )
                    return HttpResponse(
                        status=response.status,
                        headers=dict(response.headers.items()),
                        body=body,
                    )
            except HTTPError as exc:
                body = exc.read(self.max_body_bytes + 1).decode(
                    "utf-8", errors="replace"
                )
                if exc.code not in {429, 500, 502, 503, 504}:
                    raise HttpError(method.upper(), url, exc.code, body) from exc
                last_error = HttpError(method.upper(), url, exc.code, body)
                retry_after = exc.headers.get("Retry-After") if exc.headers else None
                delay = _retry_delay(retry_after, self.backoff_s, attempt)
            except (URLError, TimeoutError, OSError) as exc:
                last_error = HttpTransportError(
                    f"{method.upper()} {redact_url(url)}: {exc}"
                )
                delay = self.backoff_s * (2**attempt)
            if attempt + 1 < attempts:
                self.sleep(delay)
        assert last_error is not None
        raise last_error


def redact_url(url: str) -> str:
    parsed = urlparse(url)
    sensitive = {"access_token", "api_key", "key", "token", "secret"}
    query = [
        (key, "***" if key.lower() in sensitive else value)
        for key, value in parse_qsl(parsed.query, keep_blank_values=True)
    ]
    netloc = parsed.netloc
    if "@" in netloc:
        netloc = "***@" + netloc.rsplit("@", 1)[1]
    return urlunparse(parsed._replace(netloc=netloc, query=urlencode(query)))


def _retry_delay(retry_after: str | None, backoff: float, attempt: int) -> float:
    if retry_after:
        try:
            return min(60.0, max(0.0, float(retry_after)))
        except ValueError:
            pass
    return backoff * (2**attempt)


def with_query(url: str, params: Mapping[str, Any]) -> str:
    query = urlencode(
        {key: value for key, value in params.items() if value is not None}
    )
    if not query:
        return url
    separator = "&" if "?" in url else "?"
    return f"{url}{separator}{query}"


def bearer(token: str) -> dict[str, str]:
    if not token or not token.strip():
        raise EngagementEngineError("an access token is required")
    return {"Authorization": f"Bearer {token}"}


def json_headers(token: str | None = None) -> dict[str, str]:
    headers = {"Accept": "application/json", "Content-Type": "application/json"}
    if token:
        headers.update(bearer(token))
    return headers
