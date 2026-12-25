from datetime import datetime
from typing import Any

from sqlalchemy import BigInteger, Boolean, DateTime, ForeignKey, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from shared.models.base import Base, IdMixin, one_of
from shared.models.company import ATS_VALUES


class Job(IdMixin, Base):
    """One ATS posting. It is open while ``last_seen_at`` equals its company's ``last_fetch_at``."""

    __tablename__ = "jobs"
    __table_args__ = (
        UniqueConstraint("company_id", "ats", "ats_job_id"),
        one_of("ats", ATS_VALUES),
    )

    company_id: Mapped[int] = mapped_column(
        "company_id",
        BigInteger,
        ForeignKey("companies.id"),
        nullable=False,
    )
    ats: Mapped[str] = mapped_column(
        "ats",
        Text,
        nullable=False,
    )
    ats_job_id: Mapped[str] = mapped_column(
        "ats_job_id",
        Text,
        nullable=False,
    )
    url: Mapped[str] = mapped_column(
        "url",
        Text,
        nullable=False,
    )
    title: Mapped[str] = mapped_column(
        "title",
        Text,
        nullable=False,
    )
    title_norm: Mapped[str] = mapped_column(
        "title_norm",
        Text,
        nullable=False,
    )
    # A list of shared.schemas.jobs.Location
    locations: Mapped[list[dict[str, Any]]] = mapped_column(
        "locations",
        JSONB,
        nullable=False,
    )
    # shared.schemas.jobs.JobAttributes
    attributes: Mapped[dict[str, Any]] = mapped_column(
        "attributes",
        JSONB,
        nullable=False,
    )
    description_text: Mapped[str] = mapped_column(
        "description_text",
        Text,
        nullable=False,
    )
    content_hash: Mapped[str] = mapped_column(
        "content_hash",
        Text,
        nullable=False,
    )
    ats_updated_at: Mapped[datetime | None] = mapped_column(
        "ats_updated_at",
        DateTime(timezone=True),
        nullable=True,
    )
    first_seen_at: Mapped[datetime] = mapped_column(
        "first_seen_at",
        DateTime(timezone=True),
        nullable=False,
    )
    last_seen_at: Mapped[datetime] = mapped_column(
        "last_seen_at",
        DateTime(timezone=True),
        nullable=False,
    )
    # First seen on the company's first successful fetch, so not a new daily match.
    is_backlog: Mapped[bool] = mapped_column(
        "is_backlog",
        Boolean,
        nullable=False,
    )
    # Empty until the job is screened.
    screening: Mapped[dict[str, Any] | None] = mapped_column(
        "screening",
        JSONB(none_as_null=True),
        nullable=True,
    )
