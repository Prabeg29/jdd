"""Constraints on the companies table, enforced by the database."""

from collections.abc import Iterator
from typing import Any

import pytest
from sqlalchemy import Connection, Engine, Table, insert
from sqlalchemy.exc import IntegrityError

from shared.models import Company


@pytest.fixture
def conn(migrated_engine: Engine) -> Iterator[Connection]:
    """A connection whose writes are rolled back after each test."""
    with migrated_engine.connect() as conn:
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
