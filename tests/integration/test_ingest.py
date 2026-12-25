"""ingest.main.handler against local Postgres, with a fake Greenhouse response."""

import html
import json
import logging
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session, sessionmaker

from ingest import main
from shared.integrations.ats import greenhouse
from shared.integrations.ats.http_client import FetchFailed
from shared.models import Company, Job


def posting(id: int, **overrides: Any) -> dict[str, Any]:
    """The fields ingest uses, shaped like the public job board API's response"""
    return {
        "id": id,
        "absolute_url": f"https://job-boards.greenhouse.io/acme/jobs/{id}",
        "title": "Software Engineer",
        "location": {"name": "Sydney, NSW"},
        "updated_at": "2026-12-08T15:56:59-05:00",
        "content": html.escape("<p>Build &amp; run things</p>"),
        "departments": [{"id": 1, "name": "Engineering", "child_ids": [], "parent_id": None}],
    } | overrides


class FakeBoard:
    def __init__(self) -> None:
        self.postings: list[dict[str, Any]] = []
        self.error: Exception | None = None
        self.urls: list[str] = []

    def get_json(self, url: str, params: dict[str, str]) -> dict[str, Any]:
        self.urls.append(url)
        if self.error:
            raise self.error
        return {"jobs": self.postings, "meta": {"total": len(self.postings)}}


@pytest.fixture
def board(monkeypatch: pytest.MonkeyPatch) -> FakeBoard:
    fake = FakeBoard()
    monkeypatch.setattr(greenhouse, "get_json", fake.get_json)
    return fake


@pytest.fixture(autouse=True)
def test_database(monkeypatch: pytest.MonkeyPatch, clean_engine: Engine) -> None:
    monkeypatch.setattr(
        main, "SessionLocal", sessionmaker(bind=clean_engine, expire_on_commit=False)
    )


@pytest.fixture
def company(session: Session) -> Company:
    company = Company(name="Acme", slug="acme", ats="greenhouse", board_token="acme")
    session.add(company)
    session.commit()
    return company


def ingest(company: Company, **overrides: Any) -> dict[str, Any]:
    message = {
        "company_id": company.id,
        "ats": "greenhouse",
        "board_token": "acme",
        "screening_criteria": None,
    }
    return main.handler({"Records": [{"body": json.dumps(message | overrides)}]}, None)


def stored(session: Session) -> dict[str, Job]:
    session.expire_all()
    return {job.ats_job_id: job for job in session.scalars(select(Job).order_by(Job.id))}


def open_ids(session: Session, company: Company) -> set[str]:
    jobs = stored(session)
    return {id for id, job in jobs.items() if job.last_seen_at == company.last_fetch_at}


def test_stores_normalized_unscreened_jobs(
    session: Session, company: Company, board: FakeBoard
) -> None:
    board.postings = [posting(1), posting(2, departments=[{"name": "No Department"}])]

    assert ingest(company) == {"statusCode": 200, "message": "Ingested 2 jobs"}

    assert board.urls == ["https://boards-api.greenhouse.io/v1/boards/acme/jobs"]
    # Identical text under two ids is two jobs.
    first, second = stored(session).values()
    assert first.title_norm == "software engineer"
    assert first.description_text == "Build & run things"
    assert first.locations == [
        {"text": "Sydney, NSW", "city": "Sydney", "region": "NSW", "country": "AU"}
    ]
    assert first.attributes == {"department": {"value": "Engineering", "source": "ats"}}
    assert second.attributes == {}
    assert first.ats_updated_at == datetime(2026, 12, 8, 20, 56, 59, tzinfo=UTC)
    assert first.screening is None
    assert first.first_seen_at == first.last_seen_at == company.last_fetch_at


