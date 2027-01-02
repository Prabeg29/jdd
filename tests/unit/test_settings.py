import boto3
import pytest
from pydantic import ValidationError

from shared.settings.base import Settings
from shared.settings.database import DatabaseSettings

DATABASE = {"host": "db.example", "name": "jobs", "user": "app", "password": "s3cret"}


class FakeSsm:
    """Serves the parameters under the requested path, as boto3's paginator does"""

    parameters = {
        "/jdd/aws/bucket": "from-ssm",
        "/jdd/database/host": "ssm-host",
        "/jdd/database/name": "ssm-name",
        "/jdd/database/user": "ssm-user",
        "/jdd/database/password": "ssm-password",
    }

    def get_paginator(self, operation: str) -> "FakeSsm":
        assert operation == "get_parameters_by_path"
        return self

    def paginate(self, Path: str, **kwargs: object) -> list[dict[str, object]]:  # noqa: N803
        found = [{"Name": k, "Value": v} for k, v in self.parameters.items() if k.startswith(Path)]
        return [{"Parameters": found}]


def test_environment_takes_precedence_over_ssm(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(Settings.model_config, "env_file", None)
    for field in ("HOST", "NAME", "USER", "PASSWORD"):
        monkeypatch.delenv(f"DATABASE__{field}", raising=False)
    monkeypatch.delenv("AWS__BUCKET", raising=False)
    monkeypatch.setenv("DATABASE__HOST", "env-host")
    monkeypatch.setenv("SSM_PARAMETERS_PATH", "/jdd")
    monkeypatch.setattr(boto3, "client", lambda *args, **kwargs: FakeSsm())

    settings = Settings()

    assert settings.aws.bucket == "from-ssm"
    assert settings.database.host == "env-host"
    assert settings.database.password.get_secret_value() == "ssm-password"


def test_database_defaults_and_url() -> None:
    database = DatabaseSettings.model_validate(DATABASE)
    assert (database.port, database.pooled, database.sslmode) == (5432, True, "require")
    assert database.url.render_as_string(hide_password=False) == (
        "postgresql+psycopg://app:s3cret@db.example:5432/jobs?sslmode=require"
    )


def test_password_never_shows() -> None:
    database = DatabaseSettings.model_validate(DATABASE)
    assert "s3cret" not in f"{database!r} {database} {database.url!r} {database.url}"


def test_database_rejects_an_unknown_sslmode() -> None:
    with pytest.raises(ValidationError):
        DatabaseSettings.model_validate(DATABASE | {"sslmode": "off"})
