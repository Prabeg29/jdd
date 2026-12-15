"""``settings.database``: the Postgres connection (design.md §7)."""

from typing import Literal

from pydantic import SecretStr
from sqlalchemy import URL

from shared.schemas.base import StrictModel


class DatabaseSettings(StrictModel):
    """
    - ``host``: Neon's pooled host for Lambdas, the direct host for Alembic.
    - ``password``: held as a secret so it never appears in reprs or logs.
    - ``pooled``: True for the PgBouncer (pooled) endpoint, which turns off client-side
      prepared statements so transaction pooling stays safe.
    - ``sslmode``: TLS is required by default; local docker Postgres uses ``disable``.
    """

    host: str
    port: int = 5432
    name: str
    user: str
    password: SecretStr
    pooled: bool = True
    sslmode: Literal["disable", "allow", "prefer", "require", "verify-ca", "verify-full"] = (
        "require"
    )

    @property
    def url(self) -> URL:
        return URL.create(
            drivername="postgresql+psycopg",
            username=self.user,
            password=self.password.get_secret_value(),
            host=self.host,
            port=self.port,
            database=self.name,
            query={"sslmode": self.sslmode},
        )
