"""cloud accounts, uploaded reports, desktop link

Revision ID: 0007
Revises: 0006
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("users", schema=None) as batch_op:
        batch_op.add_column(sa.Column("password_hash", sa.String(length=200), nullable=True))
        batch_op.add_column(
            sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true())
        )
        batch_op.add_column(
            sa.Column("failed_logins", sa.Integer(), nullable=False, server_default="0")
        )
        batch_op.add_column(sa.Column("locked_until", sa.DateTime(timezone=True), nullable=True))

    op.create_table(
        "auth_tokens",
        sa.Column("token_hash", sa.String(length=64), primary_key=True),
        sa.Column(
            "user_id", sa.String(length=36), sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("kind", sa.String(length=8), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )  # fmt: skip
    op.create_index("ix_auth_tokens_user_id", "auth_tokens", ["user_id"])

    op.create_table(
        "cloud_reports",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("owner_id", sa.String(length=36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("source_session_id", sa.String(length=36), nullable=False),
        sa.Column("summary", sa.JSON(), nullable=False),
        sa.Column("package", sa.LargeBinary(), nullable=False),
        sa.Column("package_hash", sa.String(length=64), nullable=False),
        sa.Column("uploads", sa.Integer(), nullable=False),
        sa.Column("uploaded_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("owner_id", "source_session_id", name="uq_cloud_report_owner_source"),
    )
    op.create_index("ix_cloud_reports_owner_id", "cloud_reports", ["owner_id"])

    op.create_table(
        "cloud_links",
        sa.Column("owner_id", sa.String(length=36), sa.ForeignKey("users.id"), primary_key=True),
        sa.Column("url", sa.String(length=300), nullable=False),
        sa.Column("username", sa.String(length=80), nullable=False),
        sa.Column("token", sa.String(length=100), nullable=False),
        sa.Column("linked_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "cloud_uploads",
        sa.Column(
            "session_id", sa.String(length=36),
            sa.ForeignKey("backtest_sessions.id", ondelete="CASCADE"), primary_key=True,
        ),
        sa.Column("url", sa.String(length=300), nullable=False),
        sa.Column("username", sa.String(length=80), nullable=False),
        sa.Column("cloud_report_id", sa.String(length=36), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("uploaded_at", sa.DateTime(timezone=True), nullable=False),
    )  # fmt: skip


def downgrade() -> None:
    op.drop_table("cloud_uploads")
    op.drop_table("cloud_links")
    op.drop_index("ix_cloud_reports_owner_id", table_name="cloud_reports")
    op.drop_table("cloud_reports")
    op.drop_index("ix_auth_tokens_user_id", table_name="auth_tokens")
    op.drop_table("auth_tokens")
    with op.batch_alter_table("users", schema=None) as batch_op:
        batch_op.drop_column("locked_until")
        batch_op.drop_column("failed_logins")
        batch_op.drop_column("active")
        batch_op.drop_column("password_hash")
