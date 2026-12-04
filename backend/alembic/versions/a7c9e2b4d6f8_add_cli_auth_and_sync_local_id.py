"""Add CLI device-code auth tables and generations.local_id for sync."""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "a7c9e2b4d6f8"
down_revision: Union[str, Sequence[str], None] = "e4f0c2b6a913"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "cli_tokens",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("token_prefix", sa.String(16), nullable=False),
        sa.Column("name", sa.String(80), nullable=True),
        sa.Column("client_name", sa.String(60), nullable=False),
        sa.Column("platform", sa.String(32), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_cli_tokens_user_id", "cli_tokens", ["user_id"])

    op.create_table(
        "cli_device_codes",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("device_code_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("user_code", sa.String(9), nullable=False, unique=True),
        sa.Column("client_name", sa.String(60), nullable=False, server_default="resumer-cli"),
        sa.Column("device_name", sa.String(80), nullable=True),
        sa.Column("platform", sa.String(32), nullable=True),
        sa.Column("cli_version", sa.String(32), nullable=True),
        sa.Column("status", sa.String(16), nullable=False, server_default="pending"),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=True),
        sa.Column("token_id", sa.Uuid(), sa.ForeignKey("cli_tokens.id", ondelete="SET NULL"), nullable=True),
        sa.Column("interval_seconds", sa.Integer(), nullable=False, server_default="5"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_polled_at", sa.DateTime(timezone=True), nullable=True),
    )

    op.add_column("generations", sa.Column("local_id", sa.String(64), nullable=True))
    op.create_index(
        "uq_generations_user_local_id",
        "generations",
        ["user_id", "local_id"],
        unique=True,
        postgresql_where=sa.text("local_id IS NOT NULL"),
        sqlite_where=sa.text("local_id IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("uq_generations_user_local_id", table_name="generations")
    op.drop_column("generations", "local_id")
    op.drop_table("cli_device_codes")
    op.drop_index("ix_cli_tokens_user_id", table_name="cli_tokens")
    op.drop_table("cli_tokens")
