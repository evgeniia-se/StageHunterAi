"""Shared read-only HTTP transport with bounded retries and sanitized errors."""
from collections.abc import Callable
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import random
import time
from typing import Protocol

import httpx

from app.models import Collection


class SourceError(Exception):
    """Safe message containing no request URL, response body or credentials."""


class Source(Protocol):
    provider: str
    scope: str

    def collect(self) -> Collection: ...


class JsonClient:
    def __init__(self, client: httpx.Client, *, attempts: int = 3, sleep: Callable = time.sleep):
        self.client = client
        self.attempts = attempts
        self.sleep = sleep

    def get(self, url: str, params: dict):
        for attempt in range(self.attempts):
            delay = 2 ** attempt + random.random() / 4
            try:
                response = self.client.get(url, params=params)
            except httpx.RequestError:
                error = "Network request failed or timed out"
            else:
                status = response.status_code
                if status == 200:
                    try:
                        return response.json()
                    except (ValueError, UnicodeError):
                        raise SourceError("Invalid JSON response") from None
                if status not in {408, 429, 500, 502, 503, 504}:
                    raise SourceError(f"HTTP {status}")
                error = f"HTTP {status}"
                retry_after = response.headers.get("Retry-After")
                if retry_after:
                    try:
                        wait = float(retry_after)
                    except ValueError:
                        try:
                            date = parsedate_to_datetime(retry_after)
                            wait = (date - datetime.now(timezone.utc)).total_seconds()
                        except (TypeError, ValueError, OverflowError):
                            wait = 0
                    if wait > 30:
                        raise SourceError(f"HTTP {status}: retry deferred by server")
                    delay = max(delay, wait)
            if attempt + 1 == self.attempts:
                raise SourceError(error) from None
            self.sleep(delay)
        raise SourceError("Request failed")