def test_edited_posting_updates_the_same_job(
    session: Session, company: Company, board: FakeBoard, caplog: pytest.LogCaptureFixture
) -> None:
    board.postings = [posting(1), posting(2)]
    ingest(company)
    before = {id: (job.id, job.first_seen_at) for id, job in stored(session).items()}

    board.postings = [
        posting(1, content=html.escape("<p>New text</p>")),
        posting(2, content=html.escape("<div>Build &amp; run\n things</div>")),  # markup only
    ]
    ingest(company)

    jobs = stored(session)
    assert {id: (job.id, job.first_seen_at) for id, job in jobs.items()} == before
    assert jobs["1"].description_text == "New text"
    record = caplog.records[-1]
    assert (record.seen, record.new, record.changed, record.closed) == (2, 0, 1, 0)


def test_only_the_first_fetch_is_backlog(
    session: Session, company: Company, board: FakeBoard
) -> None:
    board.postings = [posting(1)]
    ingest(company)
    board.postings = [posting(1), posting(2)]
    ingest(company)

    assert {id: job.is_backlog for id, job in stored(session).items()} == {"1": True, "2": False}


def test_missing_posting_closes_and_can_reopen(
    session: Session, company: Company, board: FakeBoard, caplog: pytest.LogCaptureFixture
) -> None:
    board.postings = [posting(1), posting(2)]
    ingest(company)
    board.postings = [posting(1)]
    ingest(company)
    assert open_ids(session, company) == {"1"}
    assert caplog.records[-1].closed == 1

    board.postings = []
    ingest(company)
    assert open_ids(session, company) == set()
    # Job 2 was already closed, so only job 1 counts.
    assert caplog.records[-1].closed == 1

    board.postings = [posting(1), posting(2)]
    ingest(company)
    assert open_ids(session, company) == {"1", "2"}
    assert len(stored(session)) == 2


def test_failed_fetch_changes_nothing(
    session: Session, company: Company, board: FakeBoard, caplog: pytest.LogCaptureFixture
) -> None:
    board.postings = [posting(1)]
    ingest(company)
    session.refresh(company)
    fetched_at = company.last_fetch_at

    board.error = FetchFailed("board not found", 404)
    result = ingest(company)

    assert result == {"statusCode": 502, "message": "Fetch failed: board not found"}
    record = caplog.records[-1]
    assert (record.reason, record.http_status) == ("board not found", 404)
    assert record.company_id == company.id
    assert open_ids(session, company) == {"1"}
    assert company.last_fetch_at == fetched_at


def test_unexpected_error_raises_for_sqs_to_retry(
    session: Session, company: Company, board: FakeBoard
) -> None:
    board.postings = [{"id": 1}]

    with pytest.raises(KeyError):
        ingest(company)

    session.refresh(company)
    assert company.last_fetch_at is None
    assert stored(session) == {}


@pytest.mark.parametrize("ats", ["lever", "ashby"])
def test_other_ats_is_logged_and_skipped(
    company: Company, board: FakeBoard, caplog: pytest.LogCaptureFixture, ats: str
) -> None:
    with caplog.at_level(logging.WARNING):
        assert ingest(company, ats=ats)["statusCode"] == 200

    assert board.urls == []
    [record] = caplog.records
    assert (record.levelname, record.ats) == ("WARNING", ats)


def test_board_changed_since_dispatch_stores_nothing(
    session: Session, company: Company, board: FakeBoard
) -> None:
    board.postings = [posting(1)]

    result = ingest(company, board_token="old-board")

    assert result == {"statusCode": 200, "message": "Out-of-date fetch"}
    session.refresh(company)
    assert company.last_fetch_at is None
    assert stored(session) == {}


def test_older_fetch_does_not_overwrite_a_newer_one(
    session: Session, company: Company, board: FakeBoard
) -> None:
    newer = datetime.now(UTC) + timedelta(minutes=5)
    company.last_fetch_at = newer
    session.commit()
    board.postings = [posting(1)]

    ingest(company)

    session.refresh(company)
    assert company.last_fetch_at == newer
    assert stored(session) == {}
