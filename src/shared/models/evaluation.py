from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from shared.models.base import Base, IdMixin, one_of
from shared.models.job import Job

# expired: not judged (the request expired or the API failed), so it is submitted again.
STATUS_VALUES = ("pending", "succeeded", "failed", "refused", "expired")


class Evaluation(IdMixin, Base):
    """One judgment of a job's content, under one prompt version and model.

    Its ``id`` is the batch request's ``custom_id``. A retry reuses the row.
    """

    __tablename__ = "evaluations"
    __table_args__ = (
        UniqueConstraint("job_id", "job_content_hash", "prompt_version", "model"),
        one_of("status", STATUS_VALUES),
    )

    job_id: Mapped[int] = mapped_column(
        "job_id",
        BigInteger,
        ForeignKey("jobs.id"),
        nullable=False,
    )
    job_content_hash: Mapped[str] = mapped_column(
        "job_content_hash",
        Text,
        nullable=False,
    )
    prompt_version: Mapped[str] = mapped_column(
        "prompt_version",
        Text,
        nullable=False,
    )
    model: Mapped[str] = mapped_column(
        "model",
        Text,
        nullable=False,
    )
    provider_batch_id: Mapped[str | None] = mapped_column(
        "provider_batch_id",
        Text,
        nullable=True,
    )
    status: Mapped[str] = mapped_column(
        "status",
        Text,
        nullable=False,
    )
    attempts: Mapped[int] = mapped_column(
        "attempts",
        Integer,
        nullable=False,
    )
    # shared.schemas.verdict.Verdict
    verdict: Mapped[dict[str, Any] | None] = mapped_column(
        "verdict",
        JSONB(none_as_null=True),
        nullable=True,
    )
    score: Mapped[float | None] = mapped_column(
        "score",
        Numeric(4, 1, asdecimal=False),
        nullable=True,
    )
    is_match: Mapped[bool | None] = mapped_column(
        "is_match",
        Boolean,
        nullable=True,
    )
    scoring_version: Mapped[str | None] = mapped_column(
        "scoring_version",
        Text,
        nullable=True,
    )
    # The estimate while pending, the actual cost once collected.
    cost_usd: Mapped[float] = mapped_column(
        "cost_usd",
        Numeric(10, 6, asdecimal=False),
        nullable=False,
    )
    submitted_at: Mapped[datetime | None] = mapped_column(
        "submitted_at",
        DateTime(timezone=True),
        nullable=True,
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        "completed_at",
        DateTime(timezone=True),
        nullable=True,
    )
    job: Mapped[Job] = relationship(
        "Job",
        lazy="raise",
    )
