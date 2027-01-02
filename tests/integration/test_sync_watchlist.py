"""sync_watchlist.main.handler against local Postgres, with fake S3 and SQS clients."""

import io
import json
import logging
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from botocore.exceptions import ClientError
from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from shared.models import Company
from shared.settings.base import settings
from sync_watchlist import main

SCREENING_YAML = """
title: {allow: [software engineer, backend engineer]}
location: {accept: [{country: AU}], accept_remote: [AU]}
salary: {currency: AUD, min_annual: 150000}
blocked_companies: [Blocked Co]
"""


class FakeS3:
    """Serves one object per (bucket, key) and records each get_object call."""

    def __init__(self) -> None:
        self.objects: dict[tuple[str, str], bytes] = {}
        self.gets: list[tuple[str, str]] = []

    def put(self, key: str, body: str) -> None:
        self.objects[(settings.aws.bucket, key)] = body.encode()

    def get_object(self, Bucket: str, Key: str) -> dict[str, Any]:  # noqa: N803
        self.gets.append((Bucket, Key))
        if (Bucket, Key) not in self.objects:
            error = {"Error": {"Code": "NoSuchKey", "Message": "Not found"}}
            raise ClientError(error, "GetObject")
        return {"Body": io.BytesIO(self.objects[(Bucket, Key)])}


class FakeSqs:
    """Records each send_message_batch call; fails the entries whose Id is in fail_ids."""

    def __init__(self) -> None:
        self.batches: list[tuple[str, list[dict[str, str]]]] = []
        self.fail_ids: set[str] = set()

    def send_message_batch(self, QueueUrl: str, Entries: list[dict[str, str]]) -> dict[str, Any]:  # noqa: N803
        self.batches.append((QueueUrl, Entries))
        failed = [
            {"Id": e["Id"], "SenderFault": False, "Code": "InternalError"}
            for e in Entries
            if e["Id"] in self.fail_ids
        ]
        successful = [{"Id": e["Id"]} for e in Entries if e["Id"] not in self.fail_ids]
        response: dict[str, Any] = {"Successful": successful}
        if failed:
            response["Failed"] = failed
        return response

    @property
    def bodies(self) -> list[dict[str, Any]]:
        return [json.loads(e["MessageBody"]) for _, entries in self.batches for e in entries]


@pytest.fixture
def s3(monkeypatch: pytest.MonkeyPatch) -> FakeS3:
    fake = FakeS3()
    fake.put(main.SCREENING_KEY, SCREENING_YAML)
    monkeypatch.setattr(main, "s3_client", fake)
    return fake


@pytest.fixture
def sqs(monkeypatch: pytest.MonkeyPatch) -> FakeSqs:
    fake = FakeSqs()
    monkeypatch.setattr(main, "sqs_client", fake)
    return fake


@pytest.fixture(autouse=True)
def test_database(monkeypatch: pytest.MonkeyPatch, clean_engine: Engine) -> None:
    """Point the handler's SessionLocal at the emptied test database."""
    monkeypatch.setattr(
        main, "SessionLocal", sessionmaker(bind=clean_engine, expire_on_commit=False)
    )


def add_companies(session: Session, count: int, enabled: bool = True, start: int = 0) -> None:
    for i in range(start, start + count):
        session.add(
            Company(
                name=f"Company {i}",
                slug=f"company-{i}",
                ats=("greenhouse", "lever", "ashby")[i % 3],
                board_token=f"board-{i}",
                enabled=enabled,
            )
        )
    session.commit()


def test_sends_one_message_per_enabled_company(session: Session, s3: FakeS3, sqs: FakeSqs) -> None:
    session.add_all(
        [
            Company(name="Acme", slug="acme", ats="greenhouse", board_token="acme"),
            Company(name="Globex", slug="globex", ats="lever", board_token="globex"),
            Company(name="Off", slug="off", ats="ashby", board_token="off", enabled=False),
        ]
    )
    session.commit()
    acme_id, globex_id = (
        c.id for c in session.query(Company).filter(Company.enabled).order_by(Company.id)
    )

    result = main.handler({}, None)

    assert result == {"statusCode": 200, "message": "Dispatched 2 companies"}
    assert s3.gets == [
        (settings.aws.bucket, main.COMPANIES_KEY),
        (settings.aws.bucket, main.PROFILE_KEY),
        (settings.aws.bucket, main.SCREENING_KEY),
    ]
    assert [queue for queue, _ in sqs.batches] == [settings.aws.ingest_queue_url]
    _, entries = sqs.batches[0]
    assert [e["Id"] for e in entries] == [str(acme_id), str(globex_id)]

    acme, globex = sqs.bodies
    assert {k: acme[k] for k in ("company_id", "ats", "board_token")} == {
        "company_id": acme_id,
        "ats": "greenhouse",
        "board_token": "acme",
    }
    assert {k: globex[k] for k in ("company_id", "ats", "board_token")} == {
        "company_id": globex_id,
        "ats": "lever",
        "board_token": "globex",
    }


