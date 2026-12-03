"""Shared pytest fixtures.

Integration tests run against the local Postgres from docker-compose.yml. Fresh, uniquely
named databases are created on demand and dropped at the end of the session. Override the
server with TEST_DATABASE_ADMIN_URL (must point at a maintenance DB the test user can
CREATE DATABASE from).
"""

import os
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import NullPool

DEFAULT_ADMIN_URL = "postgresql+psycopg://postgres:postgres@127.0.0.1:5433/postgres"
ROOT = Path(__file__).resolve().parent.parent

# shared.settings.base builds `settings` on import, so the Lambda modules need these set
# before a test imports them. Real environment variables or a .env still take precedence.
TEST_SETTINGS = {
    "AWS__BUCKET": "test-bucket",
    "AWS__INGEST_QUEUE_URL": "https://sqs.ap-southeast-2.amazonaws.com/000000000000/ingest",
    "DATABASE__HOST": "127.0.0.1",
    "DATABASE__PORT": "5433",
    "DATABASE__NAME": "job_discovery",
    "DATABASE__USER": "postgres",
    "DATABASE__PASSWORD": "postgres",
    "DATABASE__SSLMODE": "disable",
    "ANTHROPIC__API_KEY": "test-anthropic-key",
    "SLACK__BOT_TOKEN": "test-slack-token",
}
for key, value in TEST_SETTINGS.items():
    os.environ.setdefault(key, value)


@pytest.fixture(scope="session")
def create_database() -> Iterator[Callable[[], str]]:
    """Factory: each call creates an empty database and returns its SQLAlchemy URL."""
    admin_url = make_url(os.environ.get("TEST_DATABASE_ADMIN_URL", DEFAULT_ADMIN_URL))
    admin = create_engine(admin_url, isolation_level="AUTOCOMMIT", poolclass=NullPool)
    created: list[str] = []

    def create() -> str:
        name = f"job_discovery_test_{uuid.uuid4().hex[:12]}"
        try:
            with admin.connect() as conn:
                conn.execute(text(f'CREATE DATABASE "{name}"'))
        except Exception as exc:  # pragma: no cover - environment problem
            pytest.fail(
                f"Cannot create test database on "
                f"{admin_url.render_as_string(hide_password=True)}: {exc}\n"
                "Is Postgres running? Try `docker compose up -d --wait`.",
                pytrace=False,
            )
        created.append(name)
        return admin_url.set(database=name).render_as_string(hide_password=False)

    try:
        yield create
    finally:
        with admin.connect() as conn:
            for name in created:
                conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        admin.dispose()


@pytest.fixture(scope="session")
def database_url(create_database: Callable[[], str]) -> str:
    """An empty database shared by the session."""
    return create_database()


@pytest.fixture(scope="session")
def db_engine(database_url: str) -> Iterator[Engine]:
    engine = create_engine(database_url, poolclass=NullPool)
    try:
        yield engine
    finally:
        engine.dispose()


def alembic_config() -> Config:
    """Alembic config for the repo, without reconfiguring pytest's logging."""
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.attributes["configure_logger"] = False
    return cfg


@pytest.fixture(scope="session")
def migrated_engine(create_database: Callable[[], str]) -> Iterator[Engine]:
    """A database migrated to head, shared by the session."""
    engine = create_engine(create_database(), poolclass=NullPool)
    cfg = alembic_config()
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, "head")
    try:
        yield engine
    finally:
        engine.dispose()


TABLES = ("feedback", "sent_messages", "digests", "evaluations", "jobs", "companies")


@pytest.fixture
def clean_engine(migrated_engine: Engine) -> Engine:
    """The migrated database with every table emptied before the test."""
    with migrated_engine.begin() as conn:
        conn.execute(text(f"TRUNCATE {', '.join(TABLES)} RESTART IDENTITY CASCADE"))
    return migrated_engine


@pytest.fixture
def session(clean_engine: Engine) -> Iterator[Session]:
    """A session on an emptied database; tests commit as production code would."""
    factory = sessionmaker(bind=clean_engine, expire_on_commit=False)
    with factory() as db:
        yield db
