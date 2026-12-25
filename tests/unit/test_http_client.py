from collections.abc import Callable

import httpx
import pytest

from shared.integrations.ats import http_client
from shared.integrations.ats.http_client import FetchFailed, get_json


@pytest.fixture
def sleeps(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    calls: list[float] = []
    monkeypatch.setattr("time.sleep", calls.append)
    return calls


@pytest.fixture
def respond(monkeypatch: pytest.MonkeyPatch) -> Callable[..., list[httpx.Request]]:
    """Queue responses (or exceptions) and get back the list of requests made"""

    def queue(*responses: httpx.Response | Exception) -> list[httpx.Request]:
        remaining, requests = list(responses), []

        def handle(request: httpx.Request) -> httpx.Response:
            requests.append(request)
            response = remaining.pop(0)
            if isinstance(response, Exception):
                raise response
            return response

        monkeypatch.setattr(
            http_client,
            "client",
            httpx.Client(transport=httpx.MockTransport(handle), headers=http_client.client.headers),
        )
        return requests

    return queue


def test_retries_then_succeeds(respond: Callable, sleeps: list[float]) -> None:
    requests = respond(
        httpx.ReadTimeout("slow"), httpx.Response(503), httpx.Response(200, json={"jobs": []})
    )

    assert get_json("https://ats.test/jobs", {"content": "true"}) == {"jobs": []}
    assert [str(r.url) for r in requests] == ["https://ats.test/jobs?content=true"] * 3
    assert requests[0].headers["User-Agent"] == "job-discovery-bot/1.0"
    assert 2 <= sleeps[0] < 3 and 4 <= sleeps[1] < 5


def test_rate_limited_after_every_attempt(respond: Callable, sleeps: list[float]) -> None:
    respond(
        httpx.Response(429, headers={"Retry-After": "12"}),
        httpx.Response(429, headers={"Retry-After": "9999"}),
        httpx.Response(429),
    )

    with pytest.raises(FetchFailed) as exc_info:
        get_json("https://ats.test/jobs", {})

    assert (exc_info.value.reason, exc_info.value.http_status) == ("rate limited", 429)
    # Retry-After (capped at 30) plus the backoff.
    assert 14 <= sleeps[0] < 15 and 34 <= sleeps[1] < 35


@pytest.mark.parametrize(
    ("status", "reason"), [(404, "board not found"), (403, "unexpected response")]
)
def test_client_errors_are_not_retried(
    respond: Callable, sleeps: list[float], status: int, reason: str
) -> None:
    requests = respond(httpx.Response(status))

    with pytest.raises(FetchFailed, match=reason):
        get_json("https://ats.test/jobs", {})

    assert len(requests) == 1
    assert sleeps == []