def test_every_message_carries_the_parsed_screening_criteria(
    session: Session, s3: FakeS3, sqs: FakeSqs
) -> None:
    add_companies(session, 3)

    main.handler({}, None)

    criteria = sqs.bodies[0]["screening_criteria"]
    assert all(body["screening_criteria"] == criteria for body in sqs.bodies)
    # Parsed through ScreeningRules, so defaults are filled in.
    assert criteria["title"]["allow"] == ["software engineer", "backend engineer"]
    assert criteria["title"]["avoid"] == []
    assert criteria["salary"] == {"currency": "AUD", "min_annual": 150000, "unknown": "keep"}
    assert criteria["blocked_companies"] == ["Blocked Co"]


def test_sends_batches_of_at_most_ten(session: Session, s3: FakeS3, sqs: FakeSqs) -> None:
    add_companies(session, 23)
    add_companies(session, 4, enabled=False, start=23)

    result = main.handler({}, None)

    assert result == {"statusCode": 200, "message": "Dispatched 23 companies"}
    assert [len(entries) for _, entries in sqs.batches] == [10, 10, 3]
    for _, entries in sqs.batches:
        ids = [e["Id"] for e in entries]
        assert len(set(ids)) == len(ids)
    sent_ids = [body["company_id"] for body in sqs.bodies]
    assert sent_ids == sorted(sent_ids)
    assert len(set(sent_ids)) == 23


def test_no_enabled_companies_sends_nothing(session: Session, s3: FakeS3, sqs: FakeSqs) -> None:
    add_companies(session, 2, enabled=False)

    result = main.handler({}, None)

    assert result == {"statusCode": 200, "message": "Dispatched 0 companies"}
    assert sqs.batches == []


@pytest.mark.parametrize(
    "screening_yaml",
    [
        pytest.param("title: [unclosed", id="malformed-yaml"),
        pytest.param("location: {accept_remote: [AU]}\n", id="missing-title"),
        pytest.param(SCREENING_YAML + "surprise: 1\n", id="unknown-field"),
        pytest.param(None, id="missing-file"),
    ],
)
def test_unusable_screening_criteria_sends_messages_without_rules(
    session: Session,
    s3: FakeS3,
    sqs: FakeSqs,
    caplog: pytest.LogCaptureFixture,
    screening_yaml: str | None,
) -> None:
    add_companies(session, 2)
    s3.objects.clear()
    if screening_yaml is not None:
        s3.put(main.SCREENING_KEY, screening_yaml)

    with caplog.at_level(logging.WARNING):
        result = main.handler({}, None)

    assert result == {"statusCode": 200, "message": "Dispatched 2 companies"}
    assert [body["screening_criteria"] for body in sqs.bodies] == [None, None]
    assert "Failed to load screening criteria, jobs will be stored unscreened" in caplog.messages


@pytest.mark.parametrize(
    ("profile", "detail"),
    [
        pytest.param(None, "NoSuchKey", id="missing-file"),
        pytest.param("resume: {summary: PRIVATE}\n", "resume.skills: missing", id="invalid"),
    ],
)
def test_unusable_profile_is_logged_without_its_content(
    session: Session,
    s3: FakeS3,
    sqs: FakeSqs,
    caplog: pytest.LogCaptureFixture,
    profile: str | None,
    detail: str,
) -> None:
    add_companies(session, 1)
    if profile is not None:
        s3.put(main.PROFILE_KEY, profile)

    assert main.handler({}, None)["message"] == "Dispatched 1 companies"

    [record] = [r for r in caplog.records if r.getMessage().startswith("Failed to load profile")]
    assert detail in record.detail
    assert "PRIVATE" not in record.detail


