"""results calendar

Revision ID: 0002_results_calendar
Revises: 0001_initial
Create Date: 2026-11-18
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0002_results_calendar"
down_revision: str | None = "0001_initial"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "results_calendar",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("symbol", sa.String(32), nullable=False),
        sa.Column("event", sa.String(20), nullable=False),
        sa.Column("event_date", sa.Date(), nullable=False),
        sa.Column("details", postgresql.JSONB(), nullable=False),
        sa.Column("source", sa.String(32), nullable=False),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.PrimaryKeyConstraint("id", name="pk_results_calendar"),
        sa.UniqueConstraint("symbol", "event", "event_date", name="uq_results_calendar_event"),
    )
    op.create_index("ix_results_calendar_symbol", "results_calendar", ["symbol"])
    op.create_index("ix_results_calendar_event_date", "results_calendar", ["event_date"])


def downgrade() -> None:
    op.drop_table("results_calendar")
