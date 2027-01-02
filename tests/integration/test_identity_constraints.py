"""Unique and check constraints, enforced by the database."""

from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import Connection, Engine, Table, insert
from sqlalchemy.exc import IntegrityError

from shared.models import Company, Evaluation, Job


@pytest.fixture
def conn(clean_engine: Engine) -> Iterator[Connection]:
    """A connection whose writes are rolled back after each test."""
    with clean_engine.connect() as conn:
        txn = conn.begin()
        try:
            yield conn
        finally:
            txn.rollback()


def _insert(conn: Connection, table: Table, **values: Any) -> int:
    return conn.execute(insert(table).returning(table.c.id), values).scalar_one()


def _assert_duplicate_rejected(conn: Connection, table: Table, constraint: str, **values: Any):
    with pytest.raises(IntegrityError) as exc_info, conn.begin_nested():
        _insert(conn, table, **values)
    assert exc_info.value.orig.diag.constraint_name == constraint


def _company(conn: Connection, slug: str = "acme", board: str = "acme") -> int:
    return _insert(
        conn, Company.__table__, name=slug.title(), slug=slug, ats="greenhouse", board_token=board
    )


def test_company_slug_and_board_are_unique(conn: Connection) -> None:
    _company(conn, slug="acme", board="acme")
    _assert_duplicate_rejected(
        conn,
        Company.__table__,
        "uq_companies_slug",
        name="Acme",
        slug="acme",
        ats="lever",
        board_token="other",
    )
    _assert_duplicate_rejected(
        conn,
        Company.__table__,
        "uq_companies_ats_board_token",
        name="Other",
        slug="other",
        ats="greenhouse",
        board_token="acme",
    )


def test_enumerated_values_are_checked(conn: Connection) -> None:
    _assert_duplicate_rejected(
        conn,
        Company.__table__,
        "ck_companies_ats",
        name="X",
        slug="x",
        ats="workday",
        board_token="x",
    )


def _job_values(company_id: int) -> dict[str, Any]:
    return {
        "company_id": company_id,
        "ats": "greenhouse",
        "ats_job_id": "1",
        "url": "",
        "title": "",
        "title_norm": "",
        "locations": [],
        "attributes": {},
        "description_text": "",
        "content_hash": "h",
        "first_seen_at": datetime.now(UTC),
        "last_seen_at": datetime.now(UTC),
        "is_backlog": False,
    }


def test_one_job_per_company_ats_and_posting_id(conn: Connection) -> None:
    values = _job_values(_company(conn))
    _insert(conn, Job.__table__, **values)
    _assert_duplicate_rejected(
        conn, Job.__table__, "uq_jobs_company_id_ats_ats_job_id", **values | {"content_hash": "x"}
    )
    _insert(conn, Job.__table__, **values | {"ats_job_id": "2"})
    _insert(conn, Job.__table__, **values | {"company_id": _company(conn, "other", "other")})


def test_one_evaluation_per_content_prompt_and_model(conn: Connection) -> None:
    job_id = _insert(conn, Job.__table__, **_job_values(_company(conn)))
    values = {
        "job_id": job_id,
        "job_content_hash": "h",
        "prompt_version": "p",
        "model": "m",
        "status": "pending",
        "attempts": 1,
        "cost_usd": 0,
    }
    _insert(conn, Evaluation.__table__, **values)
    _assert_duplicate_rejected(
        conn,
        Evaluation.__table__,
        "uq_evaluations_job_id_job_content_hash_prompt_version_model",
        **values,
    )
    _insert(conn, Evaluation.__table__, **values | {"model": "other"})