def test_valid_inputs_log_no_problem_and_no_rule_content(
    session: Session, s3: FakeS3, sqs: FakeSqs, caplog: pytest.LogCaptureFixture
) -> None:
    add_companies(session, 1)
    s3.put(main.COMPANIES_KEY, "companies: [{name: Company 0, ats: greenhouse, board: board-0}]")
    s3.put(main.PROFILE_KEY, Path("examples/profile.example.yml").read_text())

    main.handler({}, None)

    assert [r for r in caplog.records if r.levelno >= logging.WARNING] == []
    logged = " ".join(str(vars(r)) for r in caplog.records)
    assert "backend engineer" not in logged
    assert "Blocked Co" not in logged


def test_failed_sqs_entries_raise(
    session: Session, s3: FakeS3, sqs: FakeSqs, caplog: pytest.LogCaptureFixture
) -> None:
    add_companies(session, 12)
    first_id = session.query(Company.id).order_by(Company.id).first()[0]
    sqs.fail_ids = {str(first_id)}

    with caplog.at_level(logging.ERROR), pytest.raises(RuntimeError, match="1 SQS messages"):
        main.handler({}, None)

    # Stops at the failed batch instead of carrying on.
    assert len(sqs.batches) == 1
    [record] = caplog.records
    assert record.getMessage() == "Error dispatching companies"
    assert record.error == "RuntimeError"


def test_missing_queue_url_raises_before_any_work(
    monkeypatch: pytest.MonkeyPatch,
    session: Session,
    s3: FakeS3,
    sqs: FakeSqs,
    caplog: pytest.LogCaptureFixture,
) -> None:
    add_companies(session, 1)
    aws = settings.aws.model_copy(update={"ingest_queue_url": None})
    monkeypatch.setattr(main, "settings", settings.model_copy(update={"aws": aws}))

    with (
        caplog.at_level(logging.ERROR),
        pytest.raises(RuntimeError, match="AWS__INGEST_QUEUE_URL is not set"),
    ):
        main.handler({}, None)

    assert s3.gets == []
    assert sqs.batches == []
    [record] = caplog.records
    assert record.getMessage() == "Error dispatching companies"
    assert record.error == "RuntimeError"


def test_sync_upserts_the_list_and_disables_the_rest(
    session: Session, s3: FakeS3, sqs: FakeSqs
) -> None:
    fetched_at = datetime(2026, 1, 1, tzinfo=UTC)
    add_companies(session, 6)  # company-0..5, on greenhouse, lever, ashby, greenhouse, ...
    for company in session.query(Company):
        company.last_fetch_at = fetched_at
        company.enabled = company.slug != "company-0"
    session.commit()
    ids = {c.slug: c.id for c in session.query(Company)}
    s3.put(
        main.COMPANIES_KEY,
        """
companies:
  - {name: COMPANY 0, ats: greenhouse, board: board-0}                 # renamed, re-enabled
  - {name: Company 1, ats: lever, board: board-4}                      # swaps with company 4
  - {name: Company 4, ats: lever, board: board-1}
  - {name: Company 2, ats: ashby, board: board-2, enabled: false}      # paused
  - {name: Newcomer, ats: greenhouse, board: board-3}                  # takes a removed one's board
""",
    )

    for _ in range(2):  # Syncing the same list again changes nothing.
        main.sync_companies()

        session.expire_all()
        companies = {c.slug: c for c in session.query(Company)}
        assert {
            slug: (c.name, c.board_token, c.enabled, c.last_fetch_at)
            for slug, c in companies.items()
        } == {
            "company-0": ("COMPANY 0", "board-0", True, fetched_at),
            "company-1": ("Company 1", "board-4", True, None),
            "company-2": ("Company 2", "board-2", False, fetched_at),
            "company-3": ("Company 3", f"board-3#moved-{ids['company-3']}", False, fetched_at),
            "company-4": ("Company 4", "board-1", True, None),
            "company-5": ("Company 5", "board-5", False, fetched_at),
            "newcomer": ("Newcomer", "board-3", True, None),
        }
        assert {slug: companies[slug].id for slug in ids} == ids
        session.rollback()


def test_empty_list_disables_every_company(session: Session, s3: FakeS3, sqs: FakeSqs) -> None:
    add_companies(session, 2)
    s3.put(main.COMPANIES_KEY, "companies: []")

    assert main.handler({}, None) == {"statusCode": 200, "message": "Dispatched 0 companies"}
