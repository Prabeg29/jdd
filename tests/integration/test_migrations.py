from collections.abc import Callable

from alembic import command
from sqlalchemy import create_engine, inspect
from sqlalchemy.pool import NullPool

from tests.conftest import alembic_config


def test_upgrade_matches_models_then_downgrades(create_database: Callable[[], str]) -> None:
    engine = create_engine(create_database(), poolclass=NullPool)
    cfg = alembic_config()
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, "head")
        assert set(inspect(conn).get_table_names()) == {
            "companies",
            "jobs",
            "evaluations",
            "alembic_version",
        }

        # The models and the migrations describe the same schema.
        command.check(cfg)

        command.downgrade(cfg, "base")
        assert set(inspect(conn).get_table_names()) == {"alembic_version"}
