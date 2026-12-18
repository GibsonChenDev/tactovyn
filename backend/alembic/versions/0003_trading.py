"""trading: accounts, orders, trades, equity samples

Revision ID: 0003
Revises: 0002
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "equity_samples",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("session_id", sa.String(length=36), nullable=False),
        sa.Column("ts_utc_ms", sa.BigInteger(), nullable=False),
        sa.Column("balance_units", sa.BigInteger(), nullable=False),
        sa.Column("equity_units", sa.BigInteger(), nullable=False),
        sa.ForeignKeyConstraint(["session_id"], ["backtest_sessions.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("equity_samples", schema=None) as batch_op:
        batch_op.create_index(
            "ix_equity_samples_session_ts", ["session_id", "ts_utc_ms"], unique=False
        )

    op.create_table(
        "orders",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("session_id", sa.String(length=36), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("side", sa.String(length=4), nullable=False),
        sa.Column("type", sa.String(length=8), nullable=False),
        sa.Column("limit_points", sa.BigInteger(), nullable=True),
        sa.Column("sl_points", sa.BigInteger(), nullable=False),
        sa.Column("tp_points", sa.BigInteger(), nullable=False),
        sa.Column("lot_steps", sa.Integer(), nullable=False),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("submitted_at_ms", sa.BigInteger(), nullable=False),
        sa.Column("ref_bid", sa.BigInteger(), nullable=False),
        sa.Column("ref_ask", sa.BigInteger(), nullable=False),
        sa.Column("expected_entry_points", sa.BigInteger(), nullable=False),
        sa.Column("balance_at_submit_units", sa.BigInteger(), nullable=False),
        sa.Column("planned_risk_units", sa.BigInteger(), nullable=False),
        sa.Column("source", sa.String(length=8), nullable=False),
        sa.Column("signal_id", sa.String(length=64), nullable=True),
        sa.Column("reason", sa.String(length=32), nullable=True),
        sa.Column("resolved_at_ms", sa.BigInteger(), nullable=True),
        sa.Column("trade_seq", sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(["session_id"], ["backtest_sessions.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("session_id", "seq", name="uq_order_session_seq"),
    )
    with op.batch_alter_table("orders", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_orders_session_id"), ["session_id"], unique=False)

    op.create_table(
        "session_accounts",
        sa.Column("session_id", sa.String(length=36), nullable=False),
        sa.Column("balance_units", sa.BigInteger(), nullable=False),
        sa.Column("peak_equity_units", sa.BigInteger(), nullable=False),
        sa.Column("max_equity_dd_units", sa.BigInteger(), nullable=False),
        sa.Column("max_equity_dd_pct", sa.Float(), nullable=False),
        sa.Column("peak_balance_units", sa.BigInteger(), nullable=False),
        sa.Column("max_balance_dd_units", sa.BigInteger(), nullable=False),
        sa.Column("max_balance_dd_pct", sa.Float(), nullable=False),
        sa.Column("next_command_seq", sa.Integer(), nullable=False),
        sa.Column("next_trade_seq", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["session_id"], ["backtest_sessions.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("session_id"),
    )
    op.create_table(
        "trades",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("session_id", sa.String(length=36), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("order_seq", sa.Integer(), nullable=False),
        sa.Column("side", sa.String(length=4), nullable=False),
        sa.Column("lot_steps", sa.Integer(), nullable=False),
        sa.Column("entry_points", sa.BigInteger(), nullable=False),
        sa.Column("entry_ts_ms", sa.BigInteger(), nullable=False),
        sa.Column("entry_tick_seq", sa.BigInteger(), nullable=False),
        sa.Column("sl_points", sa.BigInteger(), nullable=False),
        sa.Column("tp_points", sa.BigInteger(), nullable=False),
        sa.Column("margin_units", sa.BigInteger(), nullable=False),
        sa.Column("initial_risk_units", sa.BigInteger(), nullable=False),
        sa.Column("risk_valid", sa.Boolean(), nullable=False),
        sa.Column("best_points", sa.BigInteger(), nullable=False),
        sa.Column("worst_points", sa.BigInteger(), nullable=False),
        sa.Column("state", sa.String(length=24), nullable=False),
        sa.Column("close_requested_seq", sa.Integer(), nullable=True),
        sa.Column("exit_points", sa.BigInteger(), nullable=True),
        sa.Column("exit_ts_ms", sa.BigInteger(), nullable=True),
        sa.Column("exit_tick_seq", sa.BigInteger(), nullable=True),
        sa.Column("exit_reason", sa.String(length=8), nullable=True),
        sa.Column("pnl_units", sa.BigInteger(), nullable=True),
        sa.Column("end_points", sa.BigInteger(), nullable=True),
        sa.Column("end_unrealized_units", sa.BigInteger(), nullable=True),
        sa.ForeignKeyConstraint(["session_id"], ["backtest_sessions.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("session_id", "seq", name="uq_trade_session_seq"),
    )
    with op.batch_alter_table("trades", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_trades_session_id"), ["session_id"], unique=False)


def downgrade() -> None:
    with op.batch_alter_table("trades", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_trades_session_id"))

    op.drop_table("trades")
    op.drop_table("session_accounts")
    with op.batch_alter_table("orders", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_orders_session_id"))

    op.drop_table("orders")
    with op.batch_alter_table("equity_samples", schema=None) as batch_op:
        batch_op.drop_index("ix_equity_samples_session_ts")

    op.drop_table("equity_samples")
