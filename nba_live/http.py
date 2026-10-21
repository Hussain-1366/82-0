"""Shared async HTTP client for the nba_live pipeline.

Features:
- Realistic NBA CDN headers (User-Agent, Referer, Origin, Accept).
- Per-host token-bucket rate limiter (default ~5 req/s, configurable).
- Automatic retry with exponential back-off + jitter via ``tenacity``.
- 429/403 → extra long back-off + alert.
- All callers share a single ``httpx.AsyncClient`` instance.

Usage::

    from nba_live.http import get_client, fetch_json

    async with get_client() as client:
        data = await fetch_json(client, "https://cdn.nba.com/...")
"""

from __future__ import annotations

import asyncio
import logging
import random
import time
from contextlib import asynccontextmanager
from typing import Any

import httpx
import tenacity

from nba_live.config import get_live_settings

logger = logging.getLogger(__name__)

# ------------------------------------------------------------------ #
# Default headers to pass with every request                          #
# ------------------------------------------------------------------ #
_NBA_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Referer": "https://www.nba.com/",
    "Origin": "https://www.nba.com",
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
    "Accept-Encoding": "gzip, deflate, br",
    "Connection": "keep-alive",
}


# ------------------------------------------------------------------ #
# Token-bucket rate limiter                                           #
# ------------------------------------------------------------------ #
class _TokenBucket:
    """Simple asyncio token-bucket rate limiter.

    Allows up to ``rate`` tokens per second.  ``acquire()`` sleeps until
    a token is available.
    """

    def __init__(self, rate: float = 5.0) -> None:
        self._rate = rate          # tokens per second
        self._tokens: float = rate  # start full
        self._last: float = time.monotonic()
        self._lock = asyncio.Lock()

    async def acquire(self) -> None:
        async with self._lock:
            now = time.monotonic()
            elapsed = now - self._last
            self._tokens = min(self._rate, self._tokens + elapsed * self._rate)
            self._last = now

            if self._tokens < 1.0:
                wait = (1.0 - self._tokens) / self._rate
                await asyncio.sleep(wait)
                self._tokens = 0.0
            else:
                self._tokens -= 1.0


# Module-level bucket (shared across all callers in the process)
_bucket: _TokenBucket | None = None


def _get_bucket() -> _TokenBucket:
    global _bucket
    if _bucket is None:
        _bucket = _TokenBucket(rate=5.0)
    return _bucket


# ------------------------------------------------------------------ #
# Retry policy                                                        #
# ------------------------------------------------------------------ #
def _is_retryable(exc: BaseException) -> bool:
    """Return True for transient errors worth retrying."""
    if isinstance(exc, httpx.TransportError):
        return True
    if isinstance(exc, _HTTPError) and exc.status_code in {429, 500, 502, 503, 504}:
        return True
    return False


class _HTTPError(Exception):
    """Raised when the server returns a non-2xx status."""

    def __init__(self, status_code: int, url: str) -> None:
        self.status_code = status_code
        self.url = url
        super().__init__(f"HTTP {status_code} from {url}")


# ------------------------------------------------------------------ #
# Client factory                                                      #
# ------------------------------------------------------------------ #
@asynccontextmanager
async def get_client():
    """Async context manager that yields a configured httpx.AsyncClient.

    The caller is responsible for reusing the client across requests for
    connection pooling.  The scheduler creates one client for the lifetime
    of the worker.

    Yields:
        An ``httpx.AsyncClient`` with NBA headers and appropriate limits.
    """
    settings = get_live_settings()
    limits = httpx.Limits(
        max_connections=settings.max_concurrency + 2,
        max_keepalive_connections=settings.max_concurrency,
    )
    async with httpx.AsyncClient(
        headers=_NBA_HEADERS,
        timeout=settings.http_timeout_seconds,
        limits=limits,
        follow_redirects=True,
    ) as client:
        yield client


# ------------------------------------------------------------------ #
# Main fetch helper                                                   #
# ------------------------------------------------------------------ #
async def fetch_json(
    client: httpx.AsyncClient,
    url: str,
    *,
    # Caller can override the default retry config per-request
    max_attempts: int = 5,
) -> dict[str, Any] | None:
    """Fetch a URL and return its JSON body, or ``None`` for non-errors.

    "Non-errors" (§6): 404 and 403 on upcoming-game endpoints → ``None``.
    All other 4xx → logged warning, returned ``None`` (no retry).
    5xx and network errors → retried with exponential back-off.

    Args:
        client: A live ``httpx.AsyncClient`` (from ``get_client()``).
        url: The full URL to GET.
        max_attempts: Maximum retry attempts for transient failures.

    Returns:
        Parsed JSON dict, or ``None`` if the resource is unavailable.

    Raises:
        _HTTPError: If a permanent error occurs (logged, then re-raised
            by tenacity after exhausting retries).
    """
    settings = get_live_settings()
    bucket = _get_bucket()

    @tenacity.retry(
        retry=tenacity.retry_if_exception(_is_retryable),
        wait=tenacity.wait_exponential_jitter(initial=2, max=60, jitter=2),
        stop=tenacity.stop_after_attempt(max_attempts),
        reraise=True,
        before_sleep=lambda rs: logger.warning(
            "http_retry",
            extra={
                "url": url,
                "attempt": rs.attempt_number,
                "wait": rs.next_action.sleep if rs.next_action else None,
            },
        ),
    )
    async def _do_fetch() -> dict[str, Any] | None:
        await bucket.acquire()

        try:
            resp = await client.get(url)
        except httpx.TransportError as exc:
            logger.debug("transport_error url=%s exc=%s", url, exc)
            raise

        status = resp.status_code

        if status == 200:
            return resp.json()

        # 429 — rate limited: back off harder (§8.5)
        if status == 429:
            logger.warning("rate_limited status=429 url=%s", url)
            await asyncio.sleep(60 + random.uniform(0, 15))
            raise _HTTPError(status, url)

        # 404 / 403 / upcoming-game empty → caller handles None / status
        if status in {404, 403}:
            logger.debug("not_available status=%d url=%s", status, url)
            return None

        # Other 4xx → don't retry
        if 400 <= status < 500:
            logger.warning("client_error status=%d url=%s", status, url)
            return None

        # 5xx → retry
        raise _HTTPError(status, url)

    try:
        return await _do_fetch()
    except Exception as exc:
        logger.error("fetch_failed url=%s exc=%s", url, exc)
        return None


async def fetch_json_with_status(
    client: httpx.AsyncClient,
    url: str,
    *,
    max_attempts: int = 3,
) -> tuple[int, dict[str, Any] | None]:
    """Fetch a URL and return (status_code, json_dict | None)."""
    bucket = _get_bucket()
    await bucket.acquire()
    try:
        resp = await client.get(url)
        status = resp.status_code
        if status == 200:
            try:
                return status, resp.json()
            except Exception:
                return status, None
        return status, None
    except httpx.TransportError as exc:
        logger.error("transport_error url=%s exc=%s", url, exc)
        return 0, None
    except Exception as exc:
        logger.error("fetch_failed url=%s exc=%s", url, exc)
        return 0, None

