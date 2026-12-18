"""automatic backtests: jobs, signal intents, policy order brackets

Revision ID: 0005
Revises: 0004
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("orders", schema=None) as batch_op:
        batch_op.add_column(sa.Column("bracket", sa.JSON(), nullable=True))

    op.create_table(
        "auto_jobs",
        sa.Column("session_id", sa.String(length=36), nullable=False),
        sa.Column("state", sa.String(length=12), nullable=False),
        sa.Column("attempt", sa.Integer(), nullable=False),
        sa.Column("progress_utc_ms", sa.BigInteger(), nullable=False),
        sa.Column("cancel_requested", sa.Boolean(), nullable=False),
        sa.Column("worker_id", sa.String(length=36), nullable=True),
        sa.Column("heartbeat_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error_code", sa.String(length=48), nullable=True),
        sa.Column("error_message", sa.String(length=500), nullable=True),
        sa.Column("queued_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["session_id"], ["backtest_sessions.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("session_id"),
    )
    with op.batch_alter_table("auto_jobs", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_auto_jobs_state"), ["state"], unique=False)

    op.create_table(
        "signal_intents",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("session_id", sa.String(length=36), nullable=False),
        sa.Column("signal_id", sa.String(length=96), nullable=False),
        sa.Column("at_utc_ms", sa.BigInteger(), nullable=False),
        sa.Column("side", sa.String(length=4), nullable=False),
        sa.Column("outcome", sa.String(length=12), nullable=False),
        sa.Column("order_seq", sa.Integer(), nullable=True),
        sa.Column("reason_code", sa.String(length=32), nullable=True),
        sa.Column("reason_message", sa.String(length=200), nullable=True),
        sa.ForeignKeyConstraint(["session_id"], ["backtest_sessions.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("session_id", "signal_id", name="uq_signal_intent_session_signal"),
    )
    with op.batch_alter_table("signal_intents", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_signal_intents_session_id"), ["session_id"], unique=False
        )


def downgrade() -> None:
    with op.batch_alter_table("signal_intents", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_signal_intents_session_id"))
    op.drop_table("signal_intents")
    with op.batch_alter_table("auto_jobs", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_auto_jobs_state"))
    op.drop_table("auto_jobs")
    with op.batch_alter_table("orders", schema=None) as batch_op:
        batch_op.drop_column("bracket")
