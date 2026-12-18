"""strategy: saved state and reported events

Revision ID: 0004
Revises: 0003
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "strategy_states",
        sa.Column("session_id", sa.String(length=36), nullable=False),
        sa.Column("fed_until_utc_ms", sa.BigInteger(), nullable=False),
        sa.Column("state", sa.JSON(), nullable=False),
        sa.ForeignKeyConstraint(["session_id"], ["backtest_sessions.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("session_id"),
    )
    op.create_table(
        "strategy_events",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("session_id", sa.String(length=36), nullable=False),
        sa.Column("event_id", sa.String(length=96), nullable=False),
        sa.Column("type", sa.String(length=32), nullable=False),
        sa.Column("timeframe", sa.String(length=4), nullable=False),
        sa.Column("event_time_utc_ms", sa.BigInteger(), nullable=False),
        sa.Column("detected_at_utc_ms", sa.BigInteger(), nullable=False),
        sa.Column("setup_id", sa.String(length=64), nullable=True),
        sa.Column("direction", sa.String(length=8), nullable=True),
        sa.Column("reason_code", sa.String(length=48), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.ForeignKeyConstraint(["session_id"], ["backtest_sessions.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("session_id", "event_id", name="uq_strategy_event_session_event"),
    )
    with op.batch_alter_table("strategy_events", schema=None) as batch_op:
        batch_op.create_index(
            "ix_strategy_events_session_detected",
            ["session_id", "detected_at_utc_ms"],
            unique=False,
        )


def downgrade() -> None:
    with op.batch_alter_table("strategy_events", schema=None) as batch_op:
        batch_op.drop_index("ix_strategy_events_session_detected")

    op.drop_table("strategy_events")
    op.drop_table("strategy_states")
