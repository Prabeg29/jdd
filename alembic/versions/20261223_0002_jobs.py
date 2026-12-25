"""jobs

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-23 09:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0002"
down_revision: str | Sequence[str] | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "jobs",
        sa.Column(
            "id",
            sa.BigInteger(),
            sa.Identity(always=False),
            nullable=False,
        ),
        sa.Column(
            "company_id",
            sa.BigInteger(),
            nullable=False,
        ),
        sa.Column(
            "ats",
            sa.Text(),
            nullable=False,
        ),
        sa.Column(
            "ats_job_id",
            sa.Text(),
            nullable=False,
        ),
        sa.Column(
            "url",
            sa.Text(),
            nullable=False,
        ),
        sa.Column(
            "title",
            sa.Text(),
            nullable=False,
        ),
        sa.Column(
            "title_norm",
            sa.Text(),
            nullable=False,
        ),
        sa.Column(
            "locations",
            JSONB(),
            nullable=False,
        ),
        sa.Column(
            "attributes",
            JSONB(),
            nullable=False,
        ),
        sa.Column(
            "description_text",
            sa.Text(),
            nullable=False,
        ),
        sa.Column(
            "content_hash",
            sa.Text(),
            nullable=False,
        ),
        sa.Column(
            "ats_updated_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
        sa.Column(
            "first_seen_at",
            sa.DateTime(timezone=True),
            nullable=False,
        ),
        sa.Column(
            "last_seen_at",
            sa.DateTime(timezone=True),
            nullable=False,
        ),
        sa.Column(
            "is_backlog",
            sa.Boolean(),
            nullable=False,
        ),
        sa.Column(
            "screening",
            JSONB(),
            nullable=True,
        ),
        sa.CheckConstraint(
            "ats IN ('greenhouse', 'lever', 'ashby')",
            name=op.f("ck_jobs_ats"),
        ),
        sa.ForeignKeyConstraint(
            ["company_id"],
            ["companies.id"],
            name=op.f("fk_jobs_company_id_companies"),
        ),
        sa.PrimaryKeyConstraint(
            "id",
            name=op.f("pk_jobs"),
        ),
        sa.UniqueConstraint(
            "company_id",
            "ats",
            "ats_job_id",
            name=op.f("uq_jobs_company_id_ats_ats_job_id"),
        ),
    )


def downgrade() -> None:
    op.drop_table("jobs")
