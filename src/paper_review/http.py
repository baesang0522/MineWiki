"""Bounded, retrying HTTP access shared by remote Phase 1 clients."""

import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Protocol
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import httpx

from paper_review.config import HttpSettings
from paper_review.storage.http_cache import HttpCacheMetadata, HttpResponseCache

_SENSITIVE_QUERY_KEYS = {"api_key", "apikey", "key", "mailto", "token"}


class HttpError(RuntimeError):
    """Raised for bounded transport, status, size, or content validation failures."""


class HttpTransport(Protocol):
    """Injectable HTTP transport used by unit tests and the httpx adapter."""

    def get(
        self,
        url: str,
        *,
        params: Mapping[str, str] | None,
        headers: Mapping[str, str],
        timeout: httpx.Timeout,
    ) -> httpx.Response:
        """Issue one GET request and return a fully buffered response."""
        ...


class HttpxTransport:
    """Default transport using a reusable ``httpx.Client``."""

    def __init__(self) -> None:
        self.client = httpx.Client(follow_redirects=True)

    def get(
        self,
        url: str,
        *,
        params: Mapping[str, str] | None,
        headers: Mapping[str, str],
        timeout: httpx.Timeout,
    ) -> httpx.Response:
        """Delegate one GET request to httpx."""
        return self.client.get(url, params=params, headers=headers, timeout=timeout)


@dataclass(frozen=True)
class RetrievedResponse:
    """Validated response content plus cache provenance."""

    body: bytes
    metadata: HttpCacheMetadata
    cache_hit: bool

    def text(self) -> str:
        """Decode the already validated UTF-8 response."""
        return self.body.decode("utf-8")


def safe_request_url(url: str, params: Mapping[str, str] | None = None) -> str:
    """Return a normalized request URL with credentials and PII redacted."""
    parts = urlsplit(url)
    values = list(parse_qsl(parts.query, keep_blank_values=True))
    if params:
        values.extend(params.items())
    safe_values = [
        (key, "REDACTED" if key.lower() in _SENSITIVE_QUERY_KEYS else value)
        for key, value in values
    ]
    return urlunsplit(
        (parts.scheme.lower(), parts.netloc.lower(), parts.path, urlencode(sorted(safe_values)), "")
    )


class CachedHttpClient:
    """Fetch and cache bounded public responses with limited retries."""

    def __init__(
        self,
        settings: HttpSettings,
        cache: HttpResponseCache,
        transport: HttpTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.settings = settings
        self.cache = cache
        self.transport = transport or HttpxTransport()
        self.sleep = sleep

    def get(
        self,
        *,
        source: str,
        url: str,
        params: Mapping[str, str] | None = None,
        expected_content_types: tuple[str, ...],
        suffix: str,
        parser_version: str,
        use_cache: bool = True,
        require_utf8: bool = True,
        max_response_bytes: int | None = None,
    ) -> RetrievedResponse:
        """Return a cached or freshly validated public GET response.

        Raises:
            HttpError: After bounded retries, invalid status/content, or oversized body.
        """
        safe_url = safe_request_url(url, params)
        if use_cache:
            cached = self.cache.load(source, safe_url, parser_version, suffix)
            if cached is not None:
                return RetrievedResponse(cached.body, cached.metadata, True)

        timeout = httpx.Timeout(
            connect=self.settings.connect_timeout_seconds,
            read=self.settings.read_timeout_seconds,
            write=self.settings.read_timeout_seconds,
            pool=self.settings.connect_timeout_seconds,
        )
        headers = {"User-Agent": self.settings.user_agent, "Accept-Encoding": "identity"}
        last_error: Exception | None = None
        for attempt in range(self.settings.retries + 1):
            try:
                response = self.transport.get(url, params=params, headers=headers, timeout=timeout)
                if response.status_code == 429 or 500 <= response.status_code < 600:
                    raise HttpError(f"{source} HTTP {response.status_code}: {safe_url}")
                if not 200 <= response.status_code < 300:
                    raise HttpError(f"{source} HTTP {response.status_code}: {safe_url}")
                content_type = response.headers.get("content-type", "").lower()
                if not any(value in content_type for value in expected_content_types):
                    raise HttpError(f"{source} content-type 오류: {content_type or 'missing'}")
                try:
                    declared_size = int(response.headers.get("content-length", "0") or 0)
                except ValueError as exc:
                    raise HttpError(f"{source} content-length 오류") from exc
                size_limit = max_response_bytes or self.settings.max_response_bytes
                if declared_size > size_limit:
                    raise HttpError(f"{source} 응답 크기 제한 초과: {declared_size}")
                body = response.content
                if len(body) > size_limit:
                    raise HttpError(f"{source} 응답 크기 제한 초과: {len(body)}")
                if require_utf8:
                    body.decode("utf-8")
                stored = self.cache.store(
                    source=source,
                    safe_url=safe_url,
                    parser_version=parser_version,
                    suffix=suffix,
                    body=body,
                    status=response.status_code,
                    content_type=content_type,
                    etag=response.headers.get("etag"),
                    last_modified=response.headers.get("last-modified"),
                )
                return RetrievedResponse(stored.body, stored.metadata, False)
            except (
                httpx.TimeoutException,
                httpx.TransportError,
                UnicodeDecodeError,
                HttpError,
            ) as exc:
                last_error = exc
                retryable = isinstance(exc, (httpx.TimeoutException, httpx.TransportError)) or (
                    isinstance(exc, HttpError) and ("HTTP 429" in str(exc) or "HTTP 5" in str(exc))
                )
                if attempt >= self.settings.retries or not retryable:
                    break
                self.sleep(min(0.5 * (2**attempt), 5.0))
        raise HttpError(f"{source} 요청 실패: {last_error}") from last_error
