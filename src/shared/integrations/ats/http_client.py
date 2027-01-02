"""GET JSON from an ATS, retrying what is worth retrying."""

from typing import Any

import httpx
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exception,
    wait_exponential_jitter,
)

MAX_ATTEMPTS = 3
# Longest Retry-After to honor, so retries fit in the function's timeout.
MAX_RETRY_AFTER_SECONDS = 30

client = httpx.Client(timeout=20, headers={"User-Agent": "job-discovery-bot/1.0"})


class FetchFailed(Exception):
    """The ATS did not return the board."""

    def __init__(self, reason: str, http_status: int | None = None) -> None:
        self.reason = reason
        self.http_status = http_status
        super().__init__(reason)


class TemporaryFailure(FetchFailed):
    """A failure worth retrying, ``retry_after`` seconds later than the usual backoff."""

    def __init__(self, reason: str, http_status: int | None = None, retry_after: int = 0) -> None:
        self.retry_after = retry_after
        super().__init__(reason, http_status)


@retry(
    retry=retry_if_exception_type(TemporaryFailure),
    stop=stop_after_attempt(MAX_ATTEMPTS),
    wait=wait_exponential_jitter(multiplier=2, jitter=1)
    + wait_exception(lambda e: getattr(e, "retry_after", 0)),
    reraise=True,
)
def get_json(url: str, params: dict[str, str]) -> Any:
    """Return the JSON body, or raise FetchFailed once retrying can't help"""
    try:
        response = client.get(url, params=params)
    except httpx.TimeoutException as e:
        raise TemporaryFailure("timeout") from e
    except httpx.TransportError as e:
        raise TemporaryFailure("connection error") from e

    status = response.status_code
    if status == 200:
        return response.json()
    if status == 404:
        raise FetchFailed("board not found", status)
    if status == 429 or status >= 500:
        retry_after = response.headers.get("Retry-After", "")
        raise TemporaryFailure(
            "rate limited" if status == 429 else "server error",
            status,
            min(int(retry_after), MAX_RETRY_AFTER_SECONDS) if retry_after.isdecimal() else 0,
        )
    raise FetchFailed("unexpected response", status)
