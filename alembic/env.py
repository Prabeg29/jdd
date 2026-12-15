from contextlib import nullcontext
from logging.config import fileConfig

from alembic import context

from shared.models import Base
from shared.utils.session import database, engine

config = context.config

# tests set configure_logger=False so fileConfig doesn't replace pytest's log capture
if config.config_file_name is not None and config.attributes.get("configure_logger", True):
    fileConfig(config.config_file_name)


def run_migrations_offline() -> None:
    """Print the SQL (alembic upgrade head --sql) without connecting"""
    context.configure(
        url=database.url.render_as_string(hide_password=False),
        target_metadata=Base.metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
        compare_server_default=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations on the test's connection if given, else on the shared engine"""
    test_connection = config.attributes.get("connection")
    with nullcontext(test_connection) if test_connection else engine.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=Base.metadata,
            compare_type=True,
            compare_server_default=True,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
