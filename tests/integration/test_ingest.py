"""ingest.main.handler against local Postgres, with a fake Greenhouse response."""

import html
import json
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session, sessionmaker

from ingest import main
from shared.integrations.ats import greenhouse
from shared.integrations.ats.http_client import FetchFailed, TemporaryFailure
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
        self.pay: dict[str, list[dict[str, Any]] | Exception] = {}

    def get_json(self, url: str, params: dict[str, str]) -> dict[str, Any]:
        self.urls.append(url)
        if self.error:
            raise self.error
        if "pay_transparency" in params:
            pay = self.pay.get(url.rsplit("/", 1)[1], [])
            if isinstance(pay, Exception):
                raise pay
            return {"pay_input_ranges": pay}
        return {"jobs": self.postings, "meta": {"total": len(self.postings)}}

    def pay_requests(self) -> list[str]:
        """Ids of the postings whose pay was requested since the last call"""
        ids = [url.rsplit("/", 1)[1] for url in self.urls if not url.endswith("/jobs")]
        self.urls.clear()
        return ids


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


RULES = {
    "title": {"allow": ["software engineer"]},
    "salary": {"currency": "AUD", "min_annual": 100000},
}
LOW_PAY = [{"min_cents": 7000000, "max_cents": 8000000, "currency_type": "AUD"}]


def outcomes(session: Session) -> dict[str, str | None]:
    return {
        id: job.screening["outcome"] if job.screening else None
        for id, job in stored(session).items()
    }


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


def test_changed_content_drops_what_the_evaluation_extracted(
    session: Session, company: Company, board: FakeBoard
) -> None:
    board.postings = [posting(1)]
    ingest(company)
    job = stored(session)["1"]
    from_ats = job.attributes
    job.attributes = from_ats | {"yoe_min": {"value": 3, "source": "llm"}}
    session.commit()

    ingest(company)
    assert "yoe_min" in stored(session)["1"].attributes

    board.postings = [posting(1, content="New text")]
    ingest(company)
    assert stored(session)["1"].attributes == from_ats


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
    with pytest.raises(FetchFailed):
        ingest(company)

    record = caplog.records[-1]
    assert (record.reason, record.http_status) == ("board not found", 404)
    assert record.company_id == company.id
    assert open_ids(session, company) == {"1"}
    assert company.last_fetch_at == fetched_at


def test_one_failing_company_does_not_affect_another(
    session: Session, company: Company, board: FakeBoard
) -> None:
    other = Company(name="Globex", slug="globex", ats="greenhouse", board_token="globex")
    session.add(other)
    session.commit()
    board.error = FetchFailed("board not found", 404)
    with pytest.raises(FetchFailed):
        ingest(company)

    board.error = None
    board.postings = [posting(1)]
    ingest(other, board_token="globex")

    session.refresh(company)
    session.refresh(other)
    assert [job.company_id for job in stored(session).values()] == [other.id]
    assert company.last_fetch_at is None
    assert other.last_fetch_at is not None


def test_unexpected_error_raises_for_sqs_to_retry(
    session: Session, company: Company, board: FakeBoard
) -> None:
    board.postings = [{"id": 1}]

    with pytest.raises(KeyError):
        ingest(company)

    session.refresh(company)
    assert company.last_fetch_at is None
    assert stored(session) == {}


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


def test_pay_is_fetched_for_title_passers_and_screened(
    session: Session, company: Company, board: FakeBoard, caplog: pytest.LogCaptureFixture
) -> None:
    board.postings = [posting(1), posting(2), posting(3, title="Accountant")]
    board.pay = {"1": LOW_PAY}

    ingest(company, screening_criteria=RULES)

    assert board.pay_requests() == ["1", "2"]
    assert outcomes(session) == {"1": "screened_out", "2": "candidate", "3": "screened_out"}
    salary = stored(session)["1"].attributes["salary"]
    assert (salary["min"], salary["max"], salary["source"]) == (70000, 80000, "ats")
    assert (caplog.records[-1].screened, caplog.records[-1].candidates) == (3, 1)

    # Unchanged jobs and rules (e.g. after a code-only deploy): nothing to screen or fetch.
    before = {id: job.screening for id, job in stored(session).items()}
    ingest(company, screening_criteria=RULES)
    assert board.pay_requests() == []
    assert {id: job.screening for id, job in stored(session).items()} == before
    assert caplog.records[-1].screened == 0


def test_changed_rules_rescreen_open_jobs_only(
    session: Session, company: Company, board: FakeBoard
) -> None:
    board.postings = [posting(1), posting(2)]
    board.pay = {"1": LOW_PAY, "2": LOW_PAY}
    ingest(company, screening_criteria=RULES)
    board.pay_requests()

    board.postings = [posting(1)]
    looser = RULES | {"salary": {"currency": "AUD", "min_annual": 80000}}
    ingest(company, screening_criteria=looser)

    assert outcomes(session) == {"1": "candidate", "2": "screened_out"}
    assert board.pay_requests() == []  # known since the first screening


def test_loosened_title_fetches_the_missing_pay(
    session: Session, company: Company, board: FakeBoard
) -> None:
    board.postings = [posting(1, title="Accountant")]
    board.pay = {"1": LOW_PAY}
    ingest(company, screening_criteria=RULES)
    assert board.pay_requests() == []

    ingest(company, screening_criteria=RULES | {"title": {"allow": ["accountant"]}})
    assert board.pay_requests() == ["1"]
    assert outcomes(session) == {"1": "screened_out"}


def test_jobs_stored_or_changed_without_rules_are_screened_by_the_next_valid_run(
    session: Session, company: Company, board: FakeBoard
) -> None:
    board.postings = [posting(1)]
    ingest(company, screening_criteria=RULES)
    board.postings = [posting(1, title="Accountant"), posting(2)]
    ingest(company)
    assert outcomes(session) == {"1": None, "2": None}

    ingest(company, screening_criteria=RULES)
    assert outcomes(session) == {"1": "screened_out", "2": "candidate"}


def test_missing_pay_page_leaves_only_that_job_for_the_next_run(
    session: Session, company: Company, board: FakeBoard
) -> None:
    board.postings = [posting(1), posting(2)]
    board.pay = {"1": FetchFailed("board not found", 404)}
    assert ingest(company, screening_criteria=RULES)["statusCode"] == 200
    assert outcomes(session) == {"1": None, "2": "candidate"}

    board.pay = {}
    ingest(company, screening_criteria=RULES)
    assert outcomes(session) == {"1": "candidate", "2": "candidate"}


def test_ats_outage_during_pay_fetch_fails_the_whole_fetch(
    session: Session, company: Company, board: FakeBoard
) -> None:
    board.postings = [posting(1)]
    board.pay = {"1": TemporaryFailure("rate limited", 429)}
    with pytest.raises(TemporaryFailure):
        ingest(company, screening_criteria=RULES)
    assert stored(session) == {}


def test_blocked_company(session: Session, company: Company, board: FakeBoard) -> None:
    board.postings = [posting(1)]
    ingest(company, screening_criteria=RULES | {"blocked_companies": ["ACME."]})
    assert outcomes(session) == {"1": "screened_out"}
