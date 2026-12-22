"""CI tokens and runs"""

import sqlalchemy as sa
from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "ci_tokens",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("application_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["application_id", "workspace_id"],
            ["applications.id", "applications.workspace_id"],
            name="fk_ci_tokens_application",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
            name=op.f("fk_ci_tokens_created_by_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ci_tokens")),
        sa.UniqueConstraint("token_hash", name=op.f("uq_ci_tokens_token_hash")),
    )
    op.create_index("ix_ci_tokens_application_id", "ci_tokens", ["application_id"], unique=False)
    op.create_table(
        "ci_runs",
        sa.Column("audit_id", sa.Uuid(), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("application_id", sa.Uuid(), nullable=False),
        sa.Column("token_id", sa.Uuid(), nullable=True),
        sa.Column("branch", sa.String(length=255), nullable=False),
        sa.Column("commit_sha", sa.String(length=64), nullable=False),
        sa.Column("base_branch", sa.String(length=255), nullable=True),
        sa.Column("baseline_audit_id", sa.Uuid(), nullable=True),
        sa.Column("storage_key", sa.String(length=255), nullable=True),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.CheckConstraint(
            "baseline_audit_id is null or base_branch is not null",
            name=op.f("ck_ci_runs_baseline_needs_base"),
        ),
        sa.CheckConstraint("size_bytes >= 0", name=op.f("ck_ci_runs_size_not_negative")),
        sa.ForeignKeyConstraint(
            ["audit_id", "workspace_id"],
            ["audits.id", "audits.workspace_id"],
            name="fk_ci_runs_audit",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["baseline_audit_id"],
            ["audits.id"],
            name=op.f("fk_ci_runs_baseline_audit_id_audits"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["token_id"],
            ["ci_tokens.id"],
            name=op.f("fk_ci_runs_token_id_ci_tokens"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("audit_id", name=op.f("pk_ci_runs")),
    )
    op.create_index(
        "ix_ci_runs_application_id_branch", "ci_runs", ["application_id", "branch"], unique=False
    )
    op.create_index("ix_ci_runs_workspace_id", "ci_runs", ["workspace_id"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_ci_runs_workspace_id", table_name="ci_runs")
    op.drop_index("ix_ci_runs_application_id_branch", table_name="ci_runs")
    op.drop_table("ci_runs")
    op.drop_index("ix_ci_tokens_application_id", table_name="ci_tokens")
    op.drop_table("ci_tokens")
