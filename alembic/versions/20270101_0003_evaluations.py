"""evaluations

Revision ID: 0003
Revises: 0002
Create Date: 2027-01-01 09:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0003"
down_revision: str | Sequence[str] | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "evaluations",
        sa.Column(
            "id",
            sa.BigInteger(),
            sa.Identity(always=False),
            nullable=False,
        ),
        sa.Column(
            "job_id",
            sa.BigInteger(),
            nullable=False,
        ),
        sa.Column(
            "job_content_hash",
            sa.Text(),
            nullable=False,
        ),
        sa.Column(
            "prompt_version",
            sa.Text(),
            nullable=False,
        ),
        sa.Column(
            "model",
            sa.Text(),
            nullable=False,
        ),
        sa.Column(
            "provider_batch_id",
            sa.Text(),
            nullable=True,
        ),
        sa.Column(
            "status",
            sa.Text(),
            nullable=False,
        ),
        sa.Column(
            "attempts",
            sa.Integer(),
            nullable=False,
        ),
        sa.Column(
            "verdict",
            JSONB(),
            nullable=True,
        ),
        sa.Column(
            "score",
            sa.Numeric(4, 1),
            nullable=True,
        ),
        sa.Column(
            "is_match",
            sa.Boolean(),
            nullable=True,
        ),
        sa.Column(
            "scoring_version",
            sa.Text(),
            nullable=True,
        ),
        sa.Column(
            "cost_usd",
            sa.Numeric(10, 6),
            nullable=False,
        ),
        sa.Column(
            "submitted_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
        sa.Column(
            "completed_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'succeeded', 'failed', 'refused', 'expired')",
            name=op.f("ck_evaluations_status"),
        ),
        sa.ForeignKeyConstraint(
            ["job_id"],
            ["jobs.id"],
            name=op.f("fk_evaluations_job_id_jobs"),
        ),
        sa.PrimaryKeyConstraint(
            "id",
            name=op.f("pk_evaluations"),
        ),
        sa.UniqueConstraint(
            "job_id",
            "job_content_hash",
            "prompt_version",
            "model",
            name=op.f("uq_evaluations_job_id_job_content_hash_prompt_version_model"),
        ),
    )


def downgrade() -> None:
    op.drop_table("evaluations")
